"""Compare Whisper models on accented English, through lectern's own pipeline.

    python scripts/bench_whisper.py MANIFEST.json --models small.en medium.en large-v3-turbo

MANIFEST lists clips with reference text, e.g. a sample of the Edinburgh
International Accents of English Corpus (EdAcc, CC BY-SA 4.0):
    [{"file": "clips/1.wav", "text": "REFERENCE TEXT", "accent": "Kenyan English", "seconds": 4.2}, ...]
Paths are relative to the manifest. No audio is stored in this repository.

Prints word error rate (WER) by accent and overall, and speed (processing time
divided by audio length: below 1 keeps up with a live lecture). Also checks
that silence and noise don't come out as "Thank you", and that a session's
vocabulary isn't copied into the transcript.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lectern.config import Settings  # noqa: E402
from lectern.transcriber import WhisperTranscriber, is_stock_phrase  # noqa: E402

VOCAB = "Vigenère cipher, Kasiski examination, one-time pad, Kerckhoffs's principle, frequency analysis"


def norm(text: str) -> list[str]:
    t = text.lower().replace("-", " ")
    return re.sub(r"[^a-z0-9' ]", " ", t).split()


def edits(ref: list[str], hyp: list[str]) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def write_wav(path: Path, samples: np.ndarray, rate: int = 16000) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def noise_clips(folder: Path) -> list[Path]:
    """Room noise, a fan-like hum with clicks, and near-silence: 15 s each."""
    rng = np.random.default_rng(1)
    t = np.arange(16000 * 15) / 16000
    clips = {
        "room-noise": rng.normal(0, 0.02, t.size),
        "hum-and-clicks": 0.03 * np.sin(2 * np.pi * 100 * t) + rng.normal(0, 0.005, t.size)
        + (rng.random(t.size) > 0.9995) * 0.4,
        "near-silence": rng.normal(0, 0.002, t.size),
    }
    out = []
    for name, x in clips.items():
        p = folder / f"{name}.wav"
        write_wav(p, x)
        out.append(p)
    return out


def raw_whisper(t: WhisperTranscriber, path: Path) -> list[str]:
    """faster-whisper as most apps call it: no speech detection, no filters."""
    from faster_whisper import decode_audio
    t.load()
    segs, _ = t._model.transcribe(decode_audio(str(path), sampling_rate=16000), language="en",
                                  beam_size=1, condition_on_previous_text=False)
    return [s.text.strip() for s in segs if s.text.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--models", nargs="+", default=["small.en", "medium.en", "large-v3-turbo"])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--speech", type=Path, help="a clip of clear speech for the vocabulary echo check")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    clips = json.loads(args.manifest.read_text())
    root = args.manifest.parent
    results: dict = {}
    with tempfile.TemporaryDirectory() as tmp:
        noises = noise_clips(Path(tmp))
        for model in args.models:
            t = WhisperTranscriber(Settings(whisper_cpu_threads=args.threads), model)
            t0 = time.monotonic()
            t.load()
            load_s = time.monotonic() - t0
            per = defaultdict(lambda: [0, 0])  # accent -> [edits, reference words]
            audio_s = proc_s = 0.0
            for c in clips:
                t0 = time.monotonic()
                hyp = " ".join(s.text for s in t.transcribe(root / c["file"]))
                proc_s += time.monotonic() - t0
                audio_s += c["seconds"]
                ref = norm(c["text"])
                per[c["accent"]][0] += edits(ref, norm(hyp))
                per[c["accent"]][1] += len(ref)
            total = [sum(v[0] for v in per.values()), sum(v[1] for v in per.values())]
            phantoms_raw = sum(sum(is_stock_phrase(x) for x in raw_whisper(t, n)) for n in noises)
            phantoms = sum(len(t.transcribe(n)) for n in noises)
            echo = {}
            for n in noises + ([args.speech] if args.speech else []):
                echo[n.stem] = " ".join(s.text for s in t.transcribe(n, hotwords=VOCAB))
            results[model] = {
                "wer": round(total[0] / max(1, total[1]), 4),
                "wer_by_accent": {a: round(e / max(1, w), 4) for a, (e, w) in sorted(per.items())},
                "speed": round(proc_s / max(1e-9, audio_s), 3),
                "load_s": round(load_s, 1),
                "audio_s": round(audio_s),
                "phantoms_plain_faster_whisper": phantoms_raw,
                "phantoms_lectern": phantoms,
                "with_vocabulary": echo,
            }
            print(model, json.dumps(results[model], ensure_ascii=False), flush=True)
            del t
    if args.out:
        args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
