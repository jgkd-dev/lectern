"""lectern API: receives audio chunks, queues them for transcription and serves
the transcript. No auth before 0.3: bind it to 127.0.0.1 only."""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import __version__
from .config import Settings
from .db import Database
from .export import to_markdown
from .handoff import build_prompt
from .llm import LLMClient
from .models import NAMES as MODEL_NAMES
from .models import ModelManager, saved_choice
from .security import DEFAULT_HOSTS, GuardMiddleware
from .summarise import Summariser
from .transcriber import Transcriber, WhisperTranscriber, vocabulary_terms
from .worker import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("lectern")

# A worker that has not looped for this long is reported as stalled. One
# chunk normally takes a few seconds; allow for a slow first model load.
STALL_SECONDS = 120

MAX_SEQ = 1_000_000  # 15 s chunks: about 170 days of audio
MAX_START_MS = 31 * 24 * 3600 * 1000


class SessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    keep_audio: bool | None = None
    # Module terms, comma- or line-separated: a hint to Whisper.
    vocabulary: str | None = Field(default=None, max_length=2000)


class ModelIn(BaseModel):
    name: str = Field(max_length=100)


class VersionIn(BaseModel):
    model: str = Field(max_length=100)


def clean_vocabulary(text: str | None) -> str | None:
    """'a, b\nc' -> 'a, b, c': at most 100 terms of at most 60 characters."""
    if text is None:
        return None
    terms = ["".join(ch for ch in t if ch.isprintable())[:60].strip() for t in vocabulary_terms(text)]
    return ", ".join(t for t in terms if t)


class SummaryIn(BaseModel):
    # Must be true when the model is hosted elsewhere: the transcript leaves this machine.
    confirm_hosted: bool = False


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    keep_audio: bool | None = None
    ended: bool | None = None
    vocabulary: str | None = Field(default=None, max_length=2000)


def fmt_ts(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def create_app(settings: Settings | None = None, transcriber: Transcriber | None = None,
               llm: LLMClient | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.db_path)
    model_name = saved_choice(settings.data_dir, settings.whisper_model)
    worker = Worker(db, transcriber or WhisperTranscriber(settings, model_name), settings)
    client = llm or LLMClient(settings)
    # Switching models: download fully, load, then hand over between chunks.
    models = ModelManager(settings.data_dir, getattr(worker.transcriber, "name", model_name),
                          hand_over=worker.hand_over, make=lambda name: WhisperTranscriber(settings, name))
    worker.make_transcriber = lambda name: WhisperTranscriber(settings, name)
    worker.model_ready = lambda name: models.ready(name)

    def transcription_busy() -> bool:
        q = db.queue_depth()
        return q["queued"] + q["processing"] > 0

    summariser = Summariser(db, client, settings, transcription_busy)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.start_worker:
            worker.start()
        if settings.start_summariser:
            summariser.start()
        yield
        summariser.stop()
        worker.stop()
        db.close()

    app = FastAPI(title="lectern", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GuardMiddleware, allowed_hosts=DEFAULT_HOSTS | set(settings.extra_hosts))
    app.state.db = db
    app.state.worker = worker
    app.state.summariser = summariser
    app.state.models = models
    app.state.settings = settings

    def session_or_404(sid: str) -> dict:
        s = db.get_session(sid)
        if not s:
            raise HTTPException(404, "session not found")
        return s

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.get("/api/status")
    def status() -> dict:
        q = db.queue_depth()
        stalled = settings.start_worker and (
            not worker.alive or time.time() - worker.heartbeat > STALL_SECONDS)
        return {
            "version": __version__,
            "model": worker.transcriber.name,
            "model_switch": models.status(),
            "model_state": worker.model_state,
            "model_error": worker.model_error,
            "worker_alive": worker.alive,
            "worker_stalled": stalled,
            "current_chunk": worker.current_chunk,
            "last_error": worker.last_error,
            "queued_chunks": q["queued"] + q["processing"],
            "queued_audio_ms": q["queued_ms"],
            "speed": db.recent_speed(),  # processing time / audio time; < 1 keeps up
            "keep_audio_default": settings.keep_audio_default,
            "llm": {
                "model": client.model,
                "endpoint": client.host,
                "hosted": client.hosted,
                "state": summariser.llm_state,
                "error": summariser.llm_error,
                "pull_progress": summariser.pull_progress,
            },
        }

    @app.get("/api/sessions")
    def list_sessions() -> list[dict]:
        return db.list_sessions()

    @app.post("/api/sessions", status_code=201)
    def create_session(body: SessionIn) -> dict:
        title = (body.title or "").strip() or "Lecture " + datetime.now().strftime("%d %b %Y %H:%M")
        keep = settings.keep_audio_default if body.keep_audio is None else body.keep_audio
        return db.create_session(title, keep, vocabulary=clean_vocabulary(body.vocabulary) or "")

    @app.get("/api/sessions/{sid}")
    def get_session(sid: str) -> dict:
        s = session_or_404(sid)
        chunks = db.list_chunks(sid)
        counts = {k: 0 for k in ("queued", "processing", "done", "failed")}
        for c in chunks:
            counts[c["status"]] = counts.get(c["status"], 0) + 1
        received = max((c["start_ms"] + c["duration_ms"] for c in chunks), default=0)
        transcribed = max((c["start_ms"] + c["duration_ms"] for c in chunks if c["status"] == "done"),
                          default=0)
        pending_ms = sum(c["duration_ms"] for c in chunks if c["status"] in ("queued", "processing"))
        s.update(
            chunk_counts=counts,
            received_until_ms=received,
            transcribed_until_ms=transcribed,
            pending_audio_ms=pending_ms,
            next_seq=max((c["seq"] for c in chunks), default=-1) + 1,
            failed=[{"id": c["id"], "seq": c["seq"], "start_ms": c["start_ms"],
                     "duration_ms": c["duration_ms"], "error": c["error"],
                     "has_audio": c["audio_path"] is not None}
                    for c in chunks if c["status"] == "failed"],
            gaps=_gaps(chunks),
            audio_kept_chunks=sum(1 for c in chunks if c["audio_path"]),
        )
        return s

    @app.patch("/api/sessions/{sid}")
    def patch_session(sid: str, body: SessionPatch) -> dict:
        session_or_404(sid)
        title = body.title.strip() if body.title is not None else None
        return db.update_session(sid, title=title or None, keep_audio=body.keep_audio, ended=body.ended,
                                 vocabulary=clean_vocabulary(body.vocabulary))  # type: ignore[return-value]

    @app.delete("/api/sessions/{sid}", status_code=204)
    def delete_session(sid: str) -> Response:
        session_or_404(sid)
        for p in db.delete_session(sid):
            Path(p).unlink(missing_ok=True)
        d = settings.audio_dir / sid
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
        return Response(status_code=204)

    @app.put("/api/sessions/{sid}/chunks/{seq}")
    async def put_chunk(sid: str, request: Request, response: Response,
                        seq: int = PathParam(ge=0, le=MAX_SEQ),
                        start_ms: int = Query(ge=0, le=MAX_START_MS),
                        duration_ms: int = Query(gt=0, le=600_000)) -> dict:
        """Store one chunk of audio. Idempotent: the browser retries until it gets
        a 2xx, and a chunk it already sent is acknowledged, not stored twice."""
        session_or_404(sid)
        existing = db.find_chunk(sid, seq)
        if existing:
            response.status_code = 200
            return _chunk_out(existing)

        folder = settings.audio_dir / sid
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / f"{seq:06d}.wav"
        tmp = folder / f".{seq:06d}.{uuid.uuid4().hex}.part"
        size = 0
        head = b""
        try:
            with open(tmp, "wb") as f:
                async for part in request.stream():
                    size += len(part)
                    if size > settings.max_chunk_bytes:
                        raise HTTPException(413, "chunk too large")
                    if len(head) < 12:
                        head += part[:12 - len(head)]
                        # Only WAV is accepted, so other formats never reach the decoder.
                        if len(head) == 12 and not (head[:4] == b"RIFF" and head[8:12] == b"WAVE"):
                            raise HTTPException(415, "chunks must be WAV audio")
                    f.write(part)
                f.flush()
                os.fsync(f.fileno())
            if size == 0:
                raise HTTPException(422, "empty chunk")
            if len(head) < 12:
                raise HTTPException(415, "chunks must be WAV audio")
            os.replace(tmp, final)
        finally:
            tmp.unlink(missing_ok=True)

        existing = db.find_chunk(sid, seq)  # a concurrent retry may have won
        if existing:
            response.status_code = 200
            return _chunk_out(existing)
        chunk = db.add_chunk(sid, seq, start_ms, duration_ms, str(final))
        worker.notify()
        response.status_code = 201
        return _chunk_out(chunk)

    @app.get("/api/sessions/{sid}/chunks/{seq}/audio")
    def chunk_audio(sid: str, seq: int = PathParam(ge=0, le=MAX_SEQ)) -> FileResponse:
        session_or_404(sid)
        c = db.find_chunk(sid, seq)
        if not c or not c["audio_path"] or not Path(c["audio_path"]).exists():
            raise HTTPException(404, "no audio kept for this chunk")
        return FileResponse(c["audio_path"], media_type="audio/wav",
                            filename=f"lectern-{sid[:8]}-{seq:06d}.wav")

    @app.post("/api/sessions/{sid}/retry")
    def retry_failed(sid: str, chunk_id: int | None = None) -> dict:
        session_or_404(sid)
        n = db.retry_chunks(sid, chunk_id)
        worker.notify()
        return {"requeued": n}

    @app.get("/api/sessions/{sid}/segments")
    def segments(sid: str, after_id: int = 0) -> list[dict]:
        session_or_404(sid)
        return db.segments(sid, after_id)

    def pick_segments(sid: str, version: int | None) -> list[dict]:
        """The original transcript, or a re-transcribed version of it."""
        if version is None:
            return db.segments(sid)
        v = db.get_version(version)
        if not v or v["session_id"] != sid:
            raise HTTPException(404, "version not found")
        return db.version_segments(version)

    @app.get("/api/sessions/{sid}/transcript.txt", response_class=PlainTextResponse)
    def transcript_txt(sid: str, version: int | None = None) -> PlainTextResponse:
        s = session_or_404(sid)
        lines = [f"{s['title']}", f"Started {s['created_at']}", ""]
        lines += [f"[{fmt_ts(g['start_ms'])}] {g['text']}" for g in pick_segments(sid, version)]
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in s["title"])[:60]
        return PlainTextResponse(
            "\n".join(lines) + "\n",
            headers={"Content-Disposition": f'attachment; filename="{safe or "transcript"}.txt"'})

    # summaries --------------------------------------------------------------

    def summary_out(job: dict | None, sid: str) -> dict | None:
        if not job:
            return None
        out = {k: job[k] for k in ("id", "status", "model", "endpoint", "created_at", "started_at",
                                   "finished_at", "sections_total", "sections_done", "phase", "error")}
        out["hosted"] = bool(job["hosted"])
        out["result"] = json.loads(job["result"]) if job["result"] else None
        # Transcript added since this summary was made.
        out["stale"] = db.max_segment_id(sid) > job["upto_segment_id"]
        return out

    @app.get("/api/sessions/{sid}/summary")
    def get_summary(sid: str) -> dict:
        """The latest summary job, and the latest finished one (shown while a new
        one runs, or after a newer one failed)."""
        session_or_404(sid)
        latest = db.latest_summary(sid)
        done = db.latest_summary(sid, status="done")
        return {"latest": summary_out(latest, sid),
                "done": summary_out(done, sid) if done and (not latest or done["id"] != latest["id"]) else None}

    @app.post("/api/sessions/{sid}/summaries", status_code=202)
    def start_summary(sid: str, body: SummaryIn) -> dict:
        """Queue a summary of the transcript as it is now. Retrying is the same call:
        finished sections are reused from the cache."""
        session_or_404(sid)
        if client.hosted and not body.confirm_hosted:
            raise HTTPException(428, f"the transcript would be sent to {client.host}; confirm first")
        if db.active_summary(sid):
            raise HTTPException(409, "a summary of this lecture is already running")
        upto = db.max_segment_id(sid)
        if upto == 0:
            raise HTTPException(422, "there is no transcript to summarise yet")
        job = db.create_summary(sid, client.model, client.host, client.hosted, upto)
        summariser.notify()
        return summary_out(job, sid)  # type: ignore[return-value]

    @app.post("/api/sessions/{sid}/summaries/{jid}/cancel")
    def cancel_summary(sid: str, jid: int) -> dict:
        session_or_404(sid)
        job = db.get_summary(jid)
        if not job or job["session_id"] != sid:
            raise HTTPException(404, "summary not found")
        if job["status"] == "queued":
            db.update_summary(jid, status="cancelled", finished=True)
        elif job["status"] == "running":
            summariser.cancel(jid)
        return summary_out(db.get_summary(jid), sid)  # type: ignore[return-value]

    @app.get("/api/sessions/{sid}/export.md", response_class=PlainTextResponse)
    def export_md(sid: str, summary: bool = True, transcript: bool = True,
                  version: int | None = None) -> PlainTextResponse:
        s = session_or_404(sid)
        text = to_markdown(s, pick_segments(sid, version), db.latest_summary(sid, status="done"),
                           include_summary=summary, include_transcript=transcript)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in s["title"])[:60]
        return PlainTextResponse(text, media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{safe or "lecture"}.md"'})

    @app.get("/api/sessions/{sid}/prompt.txt", response_class=PlainTextResponse)
    def summary_prompt(sid: str, download: bool = False, version: int | None = None) -> PlainTextResponse:
        """The summary prompt and fenced transcript, for the user's own model.
        Never calls the configured model, so it works without one."""
        s = session_or_404(sid)
        segments = pick_segments(sid, version)
        if not segments:
            raise HTTPException(422, "there is no transcript yet")
        headers = {"Cache-Control": "no-store"}
        if download:
            safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in s["title"])[:60]
            headers["Content-Disposition"] = f'attachment; filename="{safe or "lecture"}-prompt.txt"'
        return PlainTextResponse(build_prompt(s, segments), media_type="text/plain; charset=utf-8",
                                 headers=headers)

    # whisper models -----------------------------------------------------------

    @app.get("/api/models")
    def list_models() -> dict:
        return {"current": worker.transcriber.name, "switch": models.status(), "models": models.models()}

    @app.post("/api/model", status_code=202)
    def switch_model(body: ModelIn) -> dict:
        """Switch the live model. It is downloaded and loaded first; transcription
        carries on with the current model until the new one is ready."""
        if body.name not in MODEL_NAMES:
            raise HTTPException(422, f"unknown model; choose one of {', '.join(sorted(MODEL_NAMES))}")
        if not models.switch(body.name):
            raise HTTPException(409, "a model switch is already under way")
        return models.status()

    # re-transcription -----------------------------------------------------------

    def version_out(v: dict) -> dict:
        out = dict(v)
        fetch = models.fetching.get(v["model"], "")
        out["downloading"] = v["status"] in ("queued", "running") and fetch == "downloading"
        return out

    @app.get("/api/sessions/{sid}/versions")
    def list_versions(sid: str) -> list[dict]:
        session_or_404(sid)
        return [version_out(v) for v in db.list_versions(sid)]

    @app.post("/api/sessions/{sid}/versions", status_code=202)
    def start_version(sid: str, body: VersionIn) -> dict:
        """Re-transcribe the kept audio with another model. The original
        transcript stays as it is; the new text is a separate version."""
        session_or_404(sid)
        if body.model not in MODEL_NAMES:
            raise HTTPException(422, f"unknown model; choose one of {', '.join(sorted(MODEL_NAMES))}")
        chunks = db.chunks_with_audio(sid)
        if not chunks:
            raise HTTPException(409, "this lecture's audio was not kept, so it cannot be re-transcribed")
        if db.active_version(sid):
            raise HTTPException(409, "this lecture is already being re-transcribed")
        v = db.create_version(sid, body.model, len(chunks))
        worker.notify()
        return version_out(v)

    @app.get("/api/sessions/{sid}/versions/{vid}/segments")
    def version_segments(sid: str, vid: int) -> list[dict]:
        session_or_404(sid)
        return pick_segments(sid, vid)

    @app.post("/api/sessions/{sid}/versions/{vid}/cancel")
    def cancel_version(sid: str, vid: int) -> dict:
        session_or_404(sid)
        v = db.get_version(vid)
        if not v or v["session_id"] != sid:
            raise HTTPException(404, "version not found")
        if v["status"] in ("queued", "running"):
            db.finish_version(vid, "cancelled")
        return version_out(db.get_version(vid))  # type: ignore[arg-type]

    return app


def _chunk_out(c: dict) -> dict:
    return {k: c[k] for k in ("id", "session_id", "seq", "start_ms", "duration_ms", "status")}


def _gaps(chunks: list[dict], tolerance_ms: int = 1500) -> list[dict]:
    """Stretches of the session with no audio: capture stopped and resumed, or
    chunks still waiting in the browser."""
    gaps = []
    ordered = sorted(chunks, key=lambda c: c["start_ms"])
    for a, b in zip(ordered, ordered[1:]):
        end = a["start_ms"] + a["duration_ms"]
        if b["start_ms"] - end > tolerance_ms:
            gaps.append({"from_ms": end, "to_ms": b["start_ms"]})
    return gaps

