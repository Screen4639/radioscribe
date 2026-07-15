# Changelog

All notable changes to this project are documented here. Versioning follows
[Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`): breaking
config/log-format changes bump MAJOR, new features bump MINOR, fixes bump
PATCH.

## [1.0.0] - 2026-07-15

Initial launch.

### Added

- Transcription pipeline (`radioscribe.py`): watches an SDRTrunk recordings
  folder, transcribes each call locally with `faster-whisper`, and writes
  searchable daily text logs with talkgroup-header and active/silent time
  grouping.
- Robust filename parsing for real-world SDRTrunk output, including patched
  talkgroups (`P58252`), patched-with-target (`P51723_[51730]`), calls with
  no resolved radio ID, and SDRTrunk's `_V2`/`_V3` collision-avoidance suffix.
- Whisper hallucination filtering and silent/empty-call suppression.
- SQLite-backed web dashboard (`webapp.py`): live polling transcript feed and
  a searchable/filterable history page (date, talkgroup, keyword), responsive
  layout with a PWA manifest/service worker for "Add to Home Screen".
- ntfy push notifications on keyword, talkgroup, or all-call match rules.
- Optional SDRTrunk auto-launch with restart-on-exit.
- Hardening for continuous operation: per-file crash isolation in the watch
  loop, startup retry for a not-yet-mounted recordings folder, DB/log/notify
  error containment, and rotating diagnostics logs separate from the
  call-transcript logs.
- Windows auto-start: Scheduled Task installer with supervisor scripts that
  restart the pipeline and dashboard on any exit. Linux systemd unit
  templates for the planned mini-PC deployment.
- `--version` flag on both entry points; version shown in the dashboard
  footer.

### Known limitations (tracked for future releases)

- No SDRTrunk hang detection (only exit/crash triggers a relaunch).
- No remote access (WireGuard / hotspot) yet.
- No Rdio Scanner audio-playback integration yet.
- No GPS tagging for mobile/vehicle deployments yet.
- Single-site only; no config-swap-and-restart for multi-site roaming yet.
