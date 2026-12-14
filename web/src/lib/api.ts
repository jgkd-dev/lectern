export interface Session {
  id: string;
  title: string;
  created_at: string;
  ended_at: string | null;
  keep_audio: boolean;
  vocabulary: string;
  segment_count?: number;
  duration_ms?: number;
  failed_chunks?: number;
}

export interface FailedChunk {
  id: number;
  seq: number;
  start_ms: number;
  duration_ms: number;
  error: string | null;
  has_audio: boolean;
}

export interface SessionDetail extends Session {
  chunk_counts: { queued: number; processing: number; done: number; failed: number };
  received_until_ms: number;
  transcribed_until_ms: number;
  pending_audio_ms: number;
  next_seq: number;
  failed: FailedChunk[];
  gaps: { from_ms: number; to_ms: number }[];
  audio_kept_chunks: number;
}

export interface Segment {
  id: number;
  chunk_id: number;
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface ServerStatus {
  version: string;
  model: string;
  model_state: "loading" | "ready" | "error";
  model_error: string | null;
  worker_alive: boolean;
  worker_stalled: boolean;
  last_error: string | null;
  queued_chunks: number;
  queued_audio_ms: number;
  speed: number | null;
  keep_audio_default: boolean;
  model_switch: ModelSwitch;
  llm: LlmStatus;
}

export interface ModelSwitch {
  current: string;
  target: string | null;
  state: "downloading" | "loading" | "error" | null;
  error: string | null;
  progress: number | null;
}

export interface WhisperModel {
  name: string;
  size_mb: number;
  note: string;
  downloaded: boolean;
}

/** A re-transcription of kept audio with another model. */
export interface Version {
  id: number;
  model: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  created_at: string;
  finished_at: string | null;
  chunks_total: number;
  chunks_done: number;
  error: string | null;
  downloading: boolean;
}

export interface LlmStatus {
  model: string;
  endpoint: string;
  hosted: boolean;
  state: "unknown" | "ready" | "missing" | "unreachable" | "pulling" | "error";
  error: string | null;
  pull_progress: number | null;
}

export interface SummaryItem {
  ts_ms: number;
  text?: string;
  term?: string;
  definition?: string;
  due?: string;
}

export interface SummaryResult {
  summary: string;
  key_points: SummaryItem[];
  definitions: SummaryItem[];
  actions: SummaryItem[];
  questions: SummaryItem[];
  sections: { from_ms: number; to_ms: number; summary: string }[];
  note: string | null;
}

export interface SummaryJob {
  id: number;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  model: string;
  endpoint: string;
  hosted: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  sections_total: number | null;
  sections_done: number;
  phase: string | null;
  error: string | null;
  result: SummaryResult | null;
  stale: boolean;
}

export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit, timeoutMs = 10000): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(path, { ...init, signal: ctrl.signal });
    if (!res.ok) {
      let detail: unknown = res.statusText;
      try {
        detail = (await res.json()).detail ?? detail;
      } catch {
        /* not JSON */
      }
      throw new HttpError(res.status, `${res.status} ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

async function callText(path: string): Promise<string> {
  const res = await fetch(path, { signal: AbortSignal.timeout(30000) });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new HttpError(res.status, `${res.status} ${detail}`);
  }
  return res.text();
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  status: () => call<ServerStatus>("/api/status", undefined, 5000),
  sessions: () => call<Session[]>("/api/sessions"),
  createSession: (title: string, keepAudio: boolean, vocabulary = "") =>
    call<Session>("/api/sessions", json("POST", { title, keep_audio: keepAudio, vocabulary })),
  session: (id: string) => call<SessionDetail>(`/api/sessions/${id}`),
  patchSession: (id: string, patch: { title?: string; keep_audio?: boolean; ended?: boolean; vocabulary?: string }) =>
    call<Session>(`/api/sessions/${id}`, json("PATCH", patch)),
  segments: (id: string, afterId: number) => call<Segment[]>(`/api/sessions/${id}/segments?after_id=${afterId}`),
  retry: (id: string) => call<{ requeued: number }>(`/api/sessions/${id}/retry`, { method: "POST" }),
  putChunk: (id: string, seq: number, startMs: number, durationMs: number, wav: Blob) =>
    call<{ id: number; status: string }>(
      `/api/sessions/${id}/chunks/${seq}?start_ms=${Math.round(startMs)}&duration_ms=${Math.round(durationMs)}`,
      { method: "PUT", headers: { "Content-Type": "audio/wav" }, body: wav },
      30000,
    ),
  summary: (id: string) => call<{ latest: SummaryJob | null; done: SummaryJob | null }>(`/api/sessions/${id}/summary`),
  startSummary: (id: string, confirmHosted: boolean) =>
    call<SummaryJob>(`/api/sessions/${id}/summaries`, json("POST", { confirm_hosted: confirmHosted })),
  cancelSummary: (id: string, jobId: number) =>
    call<SummaryJob>(`/api/sessions/${id}/summaries/${jobId}/cancel`, { method: "POST" }),
  exportUrl: (id: string, opts: { summary?: boolean; transcript?: boolean; version?: number | null } = {}) =>
    `/api/sessions/${id}/export.md?summary=${opts.summary ?? true}&transcript=${opts.transcript ?? true}` +
    (opts.version ? `&version=${opts.version}` : ""),
  /** The summary prompt and fenced transcript, for the user's own model. */
  prompt: (id: string) => callText(`/api/sessions/${id}/prompt.txt`),
  promptDownloadUrl: (id: string) => `/api/sessions/${id}/prompt.txt?download=true`,
  transcriptUrl: (id: string, version?: number | null) =>
    `/api/sessions/${id}/transcript.txt` + (version ? `?version=${version}` : ""),
  models: () => call<{ current: string; switch: ModelSwitch; models: WhisperModel[] }>("/api/models"),
  switchModel: (name: string) => call<ModelSwitch>("/api/model", json("POST", { name })),
  versions: (id: string) => call<Version[]>(`/api/sessions/${id}/versions`),
  startVersion: (id: string, model: string) => call<Version>(`/api/sessions/${id}/versions`, json("POST", { model })),
  cancelVersion: (id: string, vid: number) =>
    call<Version>(`/api/sessions/${id}/versions/${vid}/cancel`, { method: "POST" }),
  versionSegments: (id: string, vid: number) => call<Segment[]>(`/api/sessions/${id}/versions/${vid}/segments`),
  chunkAudioUrl: (id: string, seq: number) => `/api/sessions/${id}/chunks/${seq}/audio`,
};
