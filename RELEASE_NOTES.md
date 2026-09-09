# RadioScribe v2.8.0

These notes describe the released version recorded in `VERSION`. Monitoring
Groups and its queue/status UI are current unreleased development work; their
acceptance contract is documented in
[PHASE_0_ACCEPTANCE.md](PHASE_0_ACCEPTANCE.md), not claimed as part of v2.8.0.

**Fully offline radio scanner transcription, from RTL-SDR to searchable text, with zero manual steps after launch.**

RadioScribe watches a capture tool's recordings folder (SDRTrunk today, with
a plugin system for others later), transcribes every P25 call locally with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CPU-friendly,
no GPU needed), and writes a searchable, timestamped log -- with a live web
dashboard, phone push alerts, and operational controls on top. No cloud
transcription, no subscription, no data leaving the device.

## What's in this release

- **Transcription pipeline** -- turns every recorded call into clean,
  timestamped text within seconds, with talkgroup names, hallucination
  filtering, and silence-aware log formatting.
- **Capture-plugin architecture** -- which tool's filename convention gets
  parsed is a plugin (`capture.plugin` in config), not hardcoded. SDRTrunk
  ships fully verified against real recordings; the interface leaves room
  for other capture/decode tools later.
- **Batch mode** -- process a folder of previously recorded audio once and
  exit, for catching up on a backlog or transcribing an archive, from the
  CLI (`--batch --batch-dir PATH`) or the dashboard's Scan page.
- **Web dashboard** -- a live scrolling feed, a searchable history page (by
  date, talkgroup, or keyword), and a Scan page for browsing folders,
  triggering scans, and redirecting the live watcher to a new folder --
  responsive enough to run from a phone on the home network, installable
  as a PWA.
- **Operational controls** -- Restart and Stop buttons for the live watcher
  and its capture tool (a real fix for capture tools that relaunch
  themselves a few seconds after you close them), and a Clear History
  action for wiping logged calls when you want a clean slate.
- **Runs itself** -- Windows auto-start via Scheduled Tasks or a
  double-click `RadioScribe.bat` launcher, with automatic restart if any
  component crashes. Linux systemd templates included for the upcoming
  mini-PC deployment.
- **Notifications** -- push alerts via ntfy on keyword hits, specific
  talkgroups, or every call.
- **Built for real use, not a demo** -- validated against real SDRTrunk
  output and real process-management edge cases (see CHANGELOG for the
  specifics), hardened against per-file failures, unreachable recording
  folders, and DB/log errors, with rotating diagnostics logs.

## Getting started

1. `pip install -r requirements.txt`
2. Copy `config.example.yaml` to `config.yaml` and point `paths.recordings_dir`
   at your capture tool's recording output folder.
3. `python radioscribe.py` and, in a second terminal, `python webapp.py` --
   or on Windows, just double-click `RadioScribe.bat`.
4. Open `http://localhost:8420`.

See [README.md](README.md) for full setup, and
[CHANGELOG.md](CHANGELOG.md) for the version-by-version detail and what's
still on the roadmap (remote access, Rdio Scanner audio playback, GPS
tagging, multi-site support).
