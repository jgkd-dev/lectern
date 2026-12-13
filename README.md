![lectern.](brand/og-image.png)

# lectern.

Self-hosted lecture transcription and summaries. lectern listens to an online lecture (for example Microsoft Teams in the browser), transcribes it on your own machine, and summarises the transcript.

> **Status: 0.1 listen.** Capture, chunking, live transcript and saved sessions work. Summaries and Markdown export arrive in 0.2. See the [plan](docs/PLAN.md).

## What 0.1 does
- Captures a Chrome tab's audio, with your microphone optional
- Transcribes locally with faster-whisper and shows a live, timestamped transcript
- Saves as it goes: a reload, browser crash or server restart loses at most about 2 s of audio
- Shows clearly when capture stops, the server is unreachable, or transcription falls behind (in the page and in the tab title)
- Keeps audio that fails to transcribe so it can be retried; other audio is deleted once transcribed unless you opt in
- Downloads the transcript as `.txt`

## Quick start
Requires Docker with Compose v2, and Chrome (or another Chromium browser).

```bash
git clone https://github.com/jgkd-dev/lectern.git
cd lectern
cp .env.example .env   # optional: change the model or port
docker compose up
```

Open <http://localhost:8080> in Chrome. The first start downloads the Whisper model (small.en, about 500 MB) into `./data/models`, so do it once **before** the lecture. Transcripts are stored in `./data/lectern.db`.

On Linux, the API runs as uid/gid 1000 so that `./data` stays yours. If `id -u` or `id -g` prints something else, set `LECTERN_UID` and `LECTERN_GID` in `.env`.

To record:
1. Join the lecture **in Chrome**, in its own tab.
2. In lectern, press **Start recording**, confirm the consent reminder, pick the lecture's tab and tick **Also share tab audio**.
3. Keep the lectern tab open and switch to the lecture. The lectern tab title shows `● REC`, or `⚠` when something is wrong.
4. Press **Stop recording** at the end. If the page was reloaded or capture stopped, press **Resume capture**: the same session continues.

Only the web port is published, on 127.0.0.1. The API refuses requests whose Host is not localhost (DNS rebinding) and writes from other sites (Origin checks), and only accepts WAV uploads. There is no sign-in before 0.3, so do not expose lectern to a network.

## Choosing a Whisper model
Measured on an Intel i7-1165G7 (4 cores, 8 threads, AVX-512, no GPU) with 11 minutes of real speech (LibriVox recordings) in 15 s chunks, int8, 4 threads, beam size 1. Speed is processing time divided by audio length; lower is faster, and below 1 keeps up.

| Model | Speed | Words recovered | Notes |
|---|---|---|---|
| tiny.en | 0.03 | 92% | Fast, noticeably more mistakes |
| base.en | 0.07 | 94% | Good fallback on slow or busy machines |
| **small.en** | **0.14–0.19** | **93–95%** | **Default.** 5× headroom while Chrome and Teams also use the CPU |
| distil-small.en | 0.09 | 95% | Faster alternative; less tested on accented speech |
| medium.en | 0.30 | 96% | Only 3× headroom on an idle laptop: risky during a video call, and slow on battery |

Word scores are rough (clear read speech, so all models score high); they say little about technical vocabulary or accents. If the app says it is falling behind, set `WHISPER_MODEL=base.en` in `.env` and restart with `docker compose up`.

## How it works
```
Chrome tab audio ─┐  AudioWorklet   resample    ~15 s WAV chunks,   IndexedDB    PUT /api/…/chunks/{seq}
microphone (opt.)─┴─> mono PCM ──> 16 kHz ──> cut at quiet points ──> outbox ──────────────┐
                                                                                         v
        live transcript <── poll every 2 s <── SQLite (segments) <── worker <── faster-whisper (int8, CPU)
```
- **No audio gaps:** raw PCM from an AudioWorklet is cut into self-contained WAV files at the quietest moment between 12 and 17 s, so words are rarely split and timestamps are exact.
- **Nothing lost on reload:** each chunk goes to IndexedDB before upload and is removed only once the server has stored it. The chunk being recorded is checkpointed every 2 s.
- **Idempotent uploads:** chunks are numbered, so retries never duplicate text.
- **Whisper skips:** Whisper sometimes returns only a chunk's first sentence and drops the rest. lectern compares the output with where voice-activity detection heard speech and transcribes any missed part again.
- **Failures:** a failed chunk is retried once, then marked failed with its audio kept. **Retry** in the app puts it back in the queue.

## Development
```bash
# API (Python 3.12); dependencies are hash-locked
cd api && python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
python -m pytest                         # unit tests, fake transcriber
python -m pytest -m whisper              # real model on real audio, see tests/test_whisper_real.py
LECTERN_DATA_DIR=../data uvicorn --factory lectern.main:create_app --host 127.0.0.1

# Web (Node 22)
cd web && npm ci
npm run dev                              # http://127.0.0.1:5173, proxies /api to :8000
npm test && npm run check && npm run build
```
To change Python dependencies, edit `requirements.in` or `requirements-dev.in` and regenerate the lockfiles with `pip-compile` (see the top of each file). Dependabot proposes weekly updates for npm, pip, Docker images and GitHub Actions.

The real-audio test needs speech files that are not stored in the repository. CI downloads a public-domain sample (`jfk.flac` from the faster-whisper repository).

See [docs/TESTING-0.1.md](docs/TESTING-0.1.md) for what was tested and the checks to do yourself before a lecture.

## Privacy and consent
You are responsible for having permission to record. Check your institution's recording policy and tell the lecturer and anyone else who can be heard. lectern shows a reminder before each new recording. Audio is transcribed on your machine and deleted once transcribed, unless you tick **Keep audio** or it failed to transcribe. Transcripts are stored in `data/lectern.db`.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## Licence
[AGPL-3.0-or-later](LICENSE) © 2026 Joseph Dean. If you distribute a modified version, or let others use it over a network, you must offer them its source under the same licence. The app's footer links to the source.
