"""Speech-to-text. The real one wraps faster-whisper; tests use a fake."""

from __future__ import annotations

import logging
import re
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

    def transcribe(self, audio_path: Path, prompt: str = "", hotwords: str = "") -> list[Segment]: ...


# Phrases Whisper writes over silence or noise: they were common in its
# training subtitles. Real speech saying them is kept (see is_phantom).
PHANTOMS = frozenset({
    "thank you", "thank you very much", "thanks", "thanks for watching", "thank you for watching",
    "thank you so much for watching", "thanks for listening", "thank you for listening",
    "please subscribe", "subscribe", "like and subscribe", "bye", "bye bye", "goodbye", "you", "okay",
    "subtitles by the amara org community", "transcribed by", "music", "applause", "silence",
})


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z']+", text.lower().replace(".", " ")))


def is_stock_phrase(text: str) -> bool:
    """'Thank you.', 'Thank you. Thank you.', 'Thanks for watching!'"""
    n = _norm(text)
    if not n:
        return True  # only punctuation or music symbols
    if n in PHANTOMS:
        return True
    return bool(re.fullmatch(r"(?:(?:thank you|thanks)(?: very much| so much)? ?)+", n))


def speech_share(start: float, end: float, speech: list[tuple[float, float]]) -> float:
    """How much of [start, end] the voice-activity detector heard as speech."""
    if end <= start:
        return 0.0
    heard = sum(max(0.0, min(end, b) - max(start, a)) for a, b in speech)
    return min(1.0, heard / (end - start))


def is_phantom(text: str, start: float, end: float, speech: list[tuple[float, float]],
               no_speech_prob: float, avg_logprob: float, previous: str = "") -> bool:
    """A stock phrase Whisper made up: little speech under it, Whisper unsure,
    or the same phrase again straight after itself."""
    if not is_stock_phrase(text):
        return False
    return (speech_share(start, end, speech) < 0.5 or no_speech_prob > 0.3 or avg_logprob < -0.6
            or _norm(text) == _norm(previous))


def vocabulary_terms(vocabulary: str) -> list[str]:
    """'Vigenère cipher, Kasiski; one-time pad' -> the terms, cleaned."""
    terms = [" ".join(t.split()) for t in re.split(r"[,;\n]", vocabulary)]
    return [t for t in terms if t][:100]


def is_echo(text: str, vocabulary: str, heard: float) -> bool:
    """Whisper copying the vocabulary list into the transcript. A sentence that
    uses the terms is kept: an echo is mostly terms, three or more of them (or
    two where little speech was heard), and adds almost nothing else."""
    terms = vocabulary_terms(vocabulary)
    if not terms:
        return False
    n = _norm(text)
    if n and n == _norm(", ".join(terms)):
        return True
    said = n.split()
    if not said:
        return False
    vocab_words = set(_norm(" ".join(terms)).split())
    share = sum(w in vocab_words for w in said) / len(said)
    hits = sum(1 for t in terms if _norm(t) and f" {_norm(t)} " in f" {n} ")
    return share >= 0.75 and (hits >= 3 or (hits >= 2 and heard < 0.5))


def vocabulary_hotwords(vocabulary: str) -> str:
    """The terms as faster-whisper hotwords."""
    return ", ".join(vocabulary_terms(vocabulary))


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

    def __init__(self, settings: Settings, name: str | None = None):
        self.settings = settings
        self.name = name or settings.whisper_model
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

    def _run(self, audio, offset: float, prompt: str, speech: list[tuple[float, float]],
             hotwords: str = "", vocabulary: str = "") -> list[Segment]:
        assert self._model is not None
        language = "en" if self.name.endswith(".en") else self.settings.whisper_language
        segments, _info = self._model.transcribe(
            audio,
            language=language,
            beam_size=self.settings.whisper_beam_size,
            # Each chunk stands alone; earlier text would only add errors.
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            # Module terms (the session's vocabulary), as a hint.
            hotwords=hotwords or None,
            # Skip silence. Without this Whisper invents text in quiet gaps.
            vad_filter=True,
            vad_parameters=self.VAD,
            # Word timings make segment ends exact, which the gap check needs,
            # and let Whisper skip silences of 2 s or more inside a segment.
            word_timestamps=True,
            hallucination_silence_threshold=2.0,
        )
        out: list[Segment] = []
        previous = ""
        for s in segments:  # a generator: decoding happens here
            text = s.text.strip()
            start, end = offset + float(s.start), offset + float(s.end)
            if not text:
                continue
            if is_phantom(text, start, end, speech, float(s.no_speech_prob), float(s.avg_logprob), previous):
                log.info("dropped %r over silence or noise", text)
                continue
            if vocabulary and is_echo(text, vocabulary, speech_share(start, end, speech)):
                log.info("dropped %r: the vocabulary copied into the transcript", text)
                continue
            out.append(Segment(start, end, text))
            previous = text
        return out

    def transcribe(self, audio_path: Path, prompt: str = "", hotwords: str = "") -> list[Segment]:
        from faster_whisper import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        audio = decode_audio(str(audio_path), sampling_rate=self.RATE)
        speech = [(c["start"] / self.RATE, c["end"] / self.RATE)
                  for c in get_speech_timestamps(audio, VadOptions(**self.VAD))]
        if not speech:
            return []  # silence: nothing for Whisper to invent text over
        self.load()
        result = self._run(audio, 0.0, prompt, speech, vocabulary_hotwords(hotwords), hotwords)
        for _ in range(self.RECOVERY_PASSES):
            gaps = uncovered(speech, [(s.start, s.end) for s in result])
            if not gaps:
                break
            found = []
            for start, end in gaps:
                a = max(0, int((start - 0.2) * self.RATE))
                b = min(len(audio), int((end + 0.2) * self.RATE))
                # No prompt or vocabulary here: Whisper tends to copy them into short audio.
                found += self._run(audio[a:b], a / self.RATE, "", speech)
            if not found:
                break
            log.info("recovered %d segment(s) Whisper skipped in %s", len(found), audio_path.name)
            result = sorted(result + found, key=lambda s: s.start)
        return result
