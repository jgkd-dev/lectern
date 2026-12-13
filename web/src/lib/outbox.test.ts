import "fake-indexeddb/auto";
import { afterEach, describe, expect, it } from "vitest";
import { HttpError } from "./api";
import { Outbox, type OutboxItem } from "./outbox";

let n = 0;
const dbName = () => `test-${n++}`;
const wav = (b: number) => new Uint8Array([b, b, b]).buffer;
const item = (seq: number, sessionId = "s1") => ({ sessionId, seq, startMs: seq * 15000, durationMs: 15000, wav: wav(seq) });
const until = async (cond: () => boolean, ms = 3000) => {
  const end = Date.now() + ms;
  while (!cond()) {
    if (Date.now() > end) throw new Error("timed out");
    await new Promise((r) => setTimeout(r, 5));
  }
};

const open: Outbox[] = [];
afterEach(() => open.splice(0).forEach((o) => o.close()));
async function make(name: string) {
  const o = await Outbox.open(name);
  open.push(o);
  return o;
}

describe("Outbox", () => {
  it("uploads in order and forgets a chunk only after the server accepts it", async () => {
    const o = await make(dbName());
    const sent: number[] = [];
    await o.add(item(0));
    await o.add(item(1));
    expect(o.stats().pending).toBe(2);
    o.start(async (i) => {
      sent.push(i.seq);
    });
    await until(() => o.stats().pending === 0);
    expect(sent).toEqual([0, 1]);
  });

  it("keeps chunks across a reload when the server is down", async () => {
    const name = dbName();
    const a = await make(name);
    a.start(async () => {
      throw new TypeError("Failed to fetch");
    });
    await a.add(item(0));
    await a.add(item(1));
    await until(() => a.stats().lastError !== null);
    a.close();

    const b = await make(name); // the page was reloaded
    expect(b.stats().pending).toBe(2);
    expect(b.stats().bySession.s1).toMatchObject({ maxSeq: 1, endMs: 30000 });
    const got: OutboxItem[] = [];
    b.start(async (i) => {
      got.push(i);
    });
    await until(() => b.stats().pending === 0);
    expect(got.map((i) => [i.seq, new Uint8Array(i.wav)[0]])).toEqual([
      [0, 0],
      [1, 1],
    ]);
    const c = await make(name);
    expect(c.stats().pending).toBe(0);
  });

  it("retries transient failures", async () => {
    const o = await make(dbName());
    let calls = 0;
    o.start(async () => {
      if (++calls === 1) throw new HttpError(503, "503 busy");
    });
    await o.add(item(0));
    await until(() => o.stats().lastError !== null);
    o.retryNow(); // skip the backoff
    await until(() => o.stats().pending === 0);
    expect(calls).toBe(2);
    expect(o.stats().lastError).toBeNull();
  });

  it("sets aside a chunk the server keeps refusing, without blocking the rest", async () => {
    const o = await make(dbName());
    const ok: number[] = [];
    o.start(async (i) => {
      if (i.seq === 0) throw new HttpError(422, "422 empty chunk");
      ok.push(i.seq);
    });
    await o.add(item(0));
    await o.add(item(1));
    for (let k = 0; k < 4 && o.stats().rejected === 0; k++) {
      o.retryNow();
      await new Promise((r) => setTimeout(r, 20));
    }
    await until(() => o.stats().rejected === 1 && ok.length === 1);
    expect(ok).toEqual([1]);
    expect(o.stats().pending).toBe(0);
  });
});

describe("Outbox partial checkpoints", () => {
  it("turns the checkpoint of a page that died into a chunk", async () => {
    const name = dbName();
    const a = await make(name);
    await a.add(item(0));
    await a.savePartial({ ...item(1), durationMs: 4000 });
    await a.savePartial({ ...item(1), durationMs: 6000 }); // replaces the first
    a.close(); // the page dies before chunk 1 is cut

    const b = await make(name);
    expect(b.list().map((i) => [i.seq, i.durationMs])).toEqual([
      [0, 15000],
      [1, 6000],
    ]);
    const c = await make(name); // promoted only once
    expect(c.stats().pending).toBe(2);
  });

  it("drops the checkpoint once the real chunk is saved", async () => {
    const name = dbName();
    const a = await make(name);
    await a.savePartial({ ...item(0), durationMs: 4000 });
    await a.add(item(0));
    a.close();
    const b = await make(name);
    expect(b.list().map((i) => [i.seq, i.durationMs])).toEqual([[0, 15000]]);
  });

  it("ignores a late checkpoint for a chunk that already exists", async () => {
    const name = dbName();
    const a = await make(name);
    await a.add(item(0));
    await a.savePartial({ ...item(0), durationMs: 4000 });
    a.close();
    const b = await make(name);
    expect(b.list().map((i) => i.durationMs)).toEqual([15000]);
  });
});
