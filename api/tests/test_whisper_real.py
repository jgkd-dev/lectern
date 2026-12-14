"""Chunked transcription of real speech with the real model.

Run with:  pytest -m whisper
  LECTERN_TEST_AUDIO   audio file(s), separated by ':' (default: tests/data/jfk.flac)
  LECTERN_TEST_MODEL   Whisper model (default: tiny.en)
  LECTERN_TEST_CHUNK_S chunk length in seconds (default: 15)

The audio is split the way the browser does it (contiguous 16 kHz mono 16-bit
WAV chunks), uploaded through the API and transcribed by the worker. Audio is
not committed to the repository; CI downloads a public-domain sample.
"""

from __future__ import annotations

import difflib
import io
import os
import re
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from lectern.config import Settings
from lectern.main import create_app
from lectern.transcriber import WhisperTranscriber

pytestmark = pytest.mark.whisper

JFK = ("and so my fellow americans ask not what your country can do for you "
       "ask what you can do for your country")
GETTYSBURG = ("four score and seven years ago our fathers brought forth on this continent a new nation "
              "conceived in liberty and dedicated to the proposition that all men are created equal")


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z ]", " ", text.lower().replace("-", " ")).split()


def recall(reference: str, text: str) -> float:
    ref = words(reference)
    sm = difflib.SequenceMatcher(None, ref, words(text), autojunk=False)
    return sum(b.size for b in sm.get_matching_blocks()) / len(ref)


def to_wav(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return buf.getvalue()


def audio_files() -> list[Path]:
    raw = os.environ.get("LECTERN_TEST_AUDIO") or str(Path(__file__).parent / "data" / "jfk.flac")
    files = [Path(p) for p in raw.split(":") if p]
    missing = [str(p) for p in files if not p.exists()]
    if missing:
        pytest.skip(f"test audio not found: {missing}")
    return files


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from faster_whisper import decode_audio

    files = audio_files()
    chunk_s = float(os.environ.get("LECTERN_TEST_CHUNK_S", "15"))
    settings = Settings(
        data_dir=tmp_path_factory.mktemp("data"),
        whisper_model=os.environ.get("LECTERN_TEST_MODEL", "tiny.en"),
        whisper_cpu_threads=int(os.environ.get("WHISPER_CPU_THREADS", "4")),
        start_worker=True,
        start_summariser=False,
    )
    audio = np.concatenate([decode_audio(str(f), sampling_rate=16000) for f in files])
    step = int(chunk_s * 16000)
    app = create_app(settings, WhisperTranscriber(settings))
    with TestClient(app, base_url="http://localhost") as c:
        sid = c.post("/api/sessions", json={"title": "real audio"}).json()["id"]
        paths = []
        for seq, start in enumerate(range(0, len(audio), step)):
            part = audio[start:start + step]
            r = c.put(f"/api/sessions/{sid}/chunks/{seq}",
                      params={"start_ms": start * 1000 // 16000, "duration_ms": len(part) * 1000 // 16000},
                      content=to_wav(part))
            assert r.status_code == 201
            paths.append(Path(app.state.db.find_chunk(sid, seq)["audio_path"]))
        n = len(paths)
        deadline = time.time() + max(300, len(audio) / 16000 * 3)
        while time.time() < deadline:
            d = c.get(f"/api/sessions/{sid}").json()
            if d["chunk_counts"]["done"] + d["chunk_counts"]["failed"] == n:
                break
            time.sleep(0.5)
        yield {
            "detail": c.get(f"/api/sessions/{sid}").json(),
            "segments": c.get(f"/api/sessions/{sid}/segments").json(),
            "status": c.get("/api/status").json(),
            "txt": c.get(f"/api/sessions/{sid}/transcript.txt").text,
            "total_ms": len(audio) * 1000 // 16000,
            "chunks": n,
            "paths": paths,
            "files": files,
        }


def test_every_chunk_transcribed(run):
    d = run["detail"]
    assert d["chunk_counts"]["failed"] == 0, d["failed"]
    assert d["chunk_counts"]["done"] == run["chunks"]
    assert run["status"]["model_state"] == "ready"


def test_timestamps_are_ordered_and_in_range(run):
    segs = run["segments"]
    assert segs, "no text at all"
    starts = [s["start_ms"] for s in segs]
    assert starts == sorted(starts)
    for s in segs:
        assert 0 <= s["start_ms"] <= s["end_ms"] <= run["total_ms"]


def test_text_matches_the_speech(run):
    text = " ".join(s["text"] for s in run["segments"])
    names = " ".join(f.name for f in run["files"])
    if "jfk" in names:
        assert recall(JFK, text) >= 0.8, text
    readings = sum(1 for f in run["files"] if "ga_" in f.name or "gettysburg" in f.name)
    if readings:
        assert recall(GETTYSBURG, text) >= 0.8, text
        # Every reading opens with these words. Whisper used to drop them when a
        # chunk boundary fell mid-sentence (it returned only the first sentence).
        assert len(re.findall(r"(four|for|4) score", text.lower())) == readings, text
    assert len(words(text)) >= run["total_ms"] / 1000 * 1.0  # roughly 1+ word per second of speech


def test_audio_deleted_after_transcription(run):
    assert not any(p.exists() for p in run["paths"])


def test_keeps_up_with_real_time(run):
    speed = run["status"]["speed"]
    print(f"\nreal-time factor: {speed:.3f}  ({run['chunks']} chunks, {run['total_ms'] / 1000:.0f} s audio)")
    assert speed < 1.0


VOCAB = "Vigenère cipher, Kasiski examination, one-time pad, Kerckhoffs's principle, frequency analysis"


@pytest.fixture(scope="module")
def model():
    t = WhisperTranscriber(Settings(whisper_cpu_threads=int(os.environ.get("WHISPER_CPU_THREADS", "4"))),
                           os.environ.get("LECTERN_TEST_MODEL", "tiny.en"))
    t.load()
    return t


@pytest.mark.parametrize("kind", ["room-noise", "hum-and-clicks", "near-silence"])
def test_noise_and_silence_give_no_text(model, tmp_path, kind):
    """Whisper writes "Thank you." over quiet audio; lectern must not."""
    rng = np.random.default_rng(1)
    t = np.arange(16000 * 15) / 16000
    x = {"room-noise": rng.normal(0, 0.02, t.size),
         "hum-and-clicks": 0.03 * np.sin(2 * np.pi * 100 * t) + rng.normal(0, 0.005, t.size)
         + (rng.random(t.size) > 0.9995) * 0.4,
         "near-silence": rng.normal(0, 0.002, t.size)}[kind]
    path = tmp_path / f"{kind}.wav"
    path.write_bytes(to_wav(x))
    assert model.transcribe(path) == []
    assert model.transcribe(path, hotwords=VOCAB) == []  # and no vocabulary echoed into it


def test_vocabulary_is_not_echoed_into_real_speech(model, tmp_path):
    from faster_whisper import decode_audio

    files = audio_files()
    path = tmp_path / "speech.wav"
    path.write_bytes(to_wav(decode_audio(str(files[0]), sampling_rate=16000)[: 16000 * 15]))
    plain = " ".join(s.text for s in model.transcribe(path))
    hinted = " ".join(s.text for s in model.transcribe(path, hotwords=VOCAB))
    for term in ("vigen", "kasiski", "kerckhoffs", "one-time pad", "frequency analysis"):
        assert term not in hinted.lower(), hinted
    if "jfk" in files[0].name:
        assert recall(JFK, hinted) >= 0.8, hinted
    assert len(words(hinted)) >= len(words(plain)) * 0.8
