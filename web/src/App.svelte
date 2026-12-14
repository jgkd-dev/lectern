<script lang="ts">
  import { onDestroy, onMount, tick } from "svelte";
  import { api, HttpError, type Segment, type ServerStatus, type Session, type SessionDetail } from "./lib/api";
  import { Capture, CaptureError } from "./lib/capture";
  import { clock, dateTime, duration } from "./lib/format";
  import { assess, worst } from "./lib/health";
  import ModelPicker from "./lib/components/ModelPicker.svelte";
  import Summary from "./lib/components/Summary.svelte";
  import TranscriptTools from "./lib/components/TranscriptTools.svelte";
  import { Outbox, type OutboxStats } from "./lib/outbox";

  const SOURCE_URL = import.meta.env.VITE_SOURCE_URL || "https://github.com/jgkd-dev/lectern";
  const VERSION = "0.2.0";
  const ACTIVE_KEY = "lectern.recording"; // session id while capturing; survives a reload
  const SOUND_RMS = 0.001; // about -60 dBFS

  // server ------------------------------------------------------------------
  let status = $state<ServerStatus | null>(null);
  // Starts as "now" so the page does not flash "offline" before the first poll.
  let lastServerOkAt = $state<number | null>(Date.now());
  let sessions = $state<Session[]>([]);

  // the session on screen ---------------------------------------------------
  let viewId = $state<string | null>(null);
  let detail = $state<SessionDetail | null>(null);
  let segments = $state<Segment[]>([]);
  let lastSegId = 0;

  // capture -----------------------------------------------------------------
  let capture: Capture | null = null;
  let recordingId = $state<string | null>(null);
  let recordingStartedAt = $state<number | null>(null);
  let starting = $state(false);
  let captureEnded = $state<string | null>(null);
  let captureError = $state<string | null>(null);
  let micLost = $state(false);
  let lastAudioAt = $state<number | null>(null);
  let lastSoundAt = $state<number | null>(null);
  let level = $state(0);
  let interruptedId = $state<string | null>(null);

  // options -----------------------------------------------------------------
  let useMic = $state(false);
  let keepAudio = $state(false);
  let title = $state("");
  let vocabulary = $state("");
  // A re-transcribed version of the open lecture, instead of the original.
  let version = $state<number | null>(null);
  let versionSegments = $state<Segment[]>([]);
  const shown = $derived(version === null ? segments : versionSegments);
  let consentOpen = $state(false);
  let consentTicked = $state(false);

  // outbox ------------------------------------------------------------------
  let outbox: Outbox | null = null;
  let box = $state<OutboxStats | null>(null);

  let now = $state(Date.now());
  let transcriptEl = $state<HTMLElement | null>(null);
  let follow = $state(true);

  const recording = $derived(recordingId !== null);
  const viewingLive = $derived(recording && viewId === recordingId);
  const sessionBox = $derived(viewId && box ? box.bySession[viewId] : undefined);

  const problems = $derived(
    assess({
      now,
      recording,
      captureEnded,
      lastAudioAt,
      lastSoundAt,
      serverStatus: status,
      lastServerOkAt,
      outboxPending: box?.pending ?? 0,
      outboxPendingMs: box?.pendingMs ?? 0,
      outboxRejected: box?.rejected ?? 0,
      outboxPersistent: box?.persistent ?? true,
      uploadError: box?.lastError ?? null,
      sessionFailed: detail?.chunk_counts.failed ?? 0,
      sessionPendingMs: recording || viewId ? (detail?.pending_audio_ms ?? 0) : 0,
    }),
  );
  const health = $derived(worst(problems));

  // The page title is what you see from the lecture tab, so it carries the state.
  $effect(() => {
    const base = "lectern.";
    const captureDown = captureEnded !== null || problems.some((p) => p.code === "capture-stalled");
    const elapsed = clock(now - (recordingStartedAt ?? now));
    if (captureDown) document.title = `⚠ NOT CAPTURING · ${base}`;
    else if (recording && health === "error") document.title = `● REC ⚠ PROBLEM ${elapsed} · ${base}`;
    else if (recording && health === "warn") document.title = `● REC ! ${elapsed} · ${base}`;
    else if (recording) document.title = `● REC ${elapsed} · ${base}`;
    else if (health === "error") document.title = `⚠ ${base}`;
    else document.title = base;
  });

  // polling -----------------------------------------------------------------
  let pollTimer: ReturnType<typeof setTimeout> | undefined;
  let clockTimer: ReturnType<typeof setInterval> | undefined;
  let polls = 0;

  async function poll() {
    try {
      status = await api.status();
      lastServerOkAt = Date.now();
      if (polls++ % 5 === 0) sessions = await api.sessions();
      if (viewId) await refreshView();
    } catch {
      /* reported through lastServerOkAt */
    }
  }

  async function refreshView() {
    const id = viewId;
    if (!id) return;
    const [d, fresh] = await Promise.all([api.session(id), api.segments(id, lastSegId)]);
    if (id !== viewId) return;
    detail = d;
    if (fresh.length) {
      lastSegId = Math.max(lastSegId, ...fresh.map((s) => s.id));
      segments = [...segments, ...fresh].sort((a, b) => a.start_ms - b.start_ms || a.id - b.id);
      if (follow) {
        await tick();
        transcriptEl?.scrollTo({ top: transcriptEl.scrollHeight });
      }
    }
  }

  function schedulePoll(delay = 2000) {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      await poll();
      schedulePoll();
    }, delay);
  }

  async function showVersion(id: number | null) {
    if (!viewId) return;
    versionSegments = id === null ? [] : await api.versionSegments(viewId, id).catch(() => []);
    version = id;
  }

  async function openSession(id: string | null) {
    viewId = id;
    detail = null;
    segments = [];
    version = null;
    versionSegments = [];
    lastSegId = 0;
    follow = true;
    if (id) await refreshView().catch(() => undefined);
  }

  // capture -----------------------------------------------------------------

  function askToStart() {
    captureError = null;
    consentTicked = false;
    consentOpen = true;
  }

  async function confirmConsent() {
    consentOpen = false;
    await startRecording(null);
  }

  /** Start capture for a new session (id null) or continue an existing one. */
  async function startRecording(existingId: string | null) {
    if (starting || capture) return;
    starting = true;
    captureError = null;
    captureEnded = null;
    micLost = false;
    let cap: Capture | null = null;
    try {
      const source = import.meta.env.DEV && window.__lecternTestSource ? await window.__lecternTestSource() : undefined;
      // Ask for the tab first, while the click still counts as a user gesture.
      let session: Session | null = null;
      let pendingChunks: Parameters<typeof onChunk>[0][] = [];
      let handler: (c: Parameters<typeof onChunk>[0]) => void = (c) => pendingChunks.push(c);
      let partialHandler: (c: Parameters<typeof onChunk>[0]) => void = () => undefined;
      cap = await Capture.start(
        { mic: useMic, source },
        {
          onChunk: (c) => handler(c),
          onAudio: (rms) => {
            const t = Date.now();
            lastAudioAt = t;
            level = Math.min(1, rms * 8);
            if (rms > SOUND_RMS) lastSoundAt = t;
          },
          onEnded: (reason) => {
            captureEnded = reason;
            finishCapture(false);
          },
          onMicEnded: () => (micLost = true),
          onPartial: (c) => partialHandler(c),
        },
      );
      const runStartedAt = Date.now();
      session = existingId ? await api.session(existingId) : await api.createSession(title.trim(), keepAudio, vocabulary);
      if (!existingId) title = "";
      const id = session.id;

      // Continue numbering and timing after anything already recorded,
      // including chunks still waiting in this browser.
      let nextSeq = 0;
      let afterMs = 0;
      if (existingId) {
        const d = session as SessionDetail;
        nextSeq = d.next_seq;
        afterMs = d.received_until_ms;
        await api.patchSession(id, { ended: false });
      }
      const local = outbox?.stats().bySession[id];
      if (local) {
        nextSeq = Math.max(nextSeq, local.maxSeq + 1);
        afterMs = Math.max(afterMs, local.endMs);
      }
      const offsetMs = Math.max(afterMs, runStartedAt - Date.parse(session.created_at));
      const baseSeq = nextSeq;

      handler = (c) => onChunk(c, id, baseSeq, offsetMs);
      partialHandler = (c) =>
        void outbox?.savePartial({ sessionId: id, seq: baseSeq + c.index, startMs: offsetMs + c.startMs, durationMs: c.durationMs, wav: c.wav });
      for (const c of pendingChunks) handler(c);
      pendingChunks = [];

      capture = cap;
      recordingId = id;
      recordingStartedAt = runStartedAt - offsetMs;
      lastAudioAt = runStartedAt;
      lastSoundAt = runStartedAt;
      interruptedId = null;
      localStorage.setItem(ACTIVE_KEY, id);
      await openSession(id);
      sessions = await api.sessions().catch(() => sessions);
    } catch (e) {
      await cap?.stop();
      captureError =
        e instanceof CaptureError
          ? e.message
          : `Could not start: ${e instanceof Error ? e.message : String(e)}. Is the lectern server running?`;
    } finally {
      starting = false;
    }
  }

  function onChunk(
    c: { index: number; startMs: number; durationMs: number; wav: ArrayBuffer },
    sessionId: string,
    baseSeq: number,
    offsetMs: number,
  ) {
    void outbox?.add({
      sessionId,
      seq: baseSeq + c.index,
      startMs: offsetMs + c.startMs,
      durationMs: c.durationMs,
      wav: c.wav,
    });
  }

  async function stopRecording() {
    await finishCapture(true);
  }

  async function finishCapture(userStopped: boolean) {
    const id = recordingId;
    const cap = capture;
    capture = null;
    await cap?.stop(); // flushes the last partial chunk into the outbox
    recordingId = null;
    recordingStartedAt = null;
    level = 0;
    if (userStopped) {
      localStorage.removeItem(ACTIVE_KEY);
      if (id) await api.patchSession(id, { ended: true }).catch(() => undefined);
    } else if (id) {
      interruptedId = id; // offer to resume
    }
  }

  async function retryFailed() {
    if (!viewId) return;
    await api.retry(viewId).catch((e) => (captureError = String(e)));
    await refreshView().catch(() => undefined);
  }

  // Jump from a summary timestamp to that point of the transcript.
  let highlighted = $state<number | null>(null);
  function jumpTo(ms: number) {
    if (!transcriptEl || !segments.length) return;
    let target = segments[0];
    for (const s of segments) if (s.start_ms <= ms) target = s;
    const el = transcriptEl.querySelector<HTMLElement>(`[data-seg="${target.id}"]`);
    if (!el) return;
    follow = false;
    highlighted = target.id;
    transcriptEl.scrollTo({ top: el.offsetTop - transcriptEl.offsetTop - 12, behavior: "smooth" });
    el.focus({ preventScroll: true });
  }

  function onScroll() {
    if (!transcriptEl) return;
    follow = transcriptEl.scrollHeight - transcriptEl.scrollTop - transcriptEl.clientHeight < 80;
  }

  function beforeUnload(e: BeforeUnloadEvent) {
    if (recording) {
      e.preventDefault();
      e.returnValue = "";
    }
  }

  onMount(async () => {
    clockTimer = setInterval(() => (now = Date.now()), 1000);
    const pending = localStorage.getItem(ACTIVE_KEY);
    if (pending) interruptedId = pending;
    try {
      outbox = await Outbox.open();
      outbox.subscribe((s) => (box = s));
      outbox.start((item) =>
        api.putChunk(item.sessionId, item.seq, item.startMs, item.durationMs, new Blob([item.wav], { type: "audio/wav" })).then(() => undefined),
      );
    } catch (e) {
      captureError = `Browser storage failed to open: ${String(e)}`;
    }
    await poll();
    if (status) keepAudio = status.keep_audio_default;
    // Forget an interrupted recording whose session no longer exists on the server.
    if (interruptedId && status && !sessions.some((x) => x.id === interruptedId)) {
      const gone = await api.session(interruptedId).then(() => false, (e) => e instanceof HttpError && e.status === 404);
      if (gone) {
        localStorage.removeItem(ACTIVE_KEY);
        interruptedId = null;
      }
    }
    await openSession(interruptedId ?? sessions[0]?.id ?? null);
    schedulePoll();
  });

  onDestroy(() => {
    clearTimeout(pollTimer);
    clearInterval(clockTimer);
    outbox?.close();
  });

  const gapsAfter = (seg: Segment, i: number) =>
    (detail?.gaps ?? []).filter((g) => g.from_ms >= seg.start_ms && (i + 1 >= shown.length || g.to_ms <= shown[i + 1].start_ms + 1));
</script>

<svelte:window onbeforeunload={beforeUnload} />

{#if recording}<div class="rec-bar" aria-hidden="true"></div>{/if}

<div class="page">
  <header>
    <img src="/wordmark-dark.svg" alt="lectern." class="wordmark" />
    {#if recording}
      <div class="rec-pill" role="status" aria-live="polite">
        <span class="dot"></span> REC <span class="mono">{clock(now - (recordingStartedAt ?? now))}</span>
        {#if useMic}<span class="mic">+ mic{micLost ? " (lost)" : ""}</span>{/if}
      </div>
    {/if}
    <div class="server" title={status?.model_error ?? ""}>
      {#if status && lastServerOkAt && now - lastServerOkAt < 8000}
        <span class="ok-dot"></span> {status.model} · {status.model_state}
        {#if status.speed !== null}<span class="muted"> · {status.speed.toFixed(2)}× rt</span>{/if}
        · <ModelPicker current={status.model} switching={status.model_switch} />
      {:else}
        <span class="bad-dot"></span> server offline
      {/if}
    </div>
  </header>

  <main>
    <section class="controls card" class:live={recording}>
      {#if recording}
        <div class="row">
          <div class="meter" aria-label="input level"><div style="width:{Math.round(level * 100)}%"></div></div>
          <button class="danger" onclick={stopRecording}>Stop recording</button>
        </div>
        <p class="muted small">
          Capturing tab audio{useMic ? " and your microphone" : ""}. Keep this tab open; you can switch to the lecture.
          Audio is {detail?.keep_audio ? "kept after transcription" : "deleted once transcribed"}.
        </p>
      {:else}
        {#if interruptedId}
          <div class="banner warn">
            <strong>Recording was interrupted.</strong>
            {captureEnded ? `Capture stopped: ${captureEnded}` : "The page was reloaded or closed while capturing."} Nothing transcribed
            is lost.
            <div class="row">
              <button class="primary" disabled={starting} onclick={() => startRecording(interruptedId)}>Resume capture</button>
              <button
                onclick={async () => {
                  const id = interruptedId;
                  interruptedId = null;
                  captureEnded = null;
                  localStorage.removeItem(ACTIVE_KEY);
                  if (id) await api.patchSession(id, { ended: true }).catch(() => undefined);
                }}>Finish session</button
              >
            </div>
          </div>
        {/if}
        <div class="row">
          <input type="text" placeholder="Lecture title (optional)" bind:value={title} maxlength="200" />
          <button class="primary" disabled={starting} onclick={askToStart}>{starting ? "Starting…" : "Start recording"}</button>
        </div>
        <div class="row">
          <input
            type="text"
            placeholder="Module terms (optional), e.g. Vigenère cipher, Kasiski examination"
            bind:value={vocabulary}
            maxlength="2000"
            aria-label="Module vocabulary"
          />
        </div>
        <div class="row options">
          <label><input type="checkbox" bind:checked={useMic} /> Include my microphone</label>
          <label
            title="About 115 MB per hour, in your data folder. Lets you re-transcribe the lecture later with a more accurate model."
            ><input type="checkbox" bind:checked={keepAudio} /> Keep audio (to re-transcribe later)</label
          >
        </div>
        <p class="muted small">
          Join the lecture <strong>in Chrome</strong>, then pick that tab and tick <em>“Also share tab audio”</em>.
          {#if useMic}Use headphones, or the lecture will be picked up twice.{/if}
        </p>
      {/if}
      {#if captureError}<p class="error-text" role="alert">{captureError}</p>{/if}
    </section>

    {#if problems.length}
      <section class="problems" aria-live="assertive">
        {#each problems as p (p.code)}
          <div class="banner {p.level}">
            {p.message}
            {#if p.code === "failed-chunks"}<button class="link" onclick={retryFailed}>Retry</button>{/if}
            {#if p.code === "upload-rejected" || p.code === "upload-failing"}
              <button class="link" onclick={() => outbox?.retryNow(true)}>Retry now</button>
            {/if}
          </div>
        {/each}
      </section>
    {:else if recording}
      <section class="problems"><div class="banner ok">Capturing and transcribing normally.</div></section>
    {/if}

    <div class="columns">
      <div class="main-col">
      {#if viewId && detail}
        <Summary
          sessionId={viewId}
          title={detail.title}
          llm={status?.llm ?? null}
          recording={viewingLive}
          hasTranscript={segments.length > 0}
          onjump={jumpTo}
        />
      {/if}
      <section class="transcript card">
        <div class="head">
          <h2>transcript</h2>
          {#if detail}
            <span class="muted small">
              {detail.title} · transcribed to <span class="mono">{clock(detail.transcribed_until_ms)}</span>
              {#if viewingLive && recordingStartedAt}
                · {duration(Math.max(0, now - recordingStartedAt - detail.transcribed_until_ms))} behind live
              {/if}
            </span>
            <a class="small" href={api.transcriptUrl(detail.id, version)} download>Download .txt</a>
          {/if}
        </div>
        {#if detail && status}
          <TranscriptTools
            {detail}
            currentModel={status.model}
            {version}
            onversion={showVersion}
            onvocabulary={(v) => detail && (detail.vocabulary = v)}
          />
        {/if}
        <div class="lines" bind:this={transcriptEl} onscroll={onScroll} aria-live="off">
          {#if !viewId}
            <p class="muted">Start a recording, or open a saved lecture.</p>
          {:else if shown.length === 0}
            <p class="muted">
              {#if recording}Listening… the first lines appear about 15–20 s after speech starts.{:else}No transcript yet.{/if}
            </p>
          {/if}
          {#each shown as s, i (s.id)}
            <p class="line" class:hl={highlighted === s.id} data-seg={s.id} tabindex="-1">
              <span class="ts mono">{clock(s.start_ms)}</span> <span>{s.text}</span>
            </p>
            {#each gapsAfter(s, i) as g}
              <p class="gap muted small">no audio {clock(g.from_ms)}–{clock(g.to_ms)}</p>
            {/each}
          {/each}
          {#if detail && (detail.pending_audio_ms > 0 || (sessionBox?.pending ?? 0) > 0)}
            <p class="pending muted small">
              ⋯ {duration(detail.pending_audio_ms + (viewId === recordingId ? (box?.pendingMs ?? 0) : 0))} of audio waiting to be transcribed
            </p>
          {/if}
        </div>
        {#if !follow && segments.length}
          <button class="jump" onclick={() => { follow = true; transcriptEl?.scrollTo({ top: transcriptEl.scrollHeight }); }}>Jump to latest</button>
        {/if}
      </section>
      </div>

      <aside class="sessions card">
        <h3>lectures</h3>
        {#if sessions.length === 0}<p class="muted small">Nothing recorded yet.</p>{/if}
        <ul>
          {#each sessions as s (s.id)}
            <li>
              <button class="session" class:active={s.id === viewId} onclick={() => openSession(s.id)}>
                <span class="t">{s.title}{#if s.id === recordingId} <span class="rec-text">● rec</span>{/if}</span>
                <span class="muted small">
                  {dateTime(s.created_at)} · {duration(s.duration_ms ?? 0)}
                  {#if s.failed_chunks}· <span class="warn-text">{s.failed_chunks} failed</span>{/if}
                </span>
              </button>
            </li>
          {/each}
        </ul>
      </aside>
    </div>
  </main>

  <footer class="muted small">
    lectern. {VERSION} · audio is transcribed on this machine · <a href={SOURCE_URL} rel="noopener">source code</a> (AGPL-3.0-or-later)
  </footer>
</div>

{#if consentOpen}
  <div class="modal-back" role="presentation">
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="consent-title">
      <h2 id="consent-title">before you record</h2>
      <ul>
        <li>Check that your institution's policy allows recording this lecture.</li>
        <li>Tell the lecturer, and anyone else who can be heard, that you are transcribing.</li>
        <li>
          Audio is transcribed on this machine and {keepAudio ? "kept after transcription (you chose this)" : "deleted once transcribed"}.
          Audio that fails to transcribe is kept so it can be retried.
        </li>
      </ul>
      <label class="tick"><input type="checkbox" bind:checked={consentTicked} /> I have permission to record this lecture.</label>
      <div class="row end">
        <button onclick={() => (consentOpen = false)}>Cancel</button>
        <button class="primary" disabled={!consentTicked} onclick={confirmConsent}>Choose tab and start</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .page {
    max-width: 1180px;
    margin: 0 auto;
    padding: 1.25rem 1.25rem 2rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
    min-height: 100vh;
  }
  header {
    display: flex;
    align-items: center;
    gap: 1rem;
    flex-wrap: wrap;
  }
  .wordmark {
    height: 40px;
  }
  .server {
    margin-left: auto;
    font-size: 0.875rem;
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .ok-dot,
  .bad-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
    display: inline-block;
  }
  .bad-dot {
    background: var(--rec);
  }
  .rec-bar {
    position: fixed;
    inset: 0 0 auto 0;
    height: 5px;
    background: var(--rec);
    z-index: 10;
    animation: pulse 1.6s ease-in-out infinite;
  }
  .rec-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    background: color-mix(in srgb, var(--rec) 18%, transparent);
    border: 2px solid var(--rec);
    color: var(--rec);
    font-weight: 800;
    border-radius: 999px;
    padding: 0.3rem 0.9rem;
  }
  .rec-pill .dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: var(--rec);
    animation: pulse 1.2s ease-in-out infinite;
  }
  .rec-pill .mic {
    font-weight: 600;
  }
  .rec-text {
    color: var(--rec);
    font-weight: 800;
  }
  @keyframes pulse {
    50% {
      opacity: 0.35;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .rec-bar,
    .rec-pill .dot {
      animation: none;
    }
  }
  main {
    display: flex;
    flex-direction: column;
    gap: 1rem;
    flex: 1;
  }
  .controls.live {
    border-color: var(--rec);
    box-shadow: 0 0 0 1px var(--rec);
  }
  .row {
    display: flex;
    gap: 0.75rem;
    align-items: center;
    flex-wrap: wrap;
  }
  .row.end {
    justify-content: flex-end;
  }
  .row input[type="text"] {
    flex: 1;
    min-width: 14rem;
  }
  .options {
    margin-top: 0.75rem;
  }
  .options label {
    display: flex;
    gap: 0.4rem;
    align-items: center;
  }
  .small {
    font-size: 0.875rem;
  }
  .controls p {
    margin: 0.75rem 0 0;
  }
  .meter {
    flex: 1;
    min-width: 10rem;
    height: 10px;
    border-radius: 999px;
    background: var(--bg);
    border: 1px solid var(--border);
    overflow: hidden;
  }
  .meter div {
    height: 100%;
    background: var(--rec);
    transition: width 80ms linear;
  }
  .problems {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  .banner {
    border-radius: var(--radius);
    padding: 0.7rem 1rem;
    border: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    gap: 0.75rem;
    align-items: baseline;
    flex-wrap: wrap;
  }
  .banner.error {
    border-color: var(--rec);
    background: color-mix(in srgb, var(--rec) 16%, var(--surface));
    color: #fecaca;
    font-weight: 700;
  }
  .banner.warn {
    border-color: var(--warn);
    background: color-mix(in srgb, var(--warn) 12%, var(--surface));
    color: #fde68a;
  }
  .banner.ok {
    border-color: var(--accent-strong);
    color: var(--accent);
  }
  .controls .banner {
    flex-direction: column;
    align-items: flex-start;
    margin-bottom: 1rem;
  }
  .error-text {
    color: var(--rec);
    font-weight: 700;
  }
  .warn-text {
    color: var(--warn);
  }
  .columns {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 280px;
    gap: 1rem;
    flex: 1;
    min-height: 0;
  }
  @media (max-width: 860px) {
    .columns {
      grid-template-columns: 1fr;
    }
  }
  .main-col {
    display: flex;
    flex-direction: column;
    gap: 1rem;
    min-width: 0;
  }
  .line.hl {
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border-radius: 6px;
  }
  .line:focus {
    outline: none;
  }
  .transcript {
    display: flex;
    flex-direction: column;
    min-height: 420px;
    position: relative;
  }
  .transcript .head {
    display: flex;
    gap: 0.75rem;
    align-items: baseline;
    flex-wrap: wrap;
    margin-bottom: 0.75rem;
  }
  .transcript .head a {
    margin-left: auto;
  }
  .lines {
    flex: 1;
    overflow-y: auto;
    max-height: 62vh;
    padding-right: 0.5rem;
  }
  .line {
    margin: 0 0 0.5rem;
    display: grid;
    grid-template-columns: 5.5rem 1fr;
    gap: 0.5rem;
  }
  .ts {
    color: var(--fg-muted);
    font-size: 0.85rem;
    padding-top: 0.15rem;
  }
  .gap,
  .pending {
    margin: 0.25rem 0 0.75rem 6rem;
    font-style: italic;
  }
  .jump {
    position: absolute;
    right: 1.25rem;
    bottom: 1.25rem;
  }
  .sessions ul {
    list-style: none;
    padding: 0;
    margin: 0.75rem 0 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    max-height: 62vh;
    overflow-y: auto;
  }
  .session {
    width: 100%;
    text-align: left;
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
    background: transparent;
    padding: 0.5rem 0.75rem;
  }
  .session.active {
    border-color: var(--accent);
  }
  .session .t {
    font-weight: 700;
  }
  footer {
    text-align: center;
  }
  .modal-back {
    position: fixed;
    inset: 0;
    background: rgba(1, 4, 9, 0.72);
    display: grid;
    place-items: center;
    padding: 1rem;
    z-index: 20;
  }
  .modal {
    max-width: 34rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }
  .modal ul {
    margin: 0;
    padding-left: 1.2rem;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .tick {
    display: flex;
    gap: 0.5rem;
    align-items: center;
    font-weight: 700;
  }
</style>
