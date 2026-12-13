# Testing 0.1 listen

## Automated
| Suite | Command | Covers |
|---|---|---|
| API unit (27) | `cd api && python -m pytest` | Uploads (idempotent, size limits, nothing half-written), queue order, absolute timestamps, audio deleted after success, kept on failure or opt-in, retry, crash recovery, worker survives a model that fails to load, gap detection for skipped speech, PyAV decoding |
| API real audio (5) | `cd api && python -m pytest -m whisper` | Real faster-whisper on real speech, split into browser-style WAV chunks and sent through the API: every chunk done, timestamps ordered, text matches, audio deleted, faster than real time |
| Web unit (25) | `cd web && npm test` | Resampler (48 and 44.1 kHz), WAV encoder, chunker (cuts at quiet points, never loses a sample), IndexedDB outbox (survives reload, retries, sets aside refused chunks, promotes crash checkpoints), health rules |

Real-audio runs on 13 Dec 2026, i7-1165G7:
- 11 min 21 s of LibriVox recordings, small.en, 15 s chunks: 46/46 chunks, speed 0.141, every reading's opening sentence present.
- JFK sample (CI's test), tiny.en, 4 s chunks: 3/3 chunks.

## Tested by hand in a browser (Chromium, dev build)
The tab picker cannot be driven by automation, so a test hook (dev builds only) fed the app a real-speech `MediaStream` instead of a shared tab. Everything after that was real: worklet, chunker, IndexedDB, upload, Whisper, live transcript.
- About 2.5 minutes of speech transcribed live, 7–18 s behind.
- API stopped for 27 s during recording: red banner, audio kept in the browser, caught up by itself after restart.
- Page reloaded mid-recording: the transcript was intact, Resume continued the same session with a gap marker, and only about 2 s of audio was lost.
- Track `ended` (what "Stop sharing" fires): red banner, tab title `⚠ NOT CAPTURING`, last partial chunk kept and transcribed.
- Stop: final partial chunk flushed and transcribed; audio files deleted on the server.
- `docker compose up` from clean: both containers healthy, on 127.0.0.1 only; real speech uploaded through nginx and transcribed.

## Not tested: please check these yourself
1. **The real tab picker and "Also share tab audio"**, including that audio keeps flowing after lectern drops the video track.
2. **Teams in the browser**: real lecture audio, accents, technical words, and the CPU load of a video call alongside Whisper.
3. **Microphone** capture and mixing.
4. **A full-length lecture** (1–2 h) with the lectern tab in the background the whole time (Chrome throttles background tabs after 5 minutes), on battery and on mains power.
5. **A real browser crash** (only reloads were tested). Recovery uses the same path.
6. **The CI workflow on GitHub**: nothing has been pushed.

## Check before the lecture (about 20 minutes)
1. Run `docker compose up` and open <http://localhost:8080> in Chrome. The header should read `small.en · ready` (the first run downloads the model).
2. In another Chrome tab, play a ten-minute talk or lecture video.
3. In lectern: type a title, press **Start recording**, tick the reminder, choose the video's **tab**, tick **Also share tab audio**, then **Share**.
   - Expect a red bar at the top, a pulsing `REC` pill and timer, a moving level meter, and the tab title `● REC 00:00:05 · lectern.`.
   - If you see "No audio was shared", the box was not ticked.
4. Switch to the video tab and leave lectern in the background for at least 6 minutes. Glance at the lectern tab title: it should stay `● REC`.
5. Switch back. Lines should be there with timestamps, "behind live" under about 40 s, and the header speed (for example `0.15× rt`) under 0.5.
6. Reload lectern. Expect "Recording was interrupted". Press **Resume capture** and share the same tab again. The transcript continues, with a "no audio" marker for the pause.
7. Press Chrome's **Stop sharing** bar. Expect a red "Capture stopped" banner and the title `⚠ NOT CAPTURING`. Resume again.
8. Run `docker compose stop api` and wait 30 s. Expect a red "Can't reach the lectern server" banner while capture continues. Run `docker compose start api`: the backlog uploads and the transcript catches up.
9. Press **Stop recording**, then **Download .txt**, and check the file.
10. Optional: tick **Include my microphone** (use headphones) and check that your voice appears.
11. If you can, join any Teams meeting in Chrome and check that its tab offers **Also share tab audio**.

During the lecture: keep the laptop on power, and keep a notes app open as the fallback. If lectern says it is falling behind, set `WHISPER_MODEL=base.en` in `.env` and run `docker compose up -d`. This is safe mid-lecture: the browser holds audio while the API restarts.
