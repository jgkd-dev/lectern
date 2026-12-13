export interface Session {
  id: string;
  title: string;
  created_at: string;
  ended_at: string | null;
  keep_audio: boolean;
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

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  status: () => call<ServerStatus>("/api/status", undefined, 5000),
  sessions: () => call<Session[]>("/api/sessions"),
  createSession: (title: string, keepAudio: boolean) =>
    call<Session>("/api/sessions", json("POST", { title, keep_audio: keepAudio })),
  session: (id: string) => call<SessionDetail>(`/api/sessions/${id}`),
  patchSession: (id: string, patch: { title?: string; keep_audio?: boolean; ended?: boolean }) =>
    call<Session>(`/api/sessions/${id}`, json("PATCH", patch)),
  segments: (id: string, afterId: number) => call<Segment[]>(`/api/sessions/${id}/segments?after_id=${afterId}`),
  retry: (id: string) => call<{ requeued: number }>(`/api/sessions/${id}/retry`, { method: "POST" }),
  putChunk: (id: string, seq: number, startMs: number, durationMs: number, wav: Blob) =>
    call<{ id: number; status: string }>(
      `/api/sessions/${id}/chunks/${seq}?start_ms=${Math.round(startMs)}&duration_ms=${Math.round(durationMs)}`,
      { method: "PUT", headers: { "Content-Type": "audio/wav" }, body: wav },
      30000,
    ),
  transcriptUrl: (id: string) => `/api/sessions/${id}/transcript.txt`,
  chunkAudioUrl: (id: string, seq: number) => `/api/sessions/${id}/chunks/${seq}/audio`,
};
