<script lang="ts">
  import { onDestroy } from "svelte";
  import { api, type LlmStatus, type SummaryItem, type SummaryJob } from "../api";
  import { clock } from "../format";
  import { approxTokens, copyText, promptSize, type CopyResult } from "../handoff";

  interface Props {
    sessionId: string;
    title: string;
    llm: LlmStatus | null;
    recording: boolean;
    hasTranscript: boolean;
    onjump: (ms: number) => void;
  }

  let { sessionId, title, llm, recording, hasTranscript, onjump }: Props = $props();

  let latest = $state<SummaryJob | null>(null);
  let done = $state<SummaryJob | null>(null);
  let error = $state<string | null>(null);
  let confirmOpen = $state(false);
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  const active = $derived(latest?.status === "queued" || latest?.status === "running");
  // What to show: the latest job if it finished, else the last finished one.
  const shown = $derived(latest?.status === "done" ? latest : done);
  const pct = $derived(
    latest?.sections_total ? Math.round((100 * (latest.sections_done ?? 0)) / latest.sections_total) : 0,
  );

  async function load(id: string) {
    try {
      const r = await api.summary(id);
      if (id !== sessionId) return;
      latest = r.latest;
      done = r.done;
      error = null;
    } catch (e) {
      error = `Could not load the summary: ${e instanceof Error ? e.message : String(e)}`;
    }
    clearTimeout(timer);
    // Poll while a job runs; otherwise refresh now and then (to notice "stale").
    timer = setTimeout(() => load(sessionId), active ? 2000 : 15000);
  }

  $effect(() => {
    const id = sessionId;
    latest = null;
    done = null;
    confirmOpen = false;
    handoffOpen = false;
    void load(id);
  });

  // "Copy for your own model": needs no model here, only the transcript.
  let handoffOpen = $state(false);
  let handoffText = $state<string | null>(null);
  let handoffError = $state<string | null>(null);
  let copied = $state<CopyResult | null>(null);
  const handoffSize = $derived(handoffText ? promptSize(handoffText) : null);

  async function openHandoff() {
    handoffOpen = true;
    handoffText = null;
    handoffError = null;
    copied = null;
    const id = sessionId;
    try {
      const text = await api.prompt(id);
      if (id === sessionId) handoffText = text;
    } catch (e) {
      handoffError = `Could not build the prompt: ${e instanceof Error ? e.message : String(e)}`;
    }
  }

  async function copyHandoff() {
    if (handoffText) copied = await copyText(handoffText);
  }

  onDestroy(() => clearTimeout(timer));

  function ask() {
    error = null;
    if (llm?.hosted) confirmOpen = true;
    else void start(false);
  }

  async function start(confirmHosted: boolean) {
    confirmOpen = false;
    busy = true;
    try {
      latest = await api.startSummary(sessionId, confirmHosted);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
      void load(sessionId);
    }
  }

  async function cancel() {
    if (!latest) return;
    await api.cancelSummary(sessionId, latest.id).catch(() => undefined);
    void load(sessionId);
  }

  const lists: { key: "key_points" | "definitions" | "actions" | "questions"; label: string }[] = [
    { key: "key_points", label: "key points" },
    { key: "definitions", label: "definitions" },
    { key: "actions", label: "actions and deadlines" },
    { key: "questions", label: "open questions" },
  ];

  const modelLabel = $derived(llm ? `${llm.model} · ${llm.hosted ? "hosted at " : "local, "}${llm.endpoint}` : "");
  const buttonLabel = $derived(latest?.status === "failed" ? "Retry summary" : shown ? "Summarise again" : "Summarise");
</script>

{#snippet item(i: SummaryItem, key: string)}
  <li>
    <button class="ts mono" title="Show in transcript" onclick={() => onjump(i.ts_ms)}>{clock(i.ts_ms)}</button>
    <span>
      {#if key === "definitions"}<strong>{i.term}</strong>: {i.definition}
      {:else}{i.text}{#if i.due}<span class="due"> · due {i.due}</span>{/if}{/if}
    </span>
  </li>
{/snippet}

<section class="summary card" aria-busy={active}>
  <div class="head">
    <h2>summary</h2>
    {#if llm}<span class="muted small" class:hosted={llm.hosted}>{modelLabel}</span>{/if}
    <div class="actions">
      <a class="small" href={api.exportUrl(sessionId)} download>Export .md</a>
      <button disabled={!hasTranscript} onclick={openHandoff}>Copy for your own model</button>
      {#if active}
        <button onclick={cancel}>Cancel</button>
      {:else}
        <button class="primary" disabled={busy || !hasTranscript || llm?.state === "pulling"} onclick={ask}>
          {buttonLabel}
        </button>
      {/if}
    </div>
  </div>

  {#if llm?.state === "pulling"}
    <p class="muted small">
      Downloading {llm.model}{llm.pull_progress !== null ? ` (${Math.round(llm.pull_progress * 100)}%)` : ""}. Summaries
      can start when it finishes.
    </p>
  {:else if llm && (llm.state === "unreachable" || llm.state === "error" || llm.state === "missing")}
    <p class="warn-text small">The summary model is not available: {llm.error}</p>
  {/if}

  {#if active && latest}
    <div class="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div style="width:{pct}%"></div>
    </div>
    <p class="muted small">
      {latest.phase ?? (latest.status === "queued" ? "Queued" : "Starting")}
      {#if latest.sections_total}· {latest.sections_done} of {latest.sections_total} sections done{/if}.
      Live transcription always goes first.
    </p>
  {/if}

  {#if latest?.status === "failed"}
    <p class="error-text small" role="alert">
      Summary failed: {latest.error}. The transcript is unchanged. Retry picks up where it stopped.
    </p>
  {/if}
  {#if error}<p class="error-text small" role="alert">{error}</p>{/if}

  {#if shown?.result}
    {#if shown.stale && !active}
      <p class="muted small">The transcript has grown since this summary was made.</p>
    {/if}
    <p class="overview">{shown.result.summary}</p>
    {#if shown.result.note}<p class="muted small">{shown.result.note}</p>{/if}
    {#each lists as l (l.key)}
      {#if shown.result[l.key].length}
        <h3>{l.label}</h3>
        <ul>
          {#each shown.result[l.key] as i, n (n)}{@render item(i, l.key)}{/each}
        </ul>
      {/if}
    {/each}
    <p class="muted small">Written by {shown.model}. It may contain mistakes: check it against the transcript.</p>
  {:else if !active && latest?.status !== "failed"}
    <p class="muted small">
      {#if !hasTranscript}Nothing to summarise yet.
      {:else}Summarise the transcript into an overview, key points, definitions, actions and open questions{recording
          ? ", as far as it goes"
          : ""}.{/if}
    </p>
  {/if}
</section>

{#if confirmOpen && llm}
  <div class="modal-back" role="presentation">
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="hosted-title">
      <h2 id="hosted-title">send the transcript</h2>
      <p>
        The summary model is hosted at <strong>{llm.endpoint}</strong>. Summarising sends the transcript of
        <strong>{title}</strong> to it: the text leaves this machine, and that service's terms and privacy policy apply.
      </p>
      <p class="muted small">To keep everything local, point LLM_BASE_URL at Ollama in .env.</p>
      <div class="row end">
        <button onclick={() => (confirmOpen = false)}>Cancel</button>
        <button class="primary" onclick={() => start(true)}>Send and summarise</button>
      </div>
    </div>
  </div>
{/if}

{#if handoffOpen}
  <div class="modal-back" role="presentation">
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="handoff-title">
      <h2 id="handoff-title">copy for your own model</h2>
      <p>
        This copies the summary instructions and the full transcript of <strong>{title}</strong>, to paste into any
        chatbot or local model. It asks for the same sections as the built-in summary.
      </p>
      <p class="warn-text">
        Where you paste it decides where the transcript goes. In an online chatbot, the transcript leaves this machine,
        and that service's terms and privacy policy apply. A model running on your own computer keeps it local.
      </p>
      {#if recording}<p class="muted small">Recording is still going: this copies the transcript so far.</p>{/if}

      {#if handoffError}
        <p class="error-text small" role="alert">{handoffError}</p>
      {:else if !handoffSize}
        <p class="muted small">Preparing…</p>
      {:else}
        <p class="muted small">
          {handoffSize.words.toLocaleString("en-GB")} words, {approxTokens(handoffSize)}.
        </p>
        {#if handoffSize.tooLong}
          <p class="small">
            This is long: some chat boxes refuse or cut off a paste this size, and a small local model may read only
            part of it. Download the file and attach it instead, or use a model whose context window holds at least {approxTokens(
              handoffSize,
            )}.
          </p>
        {/if}
      {/if}

      {#if copied === "copied"}
        <p class="small" role="status">Copied. Paste it into your model.</p>
      {:else if copied}
        <p class="error-text small" role="alert">
          {copied === "unavailable"
            ? "This browser only allows copying on a secure page (https or localhost)."
            : "The browser did not allow copying."} Download the file instead.
        </p>
      {/if}

      <div class="row end">
        <button onclick={() => (handoffOpen = false)}>Close</button>
        <a
          class="button"
          class:primary={handoffSize?.tooLong || (copied !== null && copied !== "copied")}
          href={api.promptDownloadUrl(sessionId)}
          download>Download .txt</a
        >
        <button
          class:primary={!handoffSize?.tooLong && copied === null}
          disabled={!handoffText}
          onclick={copyHandoff}>Copy</button
        >
      </div>
    </div>
  </div>
{/if}

<style>
  .head {
    display: flex;
    gap: 0.75rem;
    align-items: baseline;
    flex-wrap: wrap;
    margin-bottom: 0.75rem;
  }
  .head .actions {
    margin-left: auto;
    display: flex;
    gap: 0.75rem;
    align-items: center;
  }
  .hosted {
    color: var(--warn);
  }
  .small {
    font-size: 0.875rem;
  }
  .overview {
    margin: 0 0 1rem;
  }
  h3 {
    font-size: 1rem;
    margin: 1rem 0 0.4rem;
  }
  ul {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
  }
  li {
    display: grid;
    grid-template-columns: 5.5rem 1fr;
    gap: 0.5rem;
  }
  .ts {
    background: none;
    border: none;
    padding: 0.1rem 0 0;
    font-weight: 400;
    font-size: 0.85rem;
    color: var(--accent);
    text-align: left;
    cursor: pointer;
  }
  .due {
    color: var(--warn);
  }
  .progress {
    height: 8px;
    border-radius: 999px;
    background: var(--bg);
    border: 1px solid var(--border);
    overflow: hidden;
  }
  .progress div {
    height: 100%;
    background: var(--accent);
    transition: width 300ms ease;
  }
  .error-text {
    color: var(--rec);
    font-weight: 700;
  }
  .warn-text {
    color: var(--warn);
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
    gap: 0.75rem;
  }
  .row {
    display: flex;
    gap: 0.75rem;
  }
  .row.end {
    justify-content: flex-end;
  }
</style>
