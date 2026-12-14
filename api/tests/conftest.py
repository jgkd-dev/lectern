from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lectern.config import Settings
from lectern.main import create_app
from lectern.transcriber import Segment


def wav_bytes(seconds: float = 1.0, rate: int = 16000, freq: float = 440.0) -> bytes:
    n = int(seconds * rate)
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


class FakeTranscriber:
    """Returns canned segments; can be told to fail."""

    name = "fake"

    def __init__(self):
        self.fail_times = 0
        self.fail_load = False
        self.calls: list[tuple[Path, str]] = []
        self.hotwords: list[str] = []
        self.result = [Segment(0.5, 2.0, "hello there"), Segment(2.5, 4.0, "general kenobi")]

    def load(self) -> None:
        if self.fail_load:
            raise RuntimeError("model download failed")

    def transcribe(self, audio_path: Path, prompt: str = "", hotwords: str = "") -> list[Segment]:
        self.calls.append((audio_path, prompt))
        self.hotwords.append(hotwords)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("decoder exploded")
        return list(self.result)


@pytest.fixture
def fake() -> FakeTranscriber:
    return FakeTranscriber()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", start_worker=False, start_summariser=False, max_attempts=2,
                    whisper_prompt_context=True)


@pytest.fixture
def client(settings: Settings, fake: FakeTranscriber):
    app = create_app(settings, fake)
    with TestClient(app, base_url="http://localhost") as c:
        c.worker = app.state.worker  # type: ignore[attr-defined]
        c.db = app.state.db  # type: ignore[attr-defined]
        yield c


@pytest.fixture
def session(client) -> dict:
    r = client.post("/api/sessions", json={"title": "Test lecture"})
    assert r.status_code == 201
    return r.json()


def put_chunk(client, sid: str, seq: int, start_ms: int, duration_ms: int = 15000,
              body: bytes | None = None):
    return client.put(
        f"/api/sessions/{sid}/chunks/{seq}",
        params={"start_ms": start_ms, "duration_ms": duration_ms},
        content=wav_bytes(0.2) if body is None else body,
        headers={"Content-Type": "audio/wav"},
    )
