# RadioScribe v1.0.0

**Fully offline radio scanner transcription, from RTL-SDR to searchable text, with zero manual steps after launch.**

RadioScribe watches an [SDRTrunk](https://github.com/DSheirer/sdrtrunk)
recordings folder, transcribes every P25 call locally with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CPU-friendly,
no GPU needed), and writes a searchable, timestamped log -- with a live web
dashboard and phone push alerts on top. No cloud transcription, no
subscription, no data leaving the device.

## What's in this release

- **Transcription pipeline** -- turns every recorded call into clean,
  timestamped text within seconds, with talkgroup names, hallucination
  filtering, and silence-aware log formatting.
- **Web dashboard** -- a live scrolling feed and a searchable history page
  (by date, talkgroup, or keyword), responsive enough to run from a phone on
  the home network, installable as a PWA.
- **Notifications** -- push alerts via ntfy on keyword hits, specific
  talkgroups, or every call.
- **Built for real use, not a demo** -- validated against real SDRTrunk
  output, hardened against per-file failures, unreachable recording folders,
  and DB/log errors, with rotating diagnostics logs.
- **Runs itself** -- Windows auto-start via Scheduled Tasks, with automatic
  restart if any component crashes. Linux systemd templates included for
  the upcoming mini-PC deployment.

## Getting started

1. `pip install -r requirements.txt`
2. Copy `config.example.yaml` to `config.yaml` and point it at your SDRTrunk
   recordings folder.
3. `python radioscribe.py` and, in a second terminal, `python webapp.py`.
4. Open `http://localhost:8420`.

See [README.md](README.md) for full setup, and
[CHANGELOG.md](CHANGELOG.md) for what's implemented vs. still on the roadmap
(remote access, Rdio Scanner audio playback, GPS tagging, multi-site
support).
