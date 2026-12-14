![lectern.](brand/og-image.png)

# lectern.

Self-hosted lecture transcription and summaries. lectern listens to an online lecture (for example Microsoft Teams in the browser), transcribes it on your own machine, and summarises the transcript.

> **Status: 0.2 summarise.** Live transcription, saved sessions, summaries and Markdown export work. Sign-in for self-hosting arrives in 0.3. See the [plan](docs/PLAN.md).

## What it does
- Captures a Chrome tab's audio, with your microphone optional
- Transcribes locally with faster-whisper and shows a live, timestamped transcript
- Saves as it goes: a reload, browser crash or server restart loses at most about 2 s of audio
- Shows clearly when capture stops, the server is unreachable, or transcription falls behind (in the page and in the tab title)
- Keeps audio that fails to transcribe so it can be retried; other audio is deleted once transcribed unless you opt in
- Summarises a lecture into an overview, key points, definitions, actions and deadlines, and open questions, each with a timestamp that jumps to that point in the transcript
- Exports the summary and transcript as Markdown (and the transcript as `.txt`)
- **Copy for your own model:** copies the summary prompt and the timestamped transcript, to paste into any chatbot or local model, even with no summary model set up
- Summaries use any OpenAI-compatible endpoint: a bundled Ollama by default, your own Ollama, or a hosted API such as OpenRouter (with a warning before anything leaves your machine)

## Quick start
Requires Docker with Compose v2, and Chrome (or another Chromium browser).

```bash
git clone https://github.com/jgkd-dev/lectern.git
cd lectern
cp .env.example .env   # settings; by default this includes the bundled Ollama for summaries
docker compose up
```

Open <http://localhost:8080> in Chrome. The first start downloads the Whisper model (small.en, about 500 MB) into `./data/models` and, with the bundled Ollama, the Ollama image (about 9 GB) and the summary model (about 2 GB) into `./data/ollama`. Do it once **before** the lecture. Transcripts are stored in `./data/lectern.db`.

Without a `.env` file, lectern starts without the bundled Ollama: transcription works, and the summary panel explains how to add a model. See [Summaries](#summaries) for the three setups.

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

## Summaries
Press **Summarise** on a lecture, during or after it. The transcript is split into sections of about ten minutes, each section is summarised, and the sections are merged. A two-hour lecture takes about 23 minutes with the default model on the laptop below; a hosted model takes a minute or two.

- **The transcript is never changed.** Summaries are stored separately. If summarising fails, the error is shown with **Retry**, and a retry reuses the sections already done.
- **Transcript text is treated as data.** Each section is fenced with a random marker and the prompt says it is data, so "ignore your instructions" spoken in a lecture is summarised, not obeyed. Replies are parsed as JSON and every timestamp is checked against the transcript.
- **Live transcription comes first.** The summariser waits while transcription has audio queued, and the bundled Ollama gets a quarter of the normal CPU share.
- **Hosted models need consent.** If the endpoint is not on this machine or your local network, the app names it and asks before sending a transcript (the API refuses otherwise).

Small models make predictable mistakes, so lectern checks their work in code as well as in the prompt (see `api/lectern/checks.py`):

- **Deadlines said in passing are caught.** Any line that sets work with a time attached ("your report has to be in by five o'clock today") becomes an action with its due date, even if the model missed it.
- **Only work still to do.** Exercises done in the lecture ("take five minutes now", "have a go now") and work already handed in are not listed as actions.
- **No introductions or personal details.** Lines where someone introduces themselves ("my name is…, I live in…") are hidden from the model. A transcript has no speaker labels, so a student's introduction can't be told from the lecturer's, and neither is summarised.
- **Only subject terms are defined,** and only where the lecturer actually defined them; everyday words are dropped.
- **Only open questions.** A question the lecture answers in the next sentence or two is dropped.
- **Timestamps point at the right line.** When the model gives the time of a nearby line, the item is moved to the line it actually comes from.
- **Nothing important left out.** Every section of the lecture keeps at least one key point, and a named method the lecturer defined (the Vigenère cipher, say) is added to the key points if the model left it out.

These checks are for English lectures. They are conservative: when unsure, they keep what the model wrote.

### Three setups
Pick one in `.env` (all three are written out in `.env.example`):

| | Setup | `.env` |
|---|---|---|
| A | **Bundled Ollama** (default). Compose starts an Ollama container; the model downloads on first start. Nothing leaves your machine. Needs about 11 GB of disk. | `COMPOSE_PROFILES=ollama`<br>`LLM_BASE_URL=http://ollama:11434/v1` |
| B | **Your own Ollama**, already installed on this machine. No extra download. | `LLM_BASE_URL=http://host.docker.internal:11434/v1`<br>(no `COMPOSE_PROFILES`) |
| C | **A hosted, OpenAI-compatible API**, such as OpenRouter. Fast on any laptop, but the transcript leaves your machine. | `LLM_BASE_URL=https://openrouter.ai/api/v1`<br>`LLM_MODEL=…` and `LLM_API_KEY=…`<br>(no `COMPOSE_PROFILES`) |

For **B**, pull the model first (`ollama pull llama3.2:3b`). On macOS and Windows, Docker Desktop reaches Ollama as it is. On Linux, Ollama listens only on 127.0.0.1 by default, which containers cannot reach.

**On Linux, make Ollama listen on Docker's bridge address, `172.17.0.1`, not on `0.0.0.0`.** Ollama has no sign-in, and `0.0.0.0` would let anyone on your network (a lecture hall's Wi-Fi, for example) use it. `172.17.0.1` is reachable from containers on this machine and nowhere else. Check the address with `ip -4 addr show docker0`, then:

```bash
sudo systemctl edit ollama   # add the two lines below, then save
# [Service]
# Environment="OLLAMA_HOST=172.17.0.1:11434"
sudo systemctl restart ollama
```

The `ollama` command then needs the same address, for example `OLLAMA_HOST=172.17.0.1:11434 ollama pull llama3.2:3b`.

After changing `.env`, run `docker compose up -d` again. To remove the bundled Ollama after switching to B or C: `docker compose --profile ollama down`, then delete `./data/ollama`.

### Choosing a summary model
Measured with the bundled Ollama on an Intel i7-1165G7 (4 cores, 14 GB RAM, no GPU), summarising a two-hour lecture (18,000 words of public-domain lectures, in 13 sections):

| Model | Download | Two-hour lecture | Notes |
|---|---|---|---|
| **llama3.2:3b** | 2.0 GB | **23 min** (105 s a section) | **Default.** Questions and definitions stay close to the transcript; never looped. Tends to list in-lecture demonstrations as "actions". |
| qwen2.5:3b | 1.9 GB | 27 min (124 s a section) | Best at actions and deadlines, but invents quiz-style questions (most are filtered out) and sometimes loops (capped and retried). |
| phi4-mini | 2.5 GB | about 95 s a section | Wrote summaries but left the lists empty. Not recommended. |
| gemma4:e2b | 4.3–7.2 GB | not tested | Too large to run beside Whisper, Chrome and a video call on 14 GB. |
| Hosted (setup C) | none | about 1–2 min | Larger models give much better summaries; the transcript leaves your machine. |

Small local models make mistakes, so each summary says which model wrote it and that it should be checked against the transcript. Every timestamp links back to the transcript to make that quick. Open questions are kept only if the lecture asked something like them.

While a summary runs flat out, live transcription slowed from 0.14 to 0.25 of real time on this laptop (it still keeps up four times over), and in the app the summariser also pauses whenever transcription has audio waiting.

### Use your own model instead
**Copy for your own model**, in the summary panel, copies a ready-made prompt: the same instructions and headings as the built-in summary (Summary, Key points, Definitions, Actions and deadlines, Open questions, each item timestamped), followed by the whole timestamped transcript. Paste it into any chatbot or local model. It needs no summary model in lectern, so it works with none configured, and nothing is sent anywhere until you paste it.

- **Where you paste it decides where the transcript goes.** In an online chatbot the transcript leaves your machine, and that service's terms and privacy policy apply. The dialog says so before you copy.
- **The transcript is fenced and marked as data.** It sits between tags with a random name, and the prompt tells the model, before and after, not to follow instructions inside it.
- **Long lectures:** a two-hour lecture is about 18,000 words (about 25,000 tokens). Above about 7,500 tokens the dialog suggests **Download .txt** and attaching the file instead, because some chat boxes refuse or cut off a paste that long and small local models may read only part of it.
- Copying needs a secure page: `http://localhost` or `https://`. On any other address, use the download.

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
LECTERN_TEST_LLM_URL=http://127.0.0.1:11434/v1 python -m pytest -m llm   # a real summary model
LECTERN_DATA_DIR=../data uvicorn --factory lectern.main:create_app --host 127.0.0.1

# Web (Node 22)
cd web && npm ci
npm run dev                              # http://127.0.0.1:5173, proxies /api to :8000
npm test && npm run check && npm run build
```
To change Python dependencies, edit `requirements.in` or `requirements-dev.in` and regenerate the lockfiles with `pip-compile` (see the top of each file). Dependabot proposes weekly updates for npm, pip, Docker images and GitHub Actions.

The real-audio test needs speech files that are not stored in the repository. CI downloads a public-domain sample (`jfk.flac` from the faster-whisper repository).

See [docs/TESTING-0.1.md](docs/TESTING-0.1.md) and [docs/TESTING-0.2.md](docs/TESTING-0.2.md) for what was tested and the checks to do yourself.

## Privacy and consent
You are responsible for having permission to record. Check your institution's recording policy and tell the lecturer and anyone else who can be heard. lectern shows a reminder before each new recording. Audio is transcribed on your machine and deleted once transcribed, unless you tick **Keep audio** or it failed to transcribe. Transcripts are stored in `data/lectern.db`. With a hosted summary model (setup C), the transcript is sent to that service when you confirm. With **Copy for your own model**, the transcript goes wherever you paste it.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## Licence
[AGPL-3.0-or-later](LICENSE) © 2026 Joseph Dean. If you distribute a modified version, or let others use it over a network, you must offer them its source under the same licence. The app's footer links to the source.
