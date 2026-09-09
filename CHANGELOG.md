# Changelog

All notable changes to this project are documented here. Versioning follows
[Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`): breaking
config/log-format changes bump MAJOR, new features bump MINOR, fixes bump
PATCH.

## [Unreleased]

### Added

- Monitoring Groups with per-channel record/transcribe controls, an allow
  list, Primary/Secondary transcription priority with starvation protection,
  restart-safe queue state, and operator-visible channel status.
- Phase 0 acceptance coverage for legacy and configured behavior, migration
  backup/restore, atomic validated Preferences saves, Flask authentication,
  role and CSRF gates, and audio path containment. See
  [PHASE_0_ACCEPTANCE.md](PHASE_0_ACCEPTANCE.md).

## [2.8.0] - 2026-07-24

### Changed

- Scrubbed the personal Cloudflare Tunnel hostname and Windows username
  out of tracked launcher scripts and the changelog, since the repo is
  now public. Neither was a credential, but there was no reason to
  publish them.

## [2.7.0] - 2026-07-20

### Added

- Individual viewer accounts can now be granted access to the
  **Personnel** page from Preferences > Accounts, independent of role --
  no need to promote someone to editor just so they can look up who has
  which radio.
- A **"Let granted viewers link radios to people"** toggle in
  Preferences > Features: when on, a viewer granted Personnel access can
  assign/return/reassign radios themselves. Adding or removing a person
  or a radio from the roster always stays editor+ only, regardless of
  this toggle.
- Radios can now have an optional **team/asset number** (the sticker
  label on the physical radio) recorded alongside their real
  over-the-air radio ID, editable from the Personnel page.
- A search box on the Personnel page filters the roster and radio lists
  by name, radio ID, or team number as you type.
- A new **Person** filter on the History page narrows results to a
  specific person's transmissions.

## [2.6.0] - 2026-07-20

### Added

- A **sessions folder** setting on the Sessions page: pick a parent
  folder once via a visual folder-browser popup (the same one
  Preferences already used), and starting a new session then only
  needs a short leaf folder name -- no more typing or re-browsing a
  full path each time.
- Cloudflare Tunnel now auto-launches alongside the dashboard from
  both launchers, for remote access at your configured tunnel hostname.
  Guarded against starting a duplicate instance, since cloudflared has
  no such check of its own.
- iOS PWA polish: Apple home-screen metadata (status bar style,
  title, touch icon) on every page including login/register, plus
  bigger touch targets, no zoom-on-focus for text inputs, and a
  single-column Preferences layout on phones (under 700px width).

## [2.5.0] - 2026-07-18

### Added

- A third **admin** role, ranked above editor: admins can change any
  account's role between viewer, editor, and admin from Preferences.
  Editors keep every capability they already had; only role-changing
  itself is admin-only, and the system always refuses to demote the
  last remaining editor-or-admin account.
- Near-live audio playback on the Live page: an on/off toggle (each
  person's own browser remembers their choice, available at every role)
  auto-plays each call's recorded clip as it arrives. This isn't a true
  continuous stream -- the capture tool has no live audio pipe into
  RadioScribe, only finished per-call files -- so playback trails the
  same few seconds the transcript itself already does. Off by default;
  turn it on with the new `features.audio_output_enabled` setting.
- The "Shut down system" control moved out of Preferences and into the
  sidebar, so it's reachable from every page instead of requiring a
  trip to Preferences first.

## [2.4.1] - 2026-07-17

### Fixed

- Version History dialog appeared permanently open and unresponsive to
  close (X button, click-outside, Escape) on every page load. The dialog's
  overlay was correctly toggling its `hidden` state under the hood the
  whole time, but a CSS rule (`display: flex` on `.modal-overlay`, with no
  guard for the `hidden` attribute) overrode the browser's default
  hidden-means-invisible behavior, so it stayed visually displayed
  regardless. Also tied the service worker's cached-shell version to the
  app version, so a browser that already cached an older release picks up
  fixes like this one automatically instead of needing site data cleared
  by hand.

## [2.4.0] - 2026-07-17

### Added

- Preferences page replacing the old Scan page (comment-preserving
  ruamel.yaml edits): paths, capture, whisper, logging, talkgroups,
  notifications, dashboard, and debug settings all in one place.
- Persistent sidebar nav, PDF export on History (same filters as on-screen
  search), a two-choice Shutdown (stop everything vs. close dashboard but
  keep recording), hidden console windows by default, a Live feed sort
  toggle, a Whisper model dropdown fix (added large-v3-turbo), an SDRTrunk
  talkgroup-name importer, and a sidebar version-check badge.
- Named session profiles: own database/recordings/logs per session,
  switchable from a new Sessions page.
- Optional multi-user login (`auth.enabled`, off by default): viewer/editor
  roles, hashed passwords, CSRF protection, rate limiting, secure cookie
  flags, and self-service account registration (a public request-access
  form creates a disabled account that reveals nothing until an editor
  approves it -- checked before any password comparison so a pending
  account can't be used to test whether a password is correct).
- Login rate limiting is now per-device (a cookie each browser carries)
  with a looser per-IP backstop underneath, so one person's failed login
  attempts no longer lock out everyone sharing an office network
  connection, while brute-force protection against a single attacker is
  unchanged.
- Editable transcripts and per-call notes (History page, gated by role and
  a feature toggle), flowing through to PDF export.
- Personnel and radio-assignment tracking (new Personnel page): a roster of
  people and radios in three kinds (permanent / semi-permanent / pool),
  with the assigned person's name shown on Live/History in place of the
  raw radio ID for talkgroups tagged "ours." A reassignment takes effect
  immediately without restarting the live watcher, while past calls always
  keep showing whoever actually held the radio at the time -- never
  retroactively relabeled.
- Alerts can now go out on multiple channels at once: the existing ntfy
  push plus new Telegram and email (SMTP) options, configurable from
  Preferences. One channel failing (bad token, mail server down) never
  blocks the others.
- Dormant map scaffolding (nullable latitude/longitude columns, a
  Preferences toggle) for a future location data source -- inert today,
  since no GPS data exists in this project's own SDRTrunk logs yet.

## [2.3.0] - 2026-07-15

### Added

- Dashboard "Stop live watcher" button (Scan page): stops the live watcher
  and its capture tool and leaves them stopped, unlike Restart. Addresses
  `capture.restart_on_exit: true` relaunching SDRTrunk ~5s after you close
  it yourself -- RadioScribe can't distinguish an intentional close from a
  crash, so without this there was no way to close SDRTrunk and have it
  stay closed short of killing radioscribe.py from Task Manager.

## [2.2.0] - 2026-07-15

### Added

- Double-click launcher (`RadioScribe.bat`) for starting the pipeline and
  dashboard without opening a terminal, plus a one-time
  `scripts/create_desktop_shortcut.ps1` helper. Safe to double-click if
  already running -- radioscribe.py now refuses a second live-mode instance
  of itself (previously only live-vs-batch was guarded), so a repeat launch
  can't accidentally start a second capture-tool instance.
- Dashboard "Restart live watcher" button (Scan page): stops the current
  live watcher and its capture tool, then relaunches both. Uses `taskkill
  /F /T` on Windows to kill the *entire* process tree rooted at the
  watcher -- confirmed empirically that a plain kill of just the watcher (or
  just its immediate capture-tool child) leaves further descendants (e.g.
  SDRTrunk's actual java.exe, launched via a cmd.exe `.bat` wrapper) running
  orphaned, which would double-launch the capture tool on the next start.
- "Clear all call history" (History page): deletes every row from the calls
  database and every daily transcript log file, gated behind a confirmation
  dialog and a `confirm: true` request body. Diagnostics/supervisor logs are
  never touched (matched by filename pattern, not a blanket glob).

## [2.1.0] - 2026-07-15

### Added

- Dashboard Scan page (`/scan`): browse folders on the machine running
  `webapp.py`, trigger a batch scan against any folder without the CLI, and
  set a folder as the new `recordings_dir` (comment-preserving edit to
  `config.yaml`, takes effect on the next `radioscribe.py` restart -- no
  live hot-reload of the running watcher).
- True mutual exclusion between the live watcher and a batch scan, enforced
  in `radioscribe.py`'s `main()` itself (`pidlock.py`, PID files) so it
  holds regardless of whether a conflicting process was started from the
  CLI, a script, or the dashboard. Starting either while the other is
  running fails fast with a clear error instead of both processes competing
  for the same CPU cores.
- Scan status survives a `webapp.py` restart mid-scan (derived from a PID
  file on disk, not in-memory state) and can be cancelled from the
  dashboard.

### Fixed

- `os.kill(pid, 0)` does not reliably check a *different* process's
  liveness on Windows (confirmed empirically: raises `OSError` even for a
  genuinely alive PID) -- only self-checks worked, which would have made
  the mutual-exclusion feature above delete live PID files out from under
  running processes. `pidlock.py` uses `OpenProcess`/`GetExitCodeProcess`
  on Windows instead (with a plain `os.kill(pid, 0)` fallback on POSIX,
  where it does work correctly for arbitrary PIDs).

## [2.0.0] - 2026-07-15

### Added

- Capture-plugin architecture (`plugins/`): which capture/decode tool's
  filename convention is understood is now a plugin selected via
  `capture.plugin`, instead of being hardcoded to SDRTrunk. `SDRTrunkPlugin`
  moves the existing (real-world-verified) filename parsing over unchanged.
  `DSDFMEPlugin` ships as an explicit placeholder that fails fast at startup
  with a clear message rather than guessing at an unverified format.
- Batch mode (`--batch [--batch-dir PATH]`): process a folder of previously
  recorded audio once and exit, instead of watching live -- for catching up
  on a backlog after downtime or transcribing an existing archive. Writes to
  the same logs/database as live mode, skips already-processed files, and
  logs a summary. Still runs the file-stability safety check by default
  (`--no-stability-check` to opt out) since the batch folder may be the same
  one a capture tool is still actively writing to.

### Changed

- **Breaking**: the `sdrtrunk:` config section is renamed to `capture:` and
  gains a `plugin: sdrtrunk` key. A compatibility shim in `rsconfig.py`
  reads an old-style `sdrtrunk:` section automatically (with a warning) so
  an existing deployment doesn't crash-loop at boot on upgrade, but
  `config.yaml` should be migrated -- see README's "Upgrading from v1.x".
- `SDRTrunkLauncher` renamed to `ProcessLauncher` (it was already fully
  generic internally) and its log messages no longer name SDRTrunk
  specifically.

### Known limitations (tracked for future releases)

- DSD-FME plugin is a placeholder only -- needs real sample filenames to
  implement for real.
- No capture-tool hang detection (only exit/crash triggers a relaunch).
- No remote access (WireGuard / hotspot) yet.
- No Rdio Scanner audio-playback integration yet.
- No GPS tagging for mobile/vehicle deployments yet.
- Single-site only; no config-swap-and-restart for multi-site roaming yet.
- No native audio recording/segmentation (an undecided longer-term idea) --
  RadioScribe still depends entirely on an external capture tool's file
  output.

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
