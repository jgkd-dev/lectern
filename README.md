![lectern.](brand/og-image.png)

# lectern.

Self-hosted lecture notes. lectern listens to an online lecture (for example Microsoft Teams in the browser), transcribes it on your own machine, and turns the transcript into structured notes and a summary.

> **Status: planning.** No application code yet. See the [plan](docs/PLAN.md).

## Features (planned for v0.1)
- Capture a browser tab's audio, with your microphone optional
- Local speech-to-text with faster-whisper
- Live, timestamped transcript
- Notes and summary from a local (Ollama) or OpenAI-compatible model
- Export to Markdown

## Privacy and consent
You are responsible for having permission to record. Check your institution's recording policy and tell the lecturer and anyone else who can be heard. By default audio is deleted once transcribed. If you point the summariser at a hosted model, the transcript leaves your machine.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## Licence
[AGPL-3.0-or-later](LICENSE) © 2026 Joseph Dean. If you distribute a modified version, or let others use it over a network, you must offer them its source under the same licence.
