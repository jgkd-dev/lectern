"""faster-whisper decodes audio with PyAV. A PyAV release once broke this
(av 19 dropped an argument faster-whisper passes), so check it directly."""

import pytest

from .conftest import wav_bytes

decode_audio = pytest.importorskip("faster_whisper").decode_audio


def test_decodes_browser_style_wav(tmp_path):
    p = tmp_path / "chunk.wav"
    p.write_bytes(wav_bytes(1.5))
    audio = decode_audio(str(p), sampling_rate=16000)
    assert abs(len(audio) - 24000) <= 1
    assert 0.1 < float(abs(audio).max()) <= 1.0
