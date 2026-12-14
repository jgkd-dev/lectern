"""Background worker: takes queued chunks one at a time, oldest first, and
transcribes them. Audio is deleted only after its text is committed, and only
if the session did not ask to keep it. Failed audio is always kept."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from typing import Callable

from .config import Settings
from .db import Database
from .transcriber import Segment, Transcriber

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
        self._next: Transcriber | None = None  # a model switch, taken between chunks
        # Re-transcription: set by the app. `model_ready(name)` starts a
        # background download and returns False until the model is on disk.
        self.make_transcriber: Callable[[str], Transcriber] | None = None
        self.model_ready: Callable[[str], bool] = lambda name: True
        self._alt: Transcriber | None = None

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

    def hand_over(self, transcriber: Transcriber) -> None:
        """Use a new (already loaded) model from the next chunk on."""
        self._next = transcriber
        self._wake.set()

    def _take_new_model(self) -> None:
        if self._next is not None:
            self.transcriber, self._next = self._next, None
            self.model_state, self.model_error = "ready", None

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
            session = self.db.get_session(chunk["session_id"]) or {}
            t0 = time.monotonic()
            segments = self.transcriber.transcribe(path, prompt, session.get("vocabulary") or "")
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            self.db.complete_chunk(chunk["id"], _rows(chunk, segments), elapsed_ms)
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

    def retranscribe_one(self) -> bool:
        """Re-transcribe the next chunk of the oldest queued version. Only called
        when no live audio is waiting, so live transcription always comes first.
        Returns False when there was nothing to do (or the model is still
        downloading)."""
        job = self.db.active_version()
        if not job:
            self._alt = None  # free the memory of a second model
            return False
        chunks = self.db.chunks_with_audio(job["session_id"])
        i = job["chunks_done"]
        if i >= min(len(chunks), job["chunks_total"]):
            self.db.finish_version(job["id"], "done")
            return True
        try:
            model = self._model_for(job["model"])
            if model is None:
                return False  # downloading; live chunks still get processed meanwhile
            chunk = chunks[i]
            session = self.db.get_session(job["session_id"]) or {}
            path = Path(chunk["audio_path"])
            rows = _rows(chunk, model.transcribe(path, "", session.get("vocabulary") or "")) if path.exists() else []
            self.db.save_version_chunk(job["id"], chunk["id"], rows)
        except Exception as exc:
            log.exception("re-transcription %s failed", job["id"])
            self.db.finish_version(job["id"], "failed", f"{type(exc).__name__}: {exc}")
        return True

    def _model_for(self, name: str) -> Transcriber | None:
        if name == getattr(self.transcriber, "name", None):
            return self.transcriber
        if self._alt is not None and self._alt.name == name:
            return self._alt
        if self.make_transcriber is None:
            raise RuntimeError("re-transcription is not available")
        if not self.model_ready(name):
            return None
        self._alt = self.make_transcriber(name)
        self._alt.load()
        return self._alt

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
            self._take_new_model()
            try:
                worked = self.process_one() or self.retranscribe_one()
            except Exception:  # database trouble: never let the thread die
                log.exception("worker loop error")
                worked = False
                self._stop.wait(2)
            if not worked:
                self._wake.wait(1.0)
                self._wake.clear()


def _rows(chunk: dict, segments: list[Segment]) -> list[tuple[int, int, str]]:
    """Segments in session time, clipped to the chunk."""
    base, limit = chunk["start_ms"], chunk["duration_ms"]
    rows = []
    for s in segments:
        start = base + min(int(round(s.start * 1000)), limit)
        end = base + min(max(int(round(s.end * 1000)), int(round(s.start * 1000))), limit)
        rows.append((start, end, s.text))
    return rows
