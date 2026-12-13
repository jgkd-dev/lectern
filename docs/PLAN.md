# lectern. plan

## Goal
Transcribe an online lecture and summarise it. Press one button during the lecture and finish with a transcript and a summary.

## How it works
```
lecture (browser tab) ─┐
                       ├─> web app ──~15s audio chunks──> API ──> faster-whisper
microphone (opt.) ─────┘      ^                            │
                              └──── live transcript ───────┤
                                                           ├─> SQLite
                                     summary <── LLM <─────┘
```

| Part | Choice | Why |
|---|---|---|
| Web app | TypeScript, Svelte, Vite | Small and quick to build |
| Capture | `getDisplayMedia` (tab audio) + `getUserMedia` | No meeting bot, app registration or admin approval |
| API | Python, FastAPI | Simple, and faster-whisper is Python |
| Transcription | faster-whisper, int8 on CPU, `small.en` by default | Audio stays local |
| Summary | OpenAI-compatible endpoint: Ollama by default, any hosted provider optional | Swappable |
| Storage | SQLite | One file, easy backup |
| Run | Docker Compose on localhost | Browsers allow capture on localhost without TLS |

### Constraints
- Use Chrome or another Chromium browser. Join the lecture (for example Microsoft Teams) **in the browser**, share that tab and tick "share tab audio". Firefox does not capture tab audio this way.
- `getDisplayMedia` must request video; drop the video track straight away.
- Every chunk must decode on its own. 0.1 cuts raw PCM from an AudioWorklet into WAV files rather than using `MediaRecorder` timeslices, which cannot be decoded on their own.
- CPU speed decides which Whisper model keeps up. Measure on the machine you will use.

## Summary pipeline
1. Every ~10 minutes, summarise the new transcript into bullet points with timestamps.
2. At the end, merge them into: summary, key points, definitions, actions and deadlines, open questions.
3. Keep the raw transcript so the summary can be regenerated. Treat transcript text as data, never as instructions.

## Milestones
| Version | Delivers | Done when |
|---|---|---|
| 0.1 listen | Capture, chunking, live transcript, saved sessions | A 10-minute video is transcribed while it plays |
| 0.2 summarise | Summary of a lecture, Markdown export | One button gives a readable summary, exported as Markdown |
| 0.3 self-host | Sign-in through any OIDC provider, run on your own domain | Sign-in required, source link in the footer |

Everything else waits.

## Before using it in a lecture
- [ ] Recording is allowed by your institution's policy, and the lecturer has been told
- [ ] Test run with a video: transcript keeps up, summary generates
- [ ] Laptop on power
- [ ] A fallback: type your own notes if capture fails

## Later
- Optional webhook, off by default: when a summary is finished, send it to a URL the user sets.

## Not doing yet
Meeting bots, speaker identification, mobile app, multi-user.
