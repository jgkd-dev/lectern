"""Settings, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data")
    whisper_model: str = "small.en"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = 4
    whisper_beam_size: int = 1
    whisper_language: str | None = "en"
    # Feed the end of the previous chunk's text to Whisper as a prompt. Off by
    # default: in testing Whisper sometimes copied the prompt into the output.
    whisper_prompt_context: bool = False
    keep_audio_default: bool = False
    max_attempts: int = 2
    max_chunk_bytes: int = 25 * 1024 * 1024
    # Start the worker thread (tests turn this off and drive it by hand).
    start_worker: bool = True
    # Host names the API answers to, besides localhost, 127.0.0.1 and ::1.
    extra_hosts: tuple[str, ...] = ()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lectern.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        language = env.get("WHISPER_LANGUAGE", "en").strip()
        return cls(
            data_dir=Path(env.get("LECTERN_DATA_DIR", "data")),
            whisper_model=env.get("WHISPER_MODEL", "").strip() or cls.whisper_model,
            whisper_compute_type=env.get("WHISPER_COMPUTE_TYPE", "").strip() or "int8",
            whisper_cpu_threads=_int(env.get("WHISPER_CPU_THREADS"), 4),
            whisper_beam_size=max(1, _int(env.get("WHISPER_BEAM_SIZE"), 1)),
            whisper_language=None if language in ("", "auto") else language,
            whisper_prompt_context=_bool(env.get("WHISPER_PROMPT_CONTEXT"), False),
            keep_audio_default=_bool(env.get("LECTERN_KEEP_AUDIO"), False),
            max_attempts=max(1, _int(env.get("LECTERN_MAX_ATTEMPTS"), 2)),
            extra_hosts=tuple(h.strip() for h in env.get("LECTERN_ALLOWED_HOSTS", "").split(",") if h.strip()),
        )
