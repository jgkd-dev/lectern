/**
 * Durable upload queue. Each chunk is written to IndexedDB before upload and
 * removed only after the server confirms it has stored it. A page reload,
 * browser crash or server outage therefore loses no finished chunk: whatever
 * is still here is uploaded the next time the page is open.
 *
 * The chunk still being recorded is checkpointed every ~2 s as a "partial".
 * If the page dies, the next load turns that partial into a normal chunk, so
 * a crash loses at most the last ~2 s of audio.
 */
import { HttpError } from "./api";

export interface OutboxItem {
  sessionId: string;
  seq: number;
  startMs: number;
  durationMs: number;
  wav: ArrayBuffer;
  createdAt: number;
  attempts: number;
  lastError?: string;
  rejected?: boolean;
}

export type Uploader = (item: OutboxItem) => Promise<void>;

export interface OutboxStats {
  pending: number;
  pendingMs: number;
  rejected: number;
  lastError: string | null;
  lastSuccessAt: number | null;
  persistent: boolean;
  bySession: Record<string, { pending: number; maxSeq: number; endMs: number }>;
}

const STORE = "chunks";
const PARTIALS = "partials"; // one per session: the chunk in progress
const MAX_BACKOFF_MS = 15000;
const REJECT_AFTER = 3; // attempts on a permanent (4xx) error before setting a chunk aside

function req<T>(r: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

function done(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error ?? new Error("transaction aborted"));
  });
}

const keyOf = (i: { sessionId: string; seq: number }) => `${i.sessionId}/${i.seq}`;

function isPermanent(err: unknown): boolean {
  return err instanceof HttpError && err.status >= 400 && err.status < 500 && err.status !== 408 && err.status !== 429;
}

export class Outbox {
  private items = new Map<string, OutboxItem>();
  private listeners = new Set<(s: OutboxStats) => void>();
  private running = false;
  private uploader: Uploader | null = null;
  private wake: (() => void) | null = null;
  private retryRequested = false; // a retry asked for while no backoff was running
  private lastError: string | null = null;
  private lastSuccessAt: number | null = null;
  private writes: Promise<unknown> = Promise.resolve(); // keeps IndexedDB writes in order

  private constructor(private db: IDBDatabase | null) {}

  static async open(name = "lectern"): Promise<Outbox> {
    let db: IDBDatabase | null = null;
    try {
      const open = indexedDB.open(name, 2);
      open.onupgradeneeded = () => {
        const d = open.result;
        if (!d.objectStoreNames.contains(STORE)) d.createObjectStore(STORE, { keyPath: ["sessionId", "seq"] });
        if (!d.objectStoreNames.contains(PARTIALS)) d.createObjectStore(PARTIALS, { keyPath: "sessionId" });
      };
      db = await req(open);
    } catch (e) {
      console.error("IndexedDB unavailable; chunks will only be kept in memory", e);
    }
    const box = new Outbox(db);
    if (db) {
      const all = await req(db.transaction(STORE).objectStore(STORE).getAll() as IDBRequest<OutboxItem[]>);
      for (const item of all) box.items.set(keyOf(item), item);
      await box.promotePartials();
    }
    return box;
  }

  /** A page that died mid-chunk left a partial behind: queue it as a real chunk. */
  private async promotePartials(): Promise<void> {
    const db = this.db!;
    const partials = await req(db.transaction(PARTIALS).objectStore(PARTIALS).getAll() as IDBRequest<OutboxItem[]>);
    for (const p of partials) {
      const tx = db.transaction([STORE, PARTIALS], "readwrite");
      const known = this.items.has(keyOf(p));
      if (!known && p.durationMs > 0) {
        const item: OutboxItem = { ...p, attempts: 0, createdAt: p.createdAt ?? Date.now() };
        tx.objectStore(STORE).put(item);
        this.items.set(keyOf(item), item);
      }
      tx.objectStore(PARTIALS).delete(p.sessionId);
      await done(tx);
    }
  }

  /** Checkpoint the chunk still being recorded (replaces the previous checkpoint). */
  savePartial(item: Omit<OutboxItem, "attempts" | "createdAt">): Promise<void> {
    const db = this.db;
    if (!db) return Promise.resolve();
    return this.queueWrite(async () => {
      if (this.items.has(keyOf(item))) return; // the real chunk already landed
      const tx = db.transaction(PARTIALS, "readwrite");
      tx.objectStore(PARTIALS).put({ ...item, attempts: 0, createdAt: Date.now() });
      await done(tx);
    });
  }

  private queueWrite<T>(fn: () => Promise<T>): Promise<T> {
    const p = this.writes.then(fn, fn);
    this.writes = p.catch(() => undefined);
    return p;
  }

  close(): void {
    this.uploader = null;
    this.wake?.();
    this.db?.close();
  }

  subscribe(fn: (s: OutboxStats) => void): () => void {
    this.listeners.add(fn);
    fn(this.stats());
    return () => this.listeners.delete(fn);
  }

  stats(): OutboxStats {
    const s: OutboxStats = {
      pending: 0,
      pendingMs: 0,
      rejected: 0,
      lastError: this.lastError,
      lastSuccessAt: this.lastSuccessAt,
      persistent: this.db !== null,
      bySession: {},
    };
    for (const i of this.items.values()) {
      const b = (s.bySession[i.sessionId] ??= { pending: 0, maxSeq: -1, endMs: 0 });
      b.maxSeq = Math.max(b.maxSeq, i.seq);
      b.endMs = Math.max(b.endMs, i.startMs + i.durationMs);
      if (i.rejected) {
        s.rejected++;
        continue;
      }
      s.pending++;
      s.pendingMs += i.durationMs;
      b.pending++;
    }
    return s;
  }

  list(): OutboxItem[] {
    return [...this.items.values()].sort((a, b) => a.createdAt - b.createdAt || a.seq - b.seq);
  }

  /** Save a chunk. Resolves once it is on disk (or in memory if IndexedDB failed). */
  async add(item: Omit<OutboxItem, "attempts" | "createdAt"> & { createdAt?: number }): Promise<void> {
    const full: OutboxItem = { createdAt: Date.now(), ...item, attempts: 0 };
    this.items.set(keyOf(full), full);
    try {
      await this.queueWrite(async () => {
        if (!this.db) return;
        // Store the chunk and drop its checkpoint in one transaction.
        const tx = this.db.transaction([STORE, PARTIALS], "readwrite");
        tx.objectStore(STORE).put(full);
        const partials = tx.objectStore(PARTIALS);
        const get = partials.get(full.sessionId);
        get.onsuccess = () => {
          const p = get.result as OutboxItem | undefined;
          if (p && p.seq <= full.seq) partials.delete(full.sessionId);
        };
        await done(tx);
      });
    } catch (e) {
      this.lastError = `could not save audio in the browser: ${String(e)}`;
    }
    this.emit();
    this.kick();
  }

  start(uploader: Uploader): void {
    this.uploader = uploader;
    this.kick();
  }

  /** Retry now instead of waiting out the backoff, and give set-aside chunks another go. */
  retryNow(includeRejected = false): void {
    if (includeRejected) {
      for (const i of this.items.values()) if (i.rejected) {
        i.rejected = false;
        i.attempts = 0;
      }
      this.emit();
    }
    this.retryRequested = true;
    this.wake?.();
    this.kick();
  }

  private kick(): void {
    if (this.running || !this.uploader) return;
    this.running = true;
    void this.loop().finally(() => {
      this.running = false;
    });
  }

  private async loop(): Promise<void> {
    while (this.uploader) {
      const next = this.list().find((i) => !i.rejected);
      if (!next) return;
      try {
        await this.uploader(next);
        this.items.delete(keyOf(next));
        this.lastError = null;
        this.lastSuccessAt = Date.now();
        this.emit();
        await this.remove(next).catch(() => undefined);
      } catch (err) {
        next.attempts++;
        next.lastError = err instanceof Error ? err.message : String(err);
        this.lastError = next.lastError;
        if (isPermanent(err) && next.attempts >= REJECT_AFTER) next.rejected = true;
        await this.persist(next).catch(() => undefined);
        this.emit();
        if (!next.rejected) await this.sleep(Math.min(MAX_BACKOFF_MS, 1000 * 2 ** (next.attempts - 1)));
      }
    }
  }

  private sleep(ms: number): Promise<void> {
    if (this.retryRequested) {
      this.retryRequested = false;
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      const finish = () => {
        clearTimeout(t);
        this.wake = null;
        this.retryRequested = false;
        resolve();
      };
      const t = setTimeout(finish, ms);
      this.wake = finish;
    });
  }

  private persist(item: OutboxItem): Promise<void> {
    const db = this.db;
    if (!db) return Promise.resolve();
    return this.queueWrite(async () => {
      if (!this.items.has(keyOf(item))) return; // uploaded meanwhile
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put(item);
      await done(tx);
    });
  }

  private remove(item: OutboxItem): Promise<void> {
    const db = this.db;
    if (!db) return Promise.resolve();
    return this.queueWrite(async () => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete([item.sessionId, item.seq]);
      await done(tx);
    });
  }

  private emit(): void {
    const s = this.stats();
    for (const fn of this.listeners) fn(s);
  }
}
