import { describe, expect, it } from "vitest";
import type { ServerStatus } from "./api";
import { assess, worst, type HealthInput } from "./health";

const NOW = 1_000_000;
const status = (over: Partial<ServerStatus> = {}): ServerStatus => ({
  version: "0.1.0",
  model: "small.en",
  model_state: "ready",
  model_error: null,
  worker_alive: true,
  worker_stalled: false,
  last_error: null,
  queued_chunks: 0,
  queued_audio_ms: 0,
  speed: 0.2,
  keep_audio_default: false,
  model_switch: { current: "small.en", target: null, state: null, error: null, progress: null },
  llm: { model: "m", endpoint: "ollama:11434", hosted: false, state: "ready", error: null, pull_progress: null },
  ...over,
});
const base = (over: Partial<HealthInput> = {}): HealthInput => ({
  now: NOW,
  recording: true,
  captureEnded: null,
  lastAudioAt: NOW - 100,
  lastSoundAt: NOW - 100,
  serverStatus: status(),
  lastServerOkAt: NOW - 1000,
  outboxPending: 0,
  outboxPendingMs: 0,
  outboxRejected: 0,
  outboxPersistent: true,
  uploadError: null,
  sessionFailed: 0,
  sessionPendingMs: 0,
  ...over,
});
const codes = (over: Partial<HealthInput>) => assess(base(over)).map((p) => p.code);

describe("assess", () => {
  it("is quiet when everything works", () => {
    expect(assess(base())).toEqual([]);
    expect(worst([])).toBe("ok");
  });

  it("flags capture that ended or stalled", () => {
    expect(codes({ captureEnded: "tab closed", recording: false })).toContain("capture-ended");
    expect(codes({ lastAudioAt: NOW - 6000 })).toContain("capture-stalled");
    expect(worst(assess(base({ lastAudioAt: NOW - 6000 })))).toBe("error");
  });

  it("warns about long silence but not short pauses", () => {
    expect(codes({ lastSoundAt: NOW - 10_000 })).toEqual([]);
    expect(codes({ lastSoundAt: NOW - 50_000 })).toEqual(["silence"]);
    expect(codes({ lastSoundAt: NOW - 50_000, recording: false })).toEqual([]);
  });

  it("flags an unreachable server and says audio is safe while recording", () => {
    const p = assess(base({ lastServerOkAt: NOW - 9000 }));
    expect(p[0].code).toBe("server-down");
    expect(p[0].message).toMatch(/saved in this browser/);
    expect(codes({ lastServerOkAt: null, recording: false })).toEqual(["server-down"]);
  });

  it("reports model and worker trouble", () => {
    expect(codes({ serverStatus: status({ model_state: "loading" }) })).toEqual(["model-loading"]);
    expect(codes({ serverStatus: status({ model_state: "error", model_error: "x" }) })).toEqual(["model-error"]);
    expect(codes({ serverStatus: status({ worker_stalled: true }) })).toEqual(["worker-stopped"]);
  });

  it("measures falling behind from server and browser backlogs", () => {
    expect(codes({ sessionPendingMs: 30_000, outboxPendingMs: 15_000 })).toEqual([]);
    expect(codes({ sessionPendingMs: 50_000, outboxPendingMs: 15_000 })).toEqual(["behind"]);
    const bad = assess(base({ sessionPendingMs: 200_000 }));
    expect(bad[0]).toMatchObject({ code: "behind", level: "error" });
    expect(codes({ serverStatus: status({ speed: 1.3 }) })).toEqual(["slow"]);
  });

  it("reports failed and refused chunks, worst first", () => {
    const p = assess(base({ sessionFailed: 2, outboxRejected: 1 }));
    expect(p.map((x) => x.code)).toEqual(["upload-rejected", "failed-chunks"]);
    expect(codes({ uploadError: "500", outboxPending: 2 })).toEqual(["upload-failing"]);
    expect(codes({ outboxPersistent: false })).toEqual(["no-storage"]);
  });
});
