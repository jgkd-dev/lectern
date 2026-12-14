"""Whisper models: which ones there are, which are downloaded, and switching
between them without stopping transcription.

A switch downloads the new model completely, then loads it, and only then hands
it to the worker, which takes it between two chunks. Until that moment live
transcription carries on with the old model. The choice is saved in the data
folder, so it survives a restart.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("lectern.models")


@dataclass(frozen=True)
class ModelInfo:
    name: str
    size_mb: int
    note: str


CATALOGUE = (
    ModelInfo("tiny.en", 75, "Fastest, least accurate. For very slow machines."),
    ModelInfo("base.en", 141, "Fast; misses more words, especially with accents."),
    ModelInfo("small.en", 464, "The default: keeps up on most laptops."),
    ModelInfo("medium.en", 1530, "More accurate, about three times slower than small.en."),
    ModelInfo("large-v3-turbo", 1620, "Most accurate; multilingual. Needs a fast machine for live use."),
)
NAMES = {m.name for m in CATALOGUE}
CHOICE_FILE = "whisper_model.txt"


def saved_choice(data_dir: Path, default: str) -> str:
    """The model chosen in the app, if any, else `default` (WHISPER_MODEL)."""
    try:
        name = (data_dir / CHOICE_FILE).read_text().strip()
    except OSError:
        return default
    return name if name in NAMES else default


def is_downloaded(name: str) -> bool:
    from faster_whisper.utils import download_model
    try:
        download_model(name, local_files_only=True)
        return True
    except Exception:
        return False


def download(name: str) -> None:
    from faster_whisper.utils import download_model
    download_model(name)


def cached_bytes(name: str) -> int:
    """Bytes of the model in the Hugging Face cache so far, finished or not."""
    from faster_whisper.utils import _MODELS
    repo = _MODELS.get(name, name)
    root = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    blobs = root / f"models--{repo.replace('/', '--')}" / "blobs"
    try:
        return sum(f.stat().st_size for f in blobs.iterdir() if f.is_file())
    except OSError:
        return 0


class ModelManager:
    """Downloads and loads a model in the background, then hands it over."""

    def __init__(self, data_dir: Path, current: str, *, hand_over: Callable[[object], None],
                 make: Callable[[str], object], downloaded: Callable[[str], bool] = is_downloaded,
                 fetch: Callable[[str], None] = download, progress_bytes: Callable[[str], int] = cached_bytes):
        self.data_dir = data_dir
        self.current = current
        self._hand_over = hand_over
        self._make = make
        self._downloaded = downloaded
        self._fetch = fetch
        self._progress_bytes = progress_bytes
        self._lock = threading.Lock()
        self.target: str | None = None
        self.state: str | None = None  # downloading | loading | error
        self.error: str | None = None
        self.fetching: dict[str, str] = {}  # downloads for re-transcription: downloading | done | error: …
        self._thread: threading.Thread | None = None

    def busy(self) -> bool:
        return self.state in ("downloading", "loading")

    def status(self) -> dict:
        progress = None
        if self.state == "downloading" and self.target:
            size = next((m.size_mb for m in CATALOGUE if m.name == self.target), 0) * 1_000_000
            progress = min(0.99, self._progress_bytes(self.target) / size) if size else None
        return {"current": self.current, "target": self.target, "state": self.state,
                "error": self.error, "progress": progress}

    def models(self) -> list[dict]:
        return [{"name": m.name, "size_mb": m.size_mb, "note": m.note,
                 "downloaded": m.name == self.current or self._downloaded(m.name)} for m in CATALOGUE]

    def ready(self, name: str) -> bool:
        """True once `name` is downloaded. Otherwise start downloading it in the
        background (once) and return False: the caller tries again later."""
        if name == self.current or self.fetching.get(name) == "done" or self._downloaded(name):
            return True  # a finished download counts, so it is never fetched twice
        with self._lock:
            state = self.fetching.get(name, "")
            if state.startswith("error"):
                del self.fetching[name]  # the next request tries again
                raise RuntimeError(f"could not download {name}: {state[7:]}")
            if state != "downloading":
                self.fetching[name] = "downloading"
                threading.Thread(target=self._prefetch, args=(name,), name="lectern-fetch", daemon=True).start()
        return False

    def _prefetch(self, name: str) -> None:
        try:
            self._fetch(name)
            self.fetching[name] = "done"
        except Exception as exc:
            log.exception("could not download %s", name)
            self.fetching[name] = f"error: {type(exc).__name__}: {exc}"

    def switch(self, name: str) -> bool:
        """Start switching to `name`. False if a switch is already under way."""
        if name not in NAMES:
            raise ValueError(f"unknown model {name}")
        with self._lock:
            if self.busy():
                return False
            if name == self.current:
                self.target, self.state, self.error = None, None, None
                return True
            self.target, self.state, self.error = name, "downloading", None
            self._thread = threading.Thread(target=self._switch, args=(name,), name="lectern-models", daemon=True)
            self._thread.start()
        return True

    def wait(self, timeout: float = 30) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _switch(self, name: str) -> None:
        try:
            if not self._downloaded(name):
                log.info("downloading whisper model %s", name)
                self._fetch(name)
            self.state = "loading"
            model = self._make(name)
            load = getattr(model, "load", None)
            if load:
                load()  # fully loaded before the worker sees it
            self._hand_over(model)
            (self.data_dir / CHOICE_FILE).write_text(name + "\n")
            log.info("switched whisper model to %s", name)
            self.current, self.target, self.state = name, None, None
        except Exception as exc:  # network down, disk full, out of memory
            log.exception("could not switch to %s", name)
            self.state, self.error = "error", f"{type(exc).__name__}: {exc}"
