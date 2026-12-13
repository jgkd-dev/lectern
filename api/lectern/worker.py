"""Background worker: takes queued chunks one at a time, oldest first, and
transcribes them. Audio is deleted only after its text is committed, and only
if the session did not ask to keep it. Failed audio is always kept."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from .config import Settings
from .db import Database
from .transcriber import Transcriber

log = logging.getLogger("lectern.worker")

MODEL_RETRY_SECONDS = 30


class Worker:
    def __init__(self, db: Database, transcriber: Transcriber, settings: Settings):
        self.db = db
        self.transcriber = transcriber
        self.settings = settings
        self.model_state = "loading"  # loading | ready | error
        self.model_error: str | None = None
        self.current_chunk: int | None = None
        self.last_error: str | None = None
        self.heartbeat = time.time()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # lifecycle ----------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="lectern-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def notify(self) -> None:
        self._wake.set()

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # work ---------------------------------------------------------------

    def load_model(self) -> bool:
        try:
            self.transcriber.load()
        except Exception as exc:  # network down, bad model name, out of memory
            self.model_state = "error"
            self.model_error = f"{type(exc).__name__}: {exc}"
            log.exception("could not load the model")
            return False
        self.model_state = "ready"
        self.model_error = None
        return True

    def process_one(self) -> bool:
        """Transcribe the next queued chunk. Returns False if the queue was empty."""
        chunk = self.db.claim_next_chunk(self.settings.max_attempts)
        if not chunk:
            return False
        self.current_chunk = chunk["id"]
        try:
            path = Path(chunk["audio_path"]) if chunk["audio_path"] else None
            if path is None or not path.exists():
                raise FileNotFoundError(f"audio for chunk {chunk['seq']} is missing")
            prompt = ""
            if self.settings.whisper_prompt_context:
                prompt = self.db.previous_text(chunk["session_id"], chunk["seq"])
            t0 = time.monotonic()
            segments = self.transcriber.transcribe(path, prompt)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            base = chunk["start_ms"]
            limit = chunk["duration_ms"]
            rows = []
            for s in segments:
                start = base + min(int(round(s.start * 1000)), limit)
                end = base + min(max(int(round(s.end * 1000)), int(round(s.start * 1000))), limit)
                rows.append((start, end, s.text))
            self.db.complete_chunk(chunk["id"], rows, elapsed_ms)
            self.last_error = None
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            status = self.db.fail_chunk(chunk["id"], msg, self.settings.max_attempts)
            self.last_error = msg
            log.warning("chunk %s (seq %s) failed, now %s: %s", chunk["id"], chunk["seq"], status, msg)
            return True
        finally:
            self.current_chunk = None
        self._discard_audio(chunk["id"], chunk["session_id"], chunk["audio_path"])
        return True

    def _discard_audio(self, chunk_id: int, session_id: str, audio_path: str | None) -> None:
        session = self.db.get_session(session_id)
        if not audio_path or not session or session["keep_audio"]:
            return
        try:
            Path(audio_path).unlink(missing_ok=True)
        except OSError:
            log.warning("could not delete %s", audio_path)
            return
        self.db.clear_audio_path(chunk_id)

    def cleanup_done_audio(self) -> None:
        """Delete audio left behind by a crash between saving text and deleting audio."""
        for row in self.db.done_chunks_with_audio():
            Path(row["audio_path"]).unlink(missing_ok=True)
            self.db.clear_audio_path(row["id"])

    def _run(self) -> None:
        self.db.recover_interrupted(self.settings.max_attempts)
        self.cleanup_done_audio()
        while not self._stop.is_set():
            self.heartbeat = time.time()
            if self.model_state != "ready":
                self.model_state = "loading"
                if not self.load_model():
                    # Keep the audio queued and try again shortly.
                    self._stop.wait(MODEL_RETRY_SECONDS)
                    continue
            try:
                worked = self.process_one()
            except Exception:  # database trouble: never let the thread die
                log.exception("worker loop error")
                worked = False
                self._stop.wait(2)
            if not worked:
                self._wake.wait(1.0)
                self._wake.clear()
