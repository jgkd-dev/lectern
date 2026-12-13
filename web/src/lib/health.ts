/**
 * Turns everything we know about capture, upload and transcription into a
 * short list of problems, worst first. Pure, so every rule is unit tested.
 */
import type { ServerStatus } from "./api";

export type Level = "ok" | "warn" | "error";

export interface Problem {
  level: Exclude<Level, "ok">;
  code: string;
  message: string;
}

export interface HealthInput {
  now: number;
  recording: boolean;
  captureEnded: string | null; // why capture stopped on its own, if it did
  lastAudioAt: number | null; // last time audio frames arrived from the worklet
  lastSoundAt: number | null; // last time those frames were not silent
  serverStatus: ServerStatus | null;
  lastServerOkAt: number | null;
  outboxPending: number;
  outboxPendingMs: number;
  outboxRejected: number;
  outboxPersistent: boolean;
  uploadError: string | null;
  sessionFailed: number;
  // Audio the server has received but not transcribed yet, for the open session.
  sessionPendingMs: number;
}

export const LIMITS = {
  stallMs: 5000, // no frames from the audio thread
  silenceMs: 45000,
  serverDownMs: 8000,
  behindWarnMs: 60000,
  behindErrorMs: 180000,
};

const secs = (ms: number) => `${Math.round(ms / 1000)} s`;

export function assess(h: HealthInput): Problem[] {
  const p: Problem[] = [];
  const add = (level: Problem["level"], code: string, message: string) => p.push({ level, code, message });

  if (h.captureEnded) add("error", "capture-ended", `Capture stopped: ${h.captureEnded}`);

  if (h.recording && !h.captureEnded) {
    const sinceAudio = h.lastAudioAt === null ? 0 : h.now - h.lastAudioAt;
    if (sinceAudio > LIMITS.stallMs) add("error", "capture-stalled", `Capture stalled: no audio data for ${secs(sinceAudio)}.`);
    else if (h.lastSoundAt !== null && h.now - h.lastSoundAt > LIMITS.silenceMs)
      add("warn", "silence", `Silent for ${secs(h.now - h.lastSoundAt)}. Is the lecture muted, or was tab audio not shared?`);
  }

  const serverDown = h.lastServerOkAt === null || h.now - h.lastServerOkAt > LIMITS.serverDownMs;
  if (serverDown) {
    add(
      "error",
      "server-down",
      h.recording
        ? "Can't reach the lectern server. Audio is being saved in this browser and will upload when it is back."
        : "Can't reach the lectern server. Is `docker compose up` running?",
    );
  }

  const st = h.serverStatus;
  if (st && !serverDown) {
    if (!st.worker_alive || st.worker_stalled)
      add("error", "worker-stopped", "Transcription has stopped on the server. Audio is kept; restart the api container.");
    if (st.model_state === "error")
      add("error", "model-error", `Whisper model ${st.model} failed to load: ${st.model_error ?? "unknown error"}. Retrying every 30 s.`);
    else if (st.model_state === "loading")
      add("warn", "model-loading", `Loading Whisper model ${st.model}. The first run downloads it; audio queues meanwhile.`);
  }

  if (h.uploadError && h.outboxPending > 0 && !serverDown)
    add("warn", "upload-failing", `Uploads are failing (${h.uploadError}). Retrying; audio is kept in this browser.`);
  if (h.outboxRejected > 0)
    add("error", "upload-rejected", `${h.outboxRejected} chunk(s) were refused by the server and are held in this browser.`);
  if (!h.outboxPersistent)
    add("warn", "no-storage", "Browser storage is unavailable, so unsent audio would be lost on reload.");

  const behind = h.sessionPendingMs + h.outboxPendingMs;
  if (behind > LIMITS.behindErrorMs)
    add("error", "behind", `Transcription is ${secs(behind)} behind and not catching up. Use a smaller model (WHISPER_MODEL).`);
  else if (behind > LIMITS.behindWarnMs) add("warn", "behind", `Transcription is ${secs(behind)} behind.`);
  else if (st && st.speed !== null && st.speed > 1 && h.recording)
    add("warn", "slow", `Transcribing slower than real time (${st.speed.toFixed(2)}× audio length).`);

  if (h.sessionFailed > 0)
    add("warn", "failed-chunks", `${h.sessionFailed} chunk(s) failed to transcribe. Their audio is kept; use Retry.`);

  return p.sort((a, b) => (a.level === b.level ? 0 : a.level === "error" ? -1 : 1));
}

export function worst(p: Problem[]): Level {
  if (p.some((x) => x.level === "error")) return "error";
  if (p.length) return "warn";
  return "ok";
}
