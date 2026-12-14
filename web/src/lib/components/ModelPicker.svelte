<script lang="ts">
  import { api, type ModelSwitch, type WhisperModel } from "../api";

  interface Props {
    current: string;
    switching: ModelSwitch | null;
  }

  let { current, switching }: Props = $props();

  let open = $state(false);
  let models = $state<WhisperModel[]>([]);
  let error = $state<string | null>(null);

  const busy = $derived(switching?.state === "downloading" || switching?.state === "loading");

  async function show() {
    open = !open;
    if (!open) return;
    error = null;
    try {
      models = (await api.models()).models;
    } catch (e) {
      error = `Could not list the models: ${e instanceof Error ? e.message : String(e)}`;
    }
  }

  async function choose(name: string) {
    error = null;
    try {
      await api.switchModel(name);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
  }

  const size = (mb: number) => (mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${mb} MB`);
</script>

<div class="picker">
  <button class="link" onclick={show} aria-expanded={open} title="Choose the Whisper model">change model</button>
  {#if busy && switching}
    <span class="muted small">
      → {switching.target}: {switching.state === "downloading"
        ? `downloading${switching.progress !== null ? ` ${Math.round(switching.progress * 100)}%` : ""}`
        : "loading"}
    </span>
  {:else if switching?.state === "error"}
    <span class="error-text small" title={switching.error ?? ""}>switch failed</span>
  {/if}

  {#if open}
    <div class="panel card" role="dialog" aria-label="Whisper models">
      <p class="small">
        A new model is downloaded and loaded first. Until it is ready, transcription carries on with
        <strong>{current}</strong>, so nothing stops mid-lecture.
      </p>
      {#if switching?.state === "error"}<p class="error-text small">Last switch failed: {switching.error}</p>{/if}
      {#if error}<p class="error-text small" role="alert">{error}</p>{/if}
      <ul>
        {#each models as m (m.name)}
          <li>
            <div>
              <strong class="mono">{m.name}</strong>
              <span class="muted small">{size(m.size_mb)}{m.downloaded ? " · downloaded" : ""}</span>
              <div class="muted small">{m.note}</div>
            </div>
            {#if m.name === current}
              <span class="small">in use</span>
            {:else if busy && switching?.target === m.name}
              <span class="small">{switching.state}…</span>
            {:else}
              <button disabled={busy} onclick={() => choose(m.name)}>
                {m.downloaded ? "Use" : "Download and use"}
              </button>
            {/if}
          </li>
        {/each}
      </ul>
      <div class="row end"><button onclick={() => (open = false)}>Close</button></div>
    </div>
  {/if}
</div>

<style>
  .picker {
    position: relative;
    display: inline-flex;
    gap: 0.5rem;
    align-items: baseline;
  }
  .small {
    font-size: 0.85rem;
  }
  .panel {
    position: absolute;
    right: 0;
    top: 1.75rem;
    width: min(28rem, 90vw);
    z-index: 30;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  li {
    display: flex;
    justify-content: space-between;
    gap: 0.75rem;
    align-items: center;
  }
  .row.end {
    display: flex;
    justify-content: flex-end;
  }
  .error-text {
    color: var(--rec);
    font-weight: 700;
  }
</style>
