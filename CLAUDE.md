# Build instructions for coding agents

Read `docs/PLAN.md` and `brand/BRAND.md` first. Build one milestone at a time, starting with 0.1.

- Layout: `web/` (Svelte + TypeScript), `api/` (FastAPI), `docker-compose.yml`, `.env.example`.
- Show a clear red indicator while capturing, and a consent reminder before the first capture.
- Delete audio after transcription unless the user opts in to keep it.
- Never commit transcripts, audio, `.env` or keys.
- Bind to 127.0.0.1 by default. There is no auth before 0.4.
- Link to the source code in the app footer (AGPL section 13).
- Add tests and a CI workflow with each milestone; update README status and CHANGELOG.
