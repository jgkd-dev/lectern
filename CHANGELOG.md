# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]
### Changed
- Scope: lectern transcribes and summarises lectures. Milestones are now 0.1 listen, 0.2 summarise (with Markdown export) and 0.3 self-host (sign-in through any OIDC provider). Module organisation and search are no longer planned.
- Plan: added an optional, off-by-default webhook for finished summaries under "Later"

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
