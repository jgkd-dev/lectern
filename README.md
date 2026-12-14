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
- Takes a vocabulary of module terms, lets you change the Whisper model without stopping, and can re-transcribe kept audio with a more accurate model while keeping the original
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

Word scores are rough (clear read speech, so all models score high).

**On accented English.** 30 minutes of conversational speech in 10 accents (169 clips from the [Edinburgh International Accents of English Corpus](https://groups.inf.ed.ac.uk/edacc/), CC BY-SA 4.0; not stored here), through lectern's own pipeline on the same laptop. Word error rate counts words wrong, missing or extra against the corpus's own transcript, so lower is better. Conversation with ums and overlaps is harder than a lecture, so the rates are higher than you'll see in class.

| Model | Word error rate | Speed | Worst accents (error rate) |
|---|---|---|---|
| **small.en** | 21.3% | **0.22** | Vietnamese 40%, Kenyan 32%, Spanish 29% |
| medium.en | 20.2% | 0.55 | Vietnamese 38%, Kenyan 34%, Spanish 29% |
| large-v3-turbo | **19.7%** | 0.73 | Vietnamese 37%, Kenyan 31%, Spanish 27% |

The bigger models make about 5–8% fewer mistakes, at 2.5–3.3 times the CPU. That keeps up on an idle laptop but not reliably beside a video call, so **small.en stays the default for live lectures**. Use medium.en or large-v3-turbo to [re-transcribe](#transcription-accuracy) a lecture afterwards, when speed doesn't matter. Re-run the comparison with `api/scripts/bench_whisper.py`.

**Change the model in the app** (header, *change model*). The new model is downloaded and loaded completely first, and transcription carries on with the current one until it takes over between two chunks, so nothing is lost mid-lecture. The choice is remembered in `data/whisper_model.txt`, and wins over `WHISPER_MODEL` in `.env`; delete the file to go back to `.env`. If the app says it is falling behind, choose base.en.

## Transcription accuracy
- **Vocabulary.** Before recording, or during it, list the module's terms (names, jargon), separated by commas: *Vigenère cipher, Kasiski examination*. Whisper is given them as hints (faster-whisper `hotwords`) and spells them right more often. Whisper can copy a hint list into the transcript on quiet audio; a line that is only the listed terms is dropped, while sentences that use them are kept. In testing, the list never leaked into noise or speech. The vocabulary helps summaries too: the summary model is told the right spellings, and a term Whisper misheard ("Virginia cipher" for *Vigenère cipher*) is respelled in the text it reads; the stored transcript isn't changed. You can add terms after recording and summarise again.
- **Re-transcribe later.** Tick **Keep audio** before recording (about 115 MB an hour, in `data/audio`). Afterwards, choose **Re-transcribe** with a more accurate model. The result is a separate version you can view, download and export; the original transcript is never changed. It runs only while nothing live is waiting, resumes after a restart, and downloads the model first if needed.
- **No "Thank you." over silence.** Whisper tends to write "Thank you." or "Thanks for watching!" over silence and noise. lectern doesn't send audio without speech to Whisper, and drops those phrases where little speech was heard or Whisper was unsure; a real, clearly spoken "thank you" is kept. On 45 s of room noise, hum and near-silence, plain faster-whisper wrote such phrases up to 6 times; lectern wrote nothing, with every model.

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
Measured with Ollama on an Intel i7-1165G7 (4 cores, 14 GB RAM, no GPU) on a made-up two-hour lecture (18,000 words, 13 sections; `api/tests/fake_lecture.py`). It contains what trips small models up: a deadline said in passing, in-class exercises, student introductions, everyday words beside subject terms, questions answered at once beside open ones, and a prompt injection. "Problems" counts missed or wrong actions, questions, topics, personal details, off-subject definitions and timestamps more than 30 s out. Run it yourself with `api/scripts/bench_summary.py`.

| Model | Download | Two-hour lecture | Problems | Notes |
|---|---|---|---|---|
| **llama3.2:3b** | 2.0 GB | **31 min** | **0** (16 before the checks in code) | **Default.** Every deadline, both open questions, subject terms only |
| qwen2.5:3b | 1.9 GB | 30 min | 2 | Missed both open questions. Loops on repetitive speech; the loop is now cut short and kept, where it used to fail the summary |
| gemma3:4b | 3.3 GB | 40 min | 2 | Missed both open questions; slower and larger |
| phi4-mini | 2.5 GB | about 95 s a section | not scored | Wrote summaries but left the lists empty in earlier tests. Not recommended |
| Hosted (setup C) | none | about 1–2 min | not scored | Larger models give much better summaries; the transcript leaves your machine |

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
