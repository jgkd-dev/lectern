"""Speech-to-text. The real one wraps faster-whisper; tests use a fake."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .config import Settings

log = logging.getLogger("lectern.transcriber")


@dataclass(frozen=True)
class Segment:
    start: float  # seconds from the start of the chunk
    end: float
    text: str


class Transcriber(Protocol):
    name: str

    def load(self) -> None: ...

    def transcribe(self, audio_path: Path, prompt: str = "") -> list[Segment]: ...


def uncovered(speech: list[tuple[float, float]], segments: list[tuple[float, float]],
              *, pad: float = 0.3, min_speech: float = 1.0, join: float = 1.0) -> list[tuple[float, float]]:
    """Stretches of detected speech that no transcribed segment covers.

    Whisper sometimes stops early and returns only the first sentence of a
    chunk (the rest is silently dropped). Comparing its output with where the
    voice-activity detector heard speech finds the missing parts, so they can
    be transcribed again. Returns (start, end) windows in seconds.
    """
    covered = sorted((max(0.0, a - pad), b + pad) for a, b in segments)
    pieces: list[tuple[float, float]] = []
    for s, e in sorted(speech):
        cur = s
        for a, b in covered:
            if b <= cur or a >= e:
                continue
            if a > cur:
                pieces.append((cur, a))
            cur = max(cur, b)
            if cur >= e:
                break
        if cur < e:
            pieces.append((cur, e))
    windows: list[list[float]] = []  # [start, end, seconds of speech]
    for s, e in pieces:
        if windows and s - windows[-1][1] < join and not any(windows[-1][1] <= a < s for a, _ in covered):
            windows[-1][1] = e
            windows[-1][2] += e - s
        else:
            windows.append([s, e, e - s])
    return [(s, e) for s, e, speech_s in windows if speech_s >= min_speech]


class WhisperTranscriber:
    """faster-whisper on the CPU with int8 weights. The model is downloaded into
    HF_HOME on first load and reused after that."""

    RATE = 16000
    VAD = {"min_silence_duration_ms": 500}
    RECOVERY_PASSES = 2

    def __init__(self, settings: Settings):
        self.settings = settings
        self.name = settings.whisper_model
        self._model = None

    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel  # heavy import, keep it lazy

        log.info("loading whisper model %s (%s, %d threads)", self.name,
                 self.settings.whisper_compute_type, self.settings.whisper_cpu_threads)
        self._model = WhisperModel(
            self.name,
            device="cpu",
            compute_type=self.settings.whisper_compute_type,
            cpu_threads=self.settings.whisper_cpu_threads,
        )
        log.info("whisper model ready")

    def _run(self, audio, offset: float, prompt: str) -> list[Segment]:
        assert self._model is not None
        language = "en" if self.name.endswith(".en") else self.settings.whisper_language
        segments, _info = self._model.transcribe(
            audio,
            language=language,
            beam_size=self.settings.whisper_beam_size,
            # Each chunk stands alone; earlier text would only add errors.
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            # Skip silence. Without this Whisper invents text in quiet gaps.
            vad_filter=True,
            vad_parameters=self.VAD,
            # Word timings make segment ends exact, which the gap check needs.
            word_timestamps=True,
        )
        out = []
        for s in segments:  # a generator: decoding happens here
            text = s.text.strip()
            if text:
                out.append(Segment(offset + float(s.start), offset + float(s.end), text))
        return out

    def transcribe(self, audio_path: Path, prompt: str = "") -> list[Segment]:
        self.load()
        from faster_whisper import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        audio = decode_audio(str(audio_path), sampling_rate=self.RATE)
        result = self._run(audio, 0.0, prompt)
        speech = [(c["start"] / self.RATE, c["end"] / self.RATE)
                  for c in get_speech_timestamps(audio, VadOptions(**self.VAD))]
        for _ in range(self.RECOVERY_PASSES):
            gaps = uncovered(speech, [(s.start, s.end) for s in result])
            if not gaps:
                break
            found = []
            for start, end in gaps:
                a = max(0, int((start - 0.2) * self.RATE))
                b = min(len(audio), int((end + 0.2) * self.RATE))
                # No prompt here: Whisper tends to copy a prompt into short audio.
                found += self._run(audio[a:b], a / self.RATE, "")
            if not found:
                break
            log.info("recovered %d segment(s) Whisper skipped in %s", len(found), audio_path.name)
            result = sorted(result + found, key=lambda s: s.start)
        return result
