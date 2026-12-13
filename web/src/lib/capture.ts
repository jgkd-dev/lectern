/**
 * Captures a Chrome tab's audio (and optionally the microphone), mixes it to
 * mono, resamples to 16 kHz and cuts it into self-contained WAV chunks.
 *
 * Why not MediaRecorder: restarting it for every chunk (needed so each chunk
 * decodes on its own) leaves small gaps and gives only approximate times. Raw
 * PCM from an AudioWorklet has no gaps, and every timestamp is counted in
 * samples, so the transcript's times stay exact for the whole lecture.
 */
import { Chunker } from "./audio/chunker";
import { Resampler, TARGET_RATE } from "./audio/resample";
import { encodeWav } from "./audio/wav";

export interface CapturedChunk {
  index: number;
  startMs: number; // from the start of this capture run
  durationMs: number;
  wav: ArrayBuffer;
}

export interface CaptureEvents {
  onChunk(chunk: CapturedChunk): void;
  /** Called for every ~85 ms block of audio with its RMS level (0..1). */
  onAudio(rms: number): void;
  /** Capture stopped by itself (tab closed, sharing stopped). */
  onEnded(reason: string): void;
  onMicEnded?(): void;
  /** Every ~2 s: the chunk still being filled, so a crash or reload loses at most ~2 s. */
  onPartial?(chunk: CapturedChunk): void;
}

const CHECKPOINT_SAMPLES = 2 * TARGET_RATE;

export class CaptureError extends Error {
  constructor(
    readonly code: "no-audio" | "denied" | "unsupported" | "mic-denied" | "failed",
    message: string,
  ) {
    super(message);
  }
}

export interface CaptureOptions {
  mic: boolean;
  /** Use this stream instead of asking for a tab (tests only). */
  source?: MediaStream;
  workletUrl?: string;
}

export class Capture {
  private stopped = false;
  private constructor(
    private readonly ctx: AudioContext,
    private readonly node: AudioWorkletNode,
    private readonly streams: MediaStream[],
    private readonly chunker: Chunker,
    private readonly emit: (c: ReturnType<Chunker["flush"]>) => void,
    readonly micActive: boolean,
    readonly sampleRate: number,
  ) {}

  static async start(opts: CaptureOptions, events: CaptureEvents): Promise<Capture> {
    if (!navigator.mediaDevices?.getDisplayMedia && !opts.source)
      throw new CaptureError("unsupported", "This browser can't capture tab audio. Use Chrome or another Chromium browser.");

    let tab: MediaStream;
    if (opts.source) {
      tab = opts.source;
    } else {
      try {
        tab = await navigator.mediaDevices.getDisplayMedia({
          video: true, // Chrome requires video; it is dropped straight away
          audio: {
            echoCancellation: false,
            noiseSuppression: false,
            autoGainControl: false,
            suppressLocalAudioPlayback: false, // keep hearing the lecture
          } as MediaTrackConstraints,
          // Chrome-only hints: offer tabs first, not this tab, with audio.
          preferCurrentTab: false,
          selfBrowserSurface: "exclude",
          surfaceSwitching: "include",
          systemAudio: "include",
        } as DisplayMediaStreamOptions);
      } catch (e) {
        const name = (e as DOMException)?.name;
        if (name === "NotAllowedError") throw new CaptureError("denied", "Sharing was cancelled or blocked.");
        throw new CaptureError("failed", `Could not start capture: ${String(e)}`);
      }
    }
    for (const v of tab.getVideoTracks()) {
      v.stop();
      tab.removeTrack(v);
    }
    const tabAudio = tab.getAudioTracks();
    if (!tabAudio.length) {
      tab.getTracks().forEach((t) => t.stop());
      throw new CaptureError(
        "no-audio",
        'No audio was shared. Pick the lecture\'s Chrome tab and make sure "Also share tab audio" is ticked.',
      );
    }

    let mic: MediaStream | null = null;
    if (opts.mic) {
      try {
        mic = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      } catch {
        tab.getTracks().forEach((t) => t.stop());
        throw new CaptureError("mic-denied", "Microphone access was refused. Allow it, or start without the microphone.");
      }
    }

    const ctx = new AudioContext({ latencyHint: "playback" });
    try {
      await ctx.audioWorklet.addModule(opts.workletUrl ?? "/capture-worklet.js");
      const node = new AudioWorkletNode(ctx, "lectern-capture", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
        channelCount: 2,
        channelCountMode: "explicit",
      });
      ctx.createMediaStreamSource(new MediaStream(tabAudio)).connect(node);
      if (mic) ctx.createMediaStreamSource(mic).connect(node); // inputs to one node are summed
      // The node must reach the destination to be processed; a muted gain keeps it silent.
      const mute = ctx.createGain();
      mute.gain.value = 0;
      node.connect(mute).connect(ctx.destination);

      const resampler = new Resampler(ctx.sampleRate, TARGET_RATE);
      const chunker = new Chunker({ rate: TARGET_RATE });
      const toChunk = (raw: NonNullable<ReturnType<Chunker["flush"]>>): CapturedChunk => ({
        index: raw.index,
        startMs: (raw.startSample / TARGET_RATE) * 1000,
        durationMs: (raw.samples.length / TARGET_RATE) * 1000,
        wav: encodeWav(raw.samples, TARGET_RATE),
      });
      const emit = (raw: ReturnType<Chunker["flush"]>) => {
        if (raw && raw.samples.length > 0) events.onChunk(toChunk(raw));
      };
      let sinceCheckpoint = 0;
      const streams = mic ? [tab, mic] : [tab];
      const cap = new Capture(ctx, node, streams, chunker, emit, mic !== null, ctx.sampleRate);

      node.port.onmessage = (ev: MessageEvent<Float32Array>) => {
        if (cap.stopped) return;
        const block = ev.data;
        let sum = 0;
        for (let i = 0; i < block.length; i++) sum += block[i] * block[i];
        events.onAudio(Math.sqrt(sum / block.length));
        const samples = resampler.push(block);
        for (const raw of chunker.push(samples)) emit(raw);
        sinceCheckpoint += samples.length;
        if (sinceCheckpoint >= CHECKPOINT_SAMPLES && events.onPartial) {
          sinceCheckpoint = 0;
          const partial = chunker.peek();
          if (partial) events.onPartial(toChunk(partial));
        }
      };

      const ended = (reason: string) => {
        if (cap.stopped) return;
        void cap.stop().then(() => events.onEnded(reason));
      };
      tabAudio[0].addEventListener("ended", () => ended("the shared tab was closed or sharing was stopped."));
      mic?.getAudioTracks()[0]?.addEventListener("ended", () => events.onMicEnded?.());
      ctx.onstatechange = () => {
        if (!cap.stopped && ctx.state !== "running") void ctx.resume().catch(() => undefined);
      };
      if (ctx.state !== "running") await ctx.resume();
      return cap;
    } catch (e) {
      tab.getTracks().forEach((t) => t.stop());
      mic?.getTracks().forEach((t) => t.stop());
      await ctx.close().catch(() => undefined);
      throw e instanceof CaptureError ? e : new CaptureError("failed", `Audio setup failed: ${String(e)}`);
    }
  }

  get running(): boolean {
    return !this.stopped;
  }

  /** Stop capturing and emit the final partial chunk. */
  async stop(): Promise<void> {
    if (this.stopped) return;
    this.stopped = true;
    this.node.port.onmessage = null;
    this.emit(this.chunker.flush());
    for (const s of this.streams) s.getTracks().forEach((t) => t.stop());
    this.node.disconnect();
    await this.ctx.close().catch(() => undefined);
  }
}
