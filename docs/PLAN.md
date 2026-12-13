# lectern. plan

## Goal
Sit in an online Teams lecture, press one button, and finish with a transcript, notes and a summary. Usable for uni, and a portfolio piece.

## How it works
```
Teams (browser tab) ─┐
                     ├─> web app ──15s audio chunks──> API ──> faster-whisper
microphone (opt.) ───┘      ^                           │
                            └──── live transcript ──────┤
                                                        ├─> SQLite
                             notes + summary <── LLM <──┘
```

| Part | Choice | Why |
|---|---|---|
| Web app | TypeScript, Svelte, Vite | Small and quick to build |
| Capture | `getDisplayMedia` (tab audio) + `getUserMedia` | No Teams bot, app registration or admin approval |
| API | Python, FastAPI | Python is already in the toolbox |
| Transcription | faster-whisper, int8 on CPU, `base.en` to start | Audio stays local |
| Notes | OpenAI-compatible endpoint: Ollama by default, OpenRouter optional | Swappable |
| Storage | SQLite | One file, easy backup |
| Run | Docker Compose on localhost | Browsers allow capture on localhost without TLS |

### Constraints
- Use Chrome or another Chromium browser. Join Teams **in the browser**, share that tab and tick "share tab audio". Firefox does not capture tab audio this way.
- `getDisplayMedia` must request video; drop the video track straight away.
- Restart `MediaRecorder` for each chunk. Timeslice chunks cannot be decoded on their own.
- CPU speed decides which Whisper model keeps up. Measure on the laptop.

## Notes pipeline
1. Every ~10 minutes, turn new transcript into bullet notes with timestamps.
2. At the end, merge them into: summary, key points, definitions, actions and deadlines, open questions.
3. Keep the raw transcript so notes can be regenerated. Treat transcript text as data, never as instructions.

## Milestones
| Version | Delivers | Done when |
|---|---|---|
| 0.1 listen | Capture, chunking, live transcript, saved sessions | A 10-minute video is transcribed while it plays |
| 0.2 notes | Notes, summary, Markdown export | One button gives readable notes |
| 0.3 organise | Modules, search, Typst export for `@local/uni` | Last week's definition is findable |
| 0.4 host | notes.jgkd.dev behind Caddy with Pocket ID | Sign-in required, source link in the footer |

Aim for 0.1 and 0.2 before the first lecture. Everything else waits.

## Before using it in a lecture
- [ ] Recording is allowed by uni policy, and the lecturer has been told
- [ ] Test run with a video: transcript keeps up, notes generate
- [ ] Laptop on power
- [ ] A fallback: type your own notes if capture fails

## Not doing yet
Teams bot, speaker identification, mobile app, multi-user.
