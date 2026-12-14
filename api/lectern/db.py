"""SQLite storage. Every write is its own committed transaction, so a crash
or restart never loses a transcribed chunk."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    ended_at    TEXT,
    keep_audio  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chunks (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq            INTEGER NOT NULL,
    start_ms       INTEGER NOT NULL,
    duration_ms    INTEGER NOT NULL,
    status         TEXT NOT NULL DEFAULT 'queued',
    error          TEXT,
    attempts       INTEGER NOT NULL DEFAULT 0,
    audio_path     TEXT,
    received_at    TEXT NOT NULL,
    transcribed_at TEXT,
    processing_ms  INTEGER,
    UNIQUE (session_id, seq)
);
CREATE INDEX IF NOT EXISTS chunks_status ON chunks(status, attempts, id);

CREATE TABLE IF NOT EXISTS segments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    chunk_id    INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    start_ms    INTEGER NOT NULL,
    end_ms      INTEGER NOT NULL,
    text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS segments_session ON segments(session_id, id);

CREATE TABLE IF NOT EXISTS summaries (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'queued',  -- queued, running, done, failed, cancelled
    model            TEXT NOT NULL,
    endpoint         TEXT NOT NULL,
    hosted           INTEGER NOT NULL DEFAULT 0,
    upto_segment_id  INTEGER NOT NULL,
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    finished_at      TEXT,
    sections_total   INTEGER,
    sections_done    INTEGER NOT NULL DEFAULT 0,
    phase            TEXT,
    error            TEXT,
    result           TEXT
);
CREATE INDEX IF NOT EXISTS summaries_session ON summaries(session_id, id);

-- Re-transcriptions of kept audio with another model. The original transcript
-- (segments) is never changed; each version has its own segments.
CREATE TABLE IF NOT EXISTS versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    model         TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued',  -- queued, running, done, failed, cancelled
    created_at    TEXT NOT NULL,
    finished_at   TEXT,
    chunks_total  INTEGER NOT NULL DEFAULT 0,
    chunks_done   INTEGER NOT NULL DEFAULT 0,  -- chunks with audio, in seq order
    error         TEXT
);
CREATE INDEX IF NOT EXISTS versions_session ON versions(session_id, id);

CREATE TABLE IF NOT EXISTS version_segments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id  INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
    chunk_id    INTEGER NOT NULL,
    start_ms    INTEGER NOT NULL,
    end_ms      INTEGER NOT NULL,
    text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS version_segments_version ON version_segments(version_id, start_ms);

-- Section results keyed by a hash of prompt version, model and section text,
-- so a retry does not redo finished sections.
CREATE TABLE IF NOT EXISTS summary_cache (
    key         TEXT PRIMARY KEY,
    result      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""

STATUSES = ("queued", "processing", "done", "failed")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Columns added after a release, for databases made by an older version."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "vocabulary" not in cols:
            self._conn.execute("ALTER TABLE sessions ADD COLUMN vocabulary TEXT NOT NULL DEFAULT ''")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, args).fetchone()
            return dict(row) if row else None

    # sessions -----------------------------------------------------------

    def create_session(self, title: str, keep_audio: bool, created_at: str | None = None,
                       vocabulary: str = "") -> dict:
        sid = str(uuid.uuid4())
        with self.tx() as c:
            c.execute(
                "INSERT INTO sessions (id, title, created_at, keep_audio, vocabulary) VALUES (?, ?, ?, ?, ?)",
                (sid, title, created_at or now_iso(), int(keep_audio), vocabulary),
            )
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, sid: str) -> dict | None:
        s = self._one("SELECT * FROM sessions WHERE id = ?", (sid,))
        if s:
            s["keep_audio"] = bool(s["keep_audio"])
        return s

    def list_sessions(self) -> list[dict]:
        rows = self._all(
            """
            SELECT s.*,
              (SELECT COUNT(*) FROM segments g WHERE g.session_id = s.id) AS segment_count,
              (SELECT COALESCE(MAX(start_ms + duration_ms), 0) FROM chunks c
                 WHERE c.session_id = s.id) AS duration_ms,
              (SELECT COUNT(*) FROM chunks c WHERE c.session_id = s.id
                 AND c.status = 'failed') AS failed_chunks
            FROM sessions s ORDER BY s.created_at DESC
            """
        )
        for r in rows:
            r["keep_audio"] = bool(r["keep_audio"])
        return rows

    def update_session(self, sid: str, *, title: str | None = None, keep_audio: bool | None = None,
                       ended: bool | None = None, vocabulary: str | None = None) -> dict | None:
        with self.tx() as c:
            if title is not None:
                c.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, sid))
            if vocabulary is not None:
                c.execute("UPDATE sessions SET vocabulary = ? WHERE id = ?", (vocabulary, sid))
            if keep_audio is not None:
                c.execute("UPDATE sessions SET keep_audio = ? WHERE id = ?", (int(keep_audio), sid))
            if ended is True:
                c.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now_iso(), sid))
            elif ended is False:
                c.execute("UPDATE sessions SET ended_at = NULL WHERE id = ?", (sid,))
        return self.get_session(sid)

    def delete_session(self, sid: str) -> list[str]:
        """Delete a session and return the audio paths it still held."""
        paths = [r["audio_path"] for r in self._all(
            "SELECT audio_path FROM chunks WHERE session_id = ? AND audio_path IS NOT NULL", (sid,))]
        with self.tx() as c:
            c.execute("DELETE FROM sessions WHERE id = ?", (sid,))
        return paths

    # chunks -------------------------------------------------------------

    def get_chunk(self, chunk_id: int) -> dict | None:
        return self._one("SELECT * FROM chunks WHERE id = ?", (chunk_id,))

    def find_chunk(self, sid: str, seq: int) -> dict | None:
        return self._one("SELECT * FROM chunks WHERE session_id = ? AND seq = ?", (sid, seq))

    def add_chunk(self, sid: str, seq: int, start_ms: int, duration_ms: int, audio_path: str) -> dict:
        with self.tx() as c:
            cur = c.execute(
                """INSERT INTO chunks (session_id, seq, start_ms, duration_ms, audio_path, received_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (sid, seq, start_ms, duration_ms, audio_path, now_iso()),
            )
            cid = cur.lastrowid
        return self.get_chunk(cid)  # type: ignore[arg-type,return-value]

    def list_chunks(self, sid: str) -> list[dict]:
        return self._all(
            "SELECT * FROM chunks WHERE session_id = ? ORDER BY seq", (sid,))

    def claim_next_chunk(self, max_attempts: int) -> dict | None:
        """Mark the oldest queued chunk as processing and return it. Chunks that
        failed once go to the back of the queue, so new audio keeps flowing."""
        with self.tx() as c:
            row = c.execute(
                """SELECT * FROM chunks WHERE status = 'queued' AND attempts < ?
                   ORDER BY attempts, id LIMIT 1""",
                (max_attempts,),
            ).fetchone()
            if not row:
                return None
            c.execute(
                "UPDATE chunks SET status = 'processing', attempts = attempts + 1 WHERE id = ?",
                (row["id"],),
            )
        return self.get_chunk(row["id"])

    def complete_chunk(self, chunk_id: int, segments: list[tuple[int, int, str]],
                       processing_ms: int) -> None:
        chunk = self.get_chunk(chunk_id)
        if not chunk:
            return
        with self.tx() as c:
            c.execute("DELETE FROM segments WHERE chunk_id = ?", (chunk_id,))
            c.executemany(
                "INSERT INTO segments (session_id, chunk_id, start_ms, end_ms, text) VALUES (?, ?, ?, ?, ?)",
                [(chunk["session_id"], chunk_id, s, e, t) for s, e, t in segments],
            )
            c.execute(
                """UPDATE chunks SET status = 'done', error = NULL, transcribed_at = ?,
                   processing_ms = ? WHERE id = ?""",
                (now_iso(), processing_ms, chunk_id),
            )

    def fail_chunk(self, chunk_id: int, error: str, max_attempts: int) -> str:
        """Record a failure. Requeue if attempts remain; otherwise mark failed.
        The audio is always kept. Returns the new status."""
        chunk = self.get_chunk(chunk_id)
        if not chunk:
            return "missing"
        status = "queued" if chunk["attempts"] < max_attempts else "failed"
        with self.tx() as c:
            c.execute("UPDATE chunks SET status = ?, error = ? WHERE id = ?",
                      (status, error[:2000], chunk_id))
        return status

    def clear_audio_path(self, chunk_id: int) -> None:
        with self.tx() as c:
            c.execute("UPDATE chunks SET audio_path = NULL WHERE id = ?", (chunk_id,))

    def retry_chunks(self, sid: str, chunk_id: int | None = None) -> int:
        """Put failed chunks (that still have audio) back in the queue."""
        sql = """UPDATE chunks SET status = 'queued', attempts = 0, error = NULL
                 WHERE session_id = ? AND status = 'failed' AND audio_path IS NOT NULL"""
        args: tuple = (sid,)
        if chunk_id is not None:
            sql += " AND id = ?"
            args = (sid, chunk_id)
        with self.tx() as c:
            return c.execute(sql, args).rowcount

    def recover_interrupted(self, max_attempts: int) -> int:
        """After a crash or restart, chunks left 'processing' go back in the
        queue. The attempt still counts, so audio that crashes the process
        ends up 'failed' (audio kept) instead of looping forever."""
        with self.tx() as c:
            return c.execute(
                """UPDATE chunks SET
                     status = CASE WHEN attempts >= ? THEN 'failed' ELSE 'queued' END,
                     error = 'interrupted by a restart'
                   WHERE status = 'processing'""", (max_attempts,)).rowcount

    def done_chunks_with_audio(self) -> list[dict]:
        return self._all(
            """SELECT c.id, c.audio_path FROM chunks c JOIN sessions s ON s.id = c.session_id
               WHERE c.status = 'done' AND c.audio_path IS NOT NULL AND s.keep_audio = 0""")

    def previous_text(self, sid: str, seq: int, max_chars: int = 200) -> str:
        row = self._one(
            """SELECT id FROM chunks WHERE session_id = ? AND seq < ? AND status = 'done'
               ORDER BY seq DESC LIMIT 1""", (sid, seq))
        if not row:
            return ""
        texts = [r["text"] for r in self._all(
            "SELECT text FROM segments WHERE chunk_id = ? ORDER BY start_ms", (row["id"],))]
        return " ".join(texts)[-max_chars:].strip()

    def queue_depth(self) -> dict[str, int]:
        rows = self._all("SELECT status, COUNT(*) AS n, COALESCE(SUM(duration_ms), 0) AS ms "
                         "FROM chunks WHERE status IN ('queued', 'processing') GROUP BY status")
        out = {"queued": 0, "processing": 0, "queued_ms": 0}
        for r in rows:
            out[r["status"]] = r["n"]
            out["queued_ms"] += r["ms"]
        return out

    def recent_speed(self, limit: int = 5) -> float | None:
        """Real-time factor of the last few chunks: processing time / audio time."""
        rows = self._all(
            """SELECT processing_ms, duration_ms FROM chunks
               WHERE status = 'done' AND processing_ms IS NOT NULL AND duration_ms > 0
               ORDER BY transcribed_at DESC LIMIT ?""", (limit,))
        audio = sum(r["duration_ms"] for r in rows)
        if not audio:
            return None
        return sum(r["processing_ms"] for r in rows) / audio

    # summaries ----------------------------------------------------------

    SUMMARY_FIELDS = {"status", "phase", "sections_total", "sections_done", "error"}

    def create_summary(self, sid: str, model: str, endpoint: str, hosted: bool, upto_segment_id: int) -> dict:
        with self.tx() as c:
            cur = c.execute(
                """INSERT INTO summaries (session_id, model, endpoint, hosted, upto_segment_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (sid, model, endpoint, int(hosted), upto_segment_id, now_iso()))
            jid = cur.lastrowid
        return self.get_summary(jid)  # type: ignore[arg-type,return-value]

    def get_summary(self, jid: int) -> dict | None:
        return self._one("SELECT * FROM summaries WHERE id = ?", (jid,))

    def latest_summary(self, sid: str, status: str | None = None) -> dict | None:
        if status:
            return self._one("SELECT * FROM summaries WHERE session_id = ? AND status = ? ORDER BY id DESC LIMIT 1",
                             (sid, status))
        return self._one("SELECT * FROM summaries WHERE session_id = ? ORDER BY id DESC LIMIT 1", (sid,))

    def active_summary(self, sid: str) -> dict | None:
        return self._one("""SELECT * FROM summaries WHERE session_id = ? AND status IN ('queued', 'running')
                            ORDER BY id DESC LIMIT 1""", (sid,))

    def claim_next_summary(self) -> dict | None:
        with self.tx() as c:
            row = c.execute("SELECT id FROM summaries WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            c.execute("UPDATE summaries SET status = 'running', started_at = ?, error = NULL WHERE id = ?",
                      (now_iso(), row["id"]))
        return self.get_summary(row["id"])

    def update_summary(self, jid: int, finished: bool = False, **fields) -> None:
        sets = {k: v for k, v in fields.items() if k in self.SUMMARY_FIELDS}
        if finished:
            sets["finished_at"] = now_iso()
        if not sets:
            return
        cols = ", ".join(f"{k} = ?" for k in sets)
        with self.tx() as c:
            c.execute(f"UPDATE summaries SET {cols} WHERE id = ?", (*sets.values(), jid))

    def finish_summary(self, jid: int, result_json: str) -> None:
        with self.tx() as c:
            c.execute("""UPDATE summaries SET status = 'done', result = ?, phase = NULL, error = NULL,
                         finished_at = ? WHERE id = ?""", (result_json, now_iso(), jid))

    def fail_summary(self, jid: int, error: str) -> None:
        with self.tx() as c:
            c.execute("""UPDATE summaries SET status = 'failed', error = ?, phase = NULL, finished_at = ?
                         WHERE id = ?""", (error[:2000], now_iso(), jid))

    def recover_summaries(self) -> int:
        """Jobs left running by a restart start again (finished sections are cached)."""
        with self.tx() as c:
            return c.execute("UPDATE summaries SET status = 'queued', phase = NULL WHERE status = 'running'").rowcount

    def cache_get(self, key: str) -> str | None:
        row = self._one("SELECT result FROM summary_cache WHERE key = ?", (key,))
        return row["result"] if row else None

    def cache_put(self, key: str, result: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO summary_cache (key, result, created_at) VALUES (?, ?, ?)",
                      (key, result, now_iso()))

    # segments -----------------------------------------------------------

    def max_segment_id(self, sid: str) -> int:
        row = self._one("SELECT COALESCE(MAX(id), 0) AS m FROM segments WHERE session_id = ?", (sid,))
        return int(row["m"]) if row else 0

    def segments_upto(self, sid: str, upto_id: int) -> list[dict]:
        return self._all("""SELECT id, start_ms, end_ms, text FROM segments
                            WHERE session_id = ? AND id <= ? ORDER BY start_ms, id""", (sid, upto_id))

    def segments(self, sid: str, after_id: int = 0) -> list[dict]:
        return self._all(
            """SELECT id, chunk_id, start_ms, end_ms, text FROM segments
               WHERE session_id = ? AND id > ? ORDER BY start_ms, id""",
            (sid, after_id))

    # versions (re-transcriptions) ----------------------------------------

    def chunks_with_audio(self, sid: str) -> list[dict]:
        return self._all("""SELECT * FROM chunks WHERE session_id = ? AND audio_path IS NOT NULL
                            ORDER BY seq""", (sid,))

    def create_version(self, sid: str, model: str, chunks_total: int) -> dict:
        with self.tx() as c:
            cur = c.execute("""INSERT INTO versions (session_id, model, created_at, chunks_total)
                               VALUES (?, ?, ?, ?)""", (sid, model, now_iso(), chunks_total))
            vid = cur.lastrowid
        return self.get_version(vid)  # type: ignore[arg-type,return-value]

    def get_version(self, vid: int) -> dict | None:
        return self._one("SELECT * FROM versions WHERE id = ?", (vid,))

    def list_versions(self, sid: str) -> list[dict]:
        return self._all("SELECT * FROM versions WHERE session_id = ? ORDER BY id", (sid,))

    def active_version(self, sid: str | None = None) -> dict | None:
        """The oldest queued or running version (of one session, or of any)."""
        sql = "SELECT * FROM versions WHERE status IN ('queued', 'running')"
        args: tuple = ()
        if sid is not None:
            sql += " AND session_id = ?"
            args = (sid,)
        return self._one(sql + " ORDER BY id LIMIT 1", args)

    def save_version_chunk(self, vid: int, chunk_id: int, segments: list[tuple[int, int, str]]) -> None:
        """Store one chunk's text and count it done, in one transaction."""
        with self.tx() as c:
            c.execute("DELETE FROM version_segments WHERE version_id = ? AND chunk_id = ?", (vid, chunk_id))
            c.executemany("""INSERT INTO version_segments (version_id, chunk_id, start_ms, end_ms, text)
                             VALUES (?, ?, ?, ?, ?)""", [(vid, chunk_id, a, b, t) for a, b, t in segments])
            c.execute("UPDATE versions SET chunks_done = chunks_done + 1, status = 'running' WHERE id = ?",
                      (vid,))

    def finish_version(self, vid: int, status: str, error: str | None = None) -> None:
        with self.tx() as c:
            c.execute("UPDATE versions SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                      (status, error[:2000] if error else None, now_iso(), vid))

    def version_segments(self, vid: int) -> list[dict]:
        return self._all("""SELECT id, chunk_id, start_ms, end_ms, text FROM version_segments
                            WHERE version_id = ? ORDER BY start_ms, id""", (vid,))
