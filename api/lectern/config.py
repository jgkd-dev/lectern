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
    # Summaries: any OpenAI-compatible endpoint. Default: the bundled Ollama.
    llm_base_url: str = "http://ollama:11434/v1"
    llm_model: str = "llama3.2:3b"
    llm_api_key: str = ""
    # None: decide from the URL (localhost, private addresses and "ollama" are local).
    llm_hosted: bool | None = None
    # Download the model on first use when the endpoint is Ollama.
    llm_auto_pull: bool = True
    # Words per section (about 10 minutes of speech). Keep well inside the model's context.
    llm_section_words: int = 1500
    llm_timeout_s: int = 900
    llm_temperature: float = 0.2
    # Wait for live transcription to catch up before each request to the model.
    llm_yield_to_transcription: bool = True
    # Start the summariser thread.
    start_summariser: bool = True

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
            llm_base_url=(env.get("LLM_BASE_URL", "").strip() or cls.llm_base_url).rstrip("/"),
            llm_model=env.get("LLM_MODEL", "").strip() or cls.llm_model,
            llm_api_key=env.get("LLM_API_KEY", "").strip(),
            llm_hosted=None if env.get("LLM_HOSTED", "").strip() in ("", "auto")
            else _bool(env.get("LLM_HOSTED"), False),
            llm_auto_pull=_bool(env.get("LLM_AUTO_PULL"), True),
            llm_section_words=max(200, _int(env.get("LLM_SECTION_WORDS"), 1500)),
            llm_timeout_s=max(30, _int(env.get("LLM_TIMEOUT_S"), 900)),
        )
