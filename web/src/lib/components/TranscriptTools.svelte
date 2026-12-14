<script lang="ts">
  import { onDestroy } from "svelte";
  import { api, type SessionDetail, type Version } from "../api";

  interface Props {
    detail: SessionDetail;
    currentModel: string;
    /** The version shown: null for the original transcript. */
    version: number | null;
    onversion: (id: number | null) => void;
    onvocabulary: (vocabulary: string) => void;
  }

  let { detail, currentModel, version, onversion, onvocabulary }: Props = $props();

  const MODELS = ["small.en", "medium.en", "large-v3-turbo"];

  let versions = $state<Version[]>([]);
  let editing = $state(false);
  let vocab = $state("");
  let pick = $state("medium.en");
  let error = $state<string | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;

  const active = $derived(versions.find((v) => v.status === "queued" || v.status === "running") ?? null);
  const done = $derived(versions.filter((v) => v.status === "done"));

  async function load(id: string) {
    try {
      const v = await api.versions(id);
      if (id === sessionId) versions = v;
    } catch {
      /* shown as no versions */
    }
    clearTimeout(timer);
    timer = setTimeout(() => load(sessionId), active ? 3000 : 20000);
  }

  // The app refreshes `detail` every few seconds; reset only when the lecture changes.
  const sessionId = $derived(detail.id);
  $effect(() => {
    const id = sessionId;
    versions = [];
    editing = false;
    void load(id);
  });

  onDestroy(() => clearTimeout(timer));

  async function saveVocab() {
    error = null;
    try {
      const s = await api.patchSession(detail.id, { vocabulary: vocab });
      onvocabulary(s.vocabulary);
      editing = false;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
  }

  async function retranscribe() {
    error = null;
    try {
      await api.startVersion(detail.id, pick);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
    void load(detail.id);
  }

  async function cancel() {
    if (active) await api.cancelVersion(detail.id, active.id).catch(() => undefined);
    void load(detail.id);
  }
</script>

<div class="tools small">
  <div class="row">
    <span class="muted">Vocabulary:</span>
    {#if editing}
      <input
        type="text"
        bind:value={vocab}
        maxlength="2000"
        placeholder="Module terms, comma-separated"
        aria-label="Vocabulary"
      />
      <button onclick={saveVocab}>Save</button>
      <button class="link" onclick={() => (editing = false)}>Cancel</button>
    {:else}
      <span>{detail.vocabulary || "none"}</span>
      <button class="link" onclick={() => { vocab = detail.vocabulary; editing = true; }}>edit</button>
    {/if}
  </div>
  {#if editing}
    <p class="muted">Helps Whisper spell names and terms. Used for audio transcribed from now on.</p>
  {/if}

  <div class="row">
    {#if done.length}
      <label>
        <span class="muted">Showing:</span>
        <select value={version ?? ""} onchange={(e) => onversion(e.currentTarget.value ? Number(e.currentTarget.value) : null)}>
          <option value="">original</option>
          {#each done as v (v.id)}<option value={v.id}>{v.model}, re-transcribed</option>{/each}
        </select>
      </label>
    {/if}

    {#if active}
      <span>
        Re-transcribing with <strong>{active.model}</strong>:
        {active.downloading ? "downloading the model" : `${active.chunks_done} of ${active.chunks_total} chunks`}.
        Live transcription goes first.
      </span>
      <button class="link" onclick={cancel}>Cancel</button>
    {:else if detail.audio_kept_chunks > 0}
      <label>
        <span class="muted">Re-transcribe with</span>
        <select bind:value={pick}>
          {#each MODELS.filter((m) => m !== currentModel) as m (m)}<option value={m}>{m}</option>{/each}
        </select>
      </label>
      <button onclick={retranscribe}>Re-transcribe</button>
      <span class="muted">The original is kept.</span>
    {:else if !detail.keep_audio}
      <span class="muted">To re-transcribe a lecture later with a more accurate model, tick “Keep audio” before recording.</span>
    {/if}
  </div>
  {#each versions.filter((v) => v.status === "failed") as v (v.id)}
    <p class="error-text">Re-transcription with {v.model} failed: {v.error}</p>
  {/each}
  {#if error}<p class="error-text" role="alert">{error}</p>{/if}
</div>

<style>
  .tools {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    margin-bottom: 0.6rem;
  }
  .small {
    font-size: 0.875rem;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
  }
  .row input {
    flex: 1;
    min-width: 12rem;
  }
  p {
    margin: 0;
  }
  .error-text {
    color: var(--rec);
    font-weight: 700;
  }
</style>
