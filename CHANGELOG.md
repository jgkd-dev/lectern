# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]
### Added
- **Copy for your own model**: copies the summary prompt (the built-in summary's instructions and headings) and the fenced, timestamped transcript, to paste into any chatbot or local model. Works with no summary model configured, warns that the transcript leaves the machine if pasted into an online service, and offers a `.txt` download for transcripts too long to paste
- CodeQL code scanning (advanced setup) for GitHub Actions, JavaScript/TypeScript and Python, on pushes, pull requests and weekly
- `api/scripts/bench_summary.py` and a made-up two-hour lecture (`api/tests/fake_lecture.py`) to score summaries and compare models without using a real lecture
- **Vocabulary** for each lecture: module terms (names, jargon) are given to Whisper as hotwords so it spells them right; editable mid-lecture. If Whisper copies the list into the transcript, that text is dropped
- **Re-transcribe** a lecture whose audio was kept with a more accurate model (medium.en, large-v3-turbo). The result is a separate version you can view, download and export; the original transcript is never changed. Live transcription always goes first, and the model is downloaded in the background first
- **Change the Whisper model in the app.** The new model is downloaded and loaded completely before it takes over between two chunks, so transcription never stops mid-lecture; the choice is remembered (`data/whisper_model.txt`)
- `api/scripts/bench_whisper.py` compares Whisper models on accented speech (word error rate and speed) through lectern's own pipeline
### Changed
- Summaries check the model's work in code (`api/lectern/checks.py`): deadlines said in passing are always listed with their due date; in-class exercises and work already handed in are not actions; introductions are hidden from the model, so no one's personal details reach a summary; only subject terms the lecturer defined are kept; questions answered straight away are dropped; every section keeps a key point, and named methods the lecturer defined are added to the key points if missing. The prompts say the same, including for **Copy for your own model**
### Fixed
- Summary actions: a vague date made more precise than it was said, "maybe" read as the month May, an in-class exercise given a due time in minutes, a student's question taken as the deadline when the answer gave another one, "not before …" losing its "not", and the lecturer's own tasks listed as the students'. Every day, date and time in a due date must now be said on its line, and not as "not …"; the answer to a question about work can set the deadline
- Introductions reached the key points when they were phrased in ways the detector didn't know; key points and summary sentences about introductions are now dropped too
- A term Whisper misheard ("Virginia" for "Vigenère") stayed misheard in the summary. With the term in the lecture's vocabulary, the summary model is given the right spelling and the misheard word is respelled in the text it reads (the stored transcript is unchanged). Vocabulary can be added after recording; summarise again to use it
- Cached summary sections kept the output of the checks they were made with. The cache now holds the model's reply for the exact prompt and is checked again on every use, so improved checks apply to it and a new prompt or vocabulary asks the model again
- Silence and background noise came out as "Thank you." (or "Thanks for watching!"). Audio with no speech is no longer sent to Whisper, and those stock phrases are dropped where little speech was heard, Whisper was unsure, or the phrase repeats itself; a clearly spoken "thank you" is kept
- Summary timestamps could point at a nearby line rather than the one an item came from
- Summaries failed with `TypeError: 'NoneType' object is not iterable`, and the model was not downloaded, when an endpoint's model list returned `"data": null` (as Ollama does with no models installed)

## [0.2.0] - 2026-12-14
### Added
- Summaries: one button summarises a lecture into an overview, key points, definitions, actions and deadlines, and open questions, each timestamped and linked to the transcript
- Long transcripts are summarised in sections of about ten minutes, then merged; a two-hour lecture was tested end to end
- Any OpenAI-compatible endpoint, set in `.env`: a bundled Ollama (Compose profile `ollama`), your own Ollama, or a hosted API such as OpenRouter
- The summary model is downloaded automatically on first start when the endpoint is Ollama
- Markdown export of the summary and transcript, with transcript and model text escaped
- Hosted endpoints need confirmation: the UI names the endpoint before a transcript is sent, and the API refuses without it
- Summaries never touch the transcript; a failed summary keeps its error, and **Retry** reuses the sections already done
- Transcript text is fenced with a random marker and treated as data; replies are parsed as JSON and timestamps checked against the transcript
- Live transcription comes first: the summariser waits while audio is queued, and the bundled Ollama runs with a quarter CPU share
- Checks on the model's output: open questions are kept only if the lecture asked something like them, text copied from the reply template is dropped, and key points are topped up so a long lecture stays covered
- Bundled Ollama is optional (Compose profile `ollama`, on in `.env.example`); `host.docker.internal` reaches your own Ollama, and the error message says which fix applies when the model cannot be reached
- Default summary model `llama3.2:3b`, chosen by benchmark on a two-hour lecture (README)
- Tests: summariser with a fake model (including a two-hour transcript, failures, retries and injection), and a real model in CI

### Fixed
- Cap model replies at 800 tokens: a small model looping on its own output could otherwise run for up to 15 minutes
- A "Recording was interrupted" banner stayed for a session that no longer exists on the server
- Markdown export escapes only what changes Markdown (titles no longer show `\(` and `\)`)

## [0.1.1] - 2026-12-13
### Changed
- Scope: lectern transcribes and summarises lectures. Milestones are now 0.1 listen, 0.2 summarise (with Markdown export) and 0.3 self-host (sign-in through any OIDC provider). Module organisation and search are no longer planned.
- Plan: added an optional, off-by-default webhook for finished summaries under "Later"
- Security: the API refuses unknown Host headers (DNS rebinding) and cross-site writes (Origin and Sec-Fetch-Site), sends `nosniff`, and disables its API docs pages
- Security: uploads must be WAV (other formats never reach the decoder); chunk numbers and times are bounded
- Security: nginx sends a Content-Security-Policy, `frame-ancestors 'none'` and other headers; the API port is no longer published
- Containers run as non-root users with a read-only root filesystem, no capabilities and `no-new-privileges`; base images pinned by digest
- Python dependencies hash-locked with pip-compile; npm versions pinned exactly; GitHub Actions pinned to commit SHAs with `persist-credentials: false`; CI test audio pinned and checksummed
- Dependabot weekly for npm, pip, Docker, Docker Compose and GitHub Actions
- `.claude/` is ignored

### Fixed
- Outbox: a Retry pressed just before the backoff started was ignored, and the last error could show briefly after a successful upload

## [0.1.0] - 2026-12-13
### Added
- Capture a Chrome tab's audio with `getDisplayMedia`, with the microphone optional, through an AudioWorklet: gap-free 16 kHz chunks of 12–17 s, cut at quiet points
- Local transcription with faster-whisper (int8, CPU); `small.en` by default, chosen by benchmark
- Live, timestamped transcript; sessions list; `.txt` download
- Durable browser outbox (IndexedDB) with 2 s checkpoints of the chunk in progress, so a reload or crash loses at most about 2 s of audio; resume capture into the same session
- Idempotent chunk uploads, SQLite storage (WAL, synchronous writes) and crash recovery for interrupted chunks
- Health indicators in the page and the tab title: capture stopped or stalled, silence, server unreachable, model loading or failed, uploads failing, falling behind, failed chunks
- Recovery of speech that Whisper skips (compares output with voice-activity detection and transcribes missed parts again)
- Failed chunks keep their audio and can be retried; other audio is deleted after transcription unless kept by choice
- Consent reminder before each new recording; red recording indicator
- `docker compose up` (bound to 127.0.0.1), `.env.example`, CI for API, web and Compose build
- Tests: API unit tests, web unit tests, and chunked transcription of real speech with the real model

### Fixed
- Pin PyAV to 18.1.1: PyAV 19 breaks faster-whisper 1.2.1's audio decoding
