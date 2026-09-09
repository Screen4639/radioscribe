# RadioScribe

Operational data classification, audit history, transcript revisions, UTC conventions, and retention/deletion behavior are documented in [DATA_GOVERNANCE.md](DATA_GOVERNANCE.md).

A self-hosted Windows/Linux application that orchestrates a P25/trunked radio
scanner pipeline -- decoding, recording, transcribing, logging, and alerting --
with zero manual steps after launch.

RadioScribe watches the recordings folder produced by
[SDRTrunk](https://github.com/DSheirer/sdrtrunk), transcribes every call
locally with [faster-whisper](https://github.com/SYSTRAN/faster-whisper),
writes a searchable timestamped log, and can push phone notifications on
important traffic -- all offline, with no cloud service or subscription.

## How it works

```
RTL-SDR --> SDRTrunk (decodes P25, writes one .mp3 per call) --> recordings/
                                                                     |
                                                          radioscribe.py (watches, transcribes)
                                                                     |
                                            +------------------------+------------------------+
                                            |                                                  |
                                   logs/YYYY-MM-DD.log                              data/radioscribe.db
                                   (plain-text transcript)                          (SQLite, powers the dashboard)
                                                                                              |
                                                                                        webapp.py
                                                                                   (live feed + history)
```

SDRTrunk is a third-party GUI application with no API. RadioScribe never
embeds or calls into it directly -- its only integration point is the
filesystem (the recordings folder) and, optionally, launching it as a
subprocess.

## Capture plugins

Which capture/decode tool's filename convention RadioScribe understands is a
plugin, selected via `capture.plugin` in `config.yaml`:

- **`sdrtrunk`** (default) -- fully implemented, verified against 645 real
  recordings from a live P25 system, including patched talkgroups, missing
  radio IDs, and SDRTrunk's filename-collision suffixes.
- **`dsd-fme`** -- not yet implemented. DSD-FME is a decoder, not a full app
  like SDRTrunk, so its output depends on whatever wrapper script does the
  per-call splitting; RadioScribe doesn't guess at that format without real
  sample filenames to verify against (see [plugins/dsdfme.py](plugins/dsdfme.py)).
  Selecting it fails fast at startup with a clear message rather than
  silently mis-parsing calls.

To add support for another tool, implement `CapturePlugin` in a new
`plugins/*.py` module (see [plugins/sdrtrunk.py](plugins/sdrtrunk.py) for the
pattern) and register it in [plugins/\_\_init\_\_.py](plugins/__init__.py).

## Requirements

- Python 3.10–3.13
- SDRTrunk already configured to decode your P25 system and record calls to a
  folder (see SDRTrunk's own docs for RTL-SDR + control-channel setup)
- No GPU required. `small.en` on `faster-whisper` with `int8` quantization runs
  fine on a modest CPU-only mini PC.

### Installing on a restricted/corporate network

`pip install -r requirements.txt` is the only setup step, and it only needs
three packages (`faster-whisper`, `PyYAML`, `Flask`). If you're behind a
TLS-inspecting proxy:

```
pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt
```

For development and release verification, install the pinned quality toolchain
and run the standard checks:

```bash
python -m pip install -e ".[dev]"
python -m pytest --cov
python -m ruff check .
python -m ruff format --check channels.py configedit.py logstore.py rsconfig.py
python -m mypy
python -m build
```

See [SUPPORT.md](SUPPORT.md) for the tested platform matrix and
[RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) before publishing a build.

The first run of `radioscribe.py` downloads the Whisper model weights (a few
hundred MB) from Hugging Face into `paths.whisper_model_dir`. If that download
is blocked by your proxy, download the model on an unrestricted machine and
copy the `whisper_model_dir` folder over -- after that, RadioScribe never
needs the internet again except for the notification/remote-access features
you explicitly enable.

## Setup

1. `pip install -r requirements.txt`
2. Copy [config.example.yaml](config.example.yaml) to `config.yaml` and edit it
   (`config.yaml` is gitignored, so your local paths/talkgroups/ntfy topic
   never get committed):
   - `paths.recordings_dir` -- point this at your capture tool's recording
     output folder
   - `capture.plugin` -- which capture tool's filenames to parse (`sdrtrunk`
     by default; see [Capture plugins](#capture-plugins))
   - `logging.talkgroups` -- map talkgroup IDs to friendly names
   - `notifications` -- configure an ntfy server/topic and match rules if you
     want phone push alerts
3. Run the transcription pipeline:
   ```
   python radioscribe.py
   ```
   Or, to process a folder of previously recorded audio instead of watching
   live, see [Batch mode](#batch-mode).
4. In a second terminal, run the web dashboard:
   ```
   python webapp.py
   ```
   Then open `http://localhost:8420` (or `http://<hostname>.local:8420` from
   your phone on the same network).

Both processes read the same `config.yaml` and share the SQLite database in
`paths.db_path`, so they can be started/stopped independently.

### Monitoring Groups (unreleased development feature)

The current development tree can organize explicitly allowed channels into
Monitoring Groups. Each channel independently controls audio retention and
transcription and may use Primary or Secondary queue priority. Once at least
one group is configured, unlisted calls are discarded; leaving the list empty
preserves the legacy behavior of recording and transcribing every recognized
call. The exact decision table, dashboard states, migration backup procedure,
and acceptance commands are frozen in
[PHASE_0_ACCEPTANCE.md](PHASE_0_ACCEPTANCE.md).

On Windows, double-clicking [RadioScribe.bat](RadioScribe.bat) does steps 3-4
for you (each in its own console window) and opens the dashboard in your
browser -- no terminal needed day to day. Run
`scripts\create_desktop_shortcut.ps1` once (PowerShell) to put a shortcut to
it on your Desktop. Safe to double-click again later even if RadioScribe is
already running -- it just prints a "already running" message instead of
starting a duplicate.

## Batch mode

Process a folder of previously recorded audio once and exit, instead of
watching live -- useful for catching up on a backlog after downtime, or for
transcribing an existing archive:

```
python radioscribe.py --batch                       # processes paths.recordings_dir
python radioscribe.py --batch --batch-dir D:\archive  # processes an arbitrary folder
```

Batch mode writes to the same daily logs and database as live mode, and
skips any file already recorded in the database (safe to re-run). It logs a
summary when done, e.g. `Batch complete: 42 file(s) found, 38 transcribed, 3
duplicate, 1 unrecognized`.

By default it still waits for each file's size to stabilize before reading
it, the same safety check live mode uses -- this matters if `--batch-dir`
happens to be a folder your capture tool might still be actively writing to
(e.g. the same folder as `paths.recordings_dir`). If you're certain the
folder is a genuinely static archive, skip that check with
`--no-stability-check` to speed up processing a large batch.

**The live watcher and a batch scan never run at the same time** -- both
would load a separate whisper model and compete for the same CPU cores.
Starting either one while the other is running fails fast with a clear
error, whether the conflicting process was started from the CLI, a script,
or the dashboard's Scan page below.

## Preferences page

Open `/preferences` in the web dashboard to edit `config.yaml` from the
browser (a targeted, comment-preserving edit via `ruamel.yaml` -- not a
full file rewrite) instead of touching the CLI. Covers paths, capture-tool
settings, Whisper model/device, logging (including a talkgroup-ID-to-name
list, with a button to pull matching names straight out of SDRTrunk's own
playlist/alias file), notifications, dashboard settings, feature toggles
(see below), accounts (see [Multi-user login](#multi-user-login--remote-access)),
and:

- **Scan historical audio** -- browse folders on the machine running
  `webapp.py`, then **Scan this folder** to run batch mode against it
  (spawned as a `radioscribe.py --batch` subprocess, so the dashboard
  itself never needs the transcription dependencies) or **Use as
  recordings/logs folder** to point the live watcher's config at it.
  Disabled while the live watcher is running, per the mutual-exclusion
  rule above.
- **Restart live watcher** -- stops the current live watcher and its
  capture tool, then relaunches both. Uses a full process-tree kill (not
  just the watcher itself) so a capture tool launched via a wrapper script
  (e.g. SDRTrunk's `.bat` launcher) doesn't survive orphaned and get
  double-launched by the fresh watcher.
- **Stop live watcher** -- stops both and leaves them stopped. Useful
  because `capture.auto_launch` + `capture.restart_on_exit: true` relaunches
  the capture tool a few seconds after *any* exit, including one you
  triggered yourself by closing it -- RadioScribe can't tell the difference.
  This is the only way to close SDRTrunk and have it actually stay closed
  without killing radioscribe.py from Task Manager.
- **Shut down system** -- offers "Stop everything" (dashboard, live watcher,
  and capture tool) or "Close dashboard, keep recording" (leaves the live
  watcher and capture tool running unattended with no web UI; if you later
  close the capture tool yourself while in that state, the live watcher
  stops itself instead of relaunching it forever with no dashboard left to
  stop it from).

Scan status survives a `webapp.py` restart (it's derived from a PID file on
disk, not in-memory state), so an in-progress scan isn't lost if the
dashboard crashes or gets redeployed mid-scan.

**Network exposure note:** like the rest of the dashboard, this is reachable
by anything on your LAN if `dashboard.host` is `0.0.0.0` (the default) --
fine on a trusted home network. See
[Multi-user login & remote access](#multi-user-login--remote-access) below
if you want this locked down or reachable beyond your LAN.

## Sessions

Open `/sessions` to switch between separate scanner setups without mixing
call history -- each session is a named profile with its own database,
recordings folder, and logs folder. A single-session install (the default)
never sees a picker; it's purely opt-in for when you actually want more than
one. Switching sessions requires the live watcher to be stopped first (same
mutual-exclusion rule as everywhere else), and rewrites `config.yaml`'s
`paths.*` to the chosen session -- there's no per-session database, just one
active set of paths at a time.

## Multi-user login & remote access

Off by default (`auth.enabled: false` in `config.yaml`) -- a LAN-only
single-user setup gets zero login friction. Turn it on from Preferences
(after creating at least one account there first, so you can't lock
yourself out) to require login on every page/route. Two roles:

- **viewer** -- can look at Live/History, nothing else.
- **editor** -- full access, including Preferences, editing transcripts/notes,
  session switching, and shutdown.

Passwords are hashed (`werkzeug.security`), sessions use a signed cookie
with `HttpOnly`/`SameSite=Lax` always set and `Secure` set automatically
when the request arrived over HTTPS (direct or via a reverse proxy setting
`X-Forwarded-Proto`), every mutating request needs a CSRF token, and failed
logins are rate-limited per IP.

**This app's own server (Werkzeug) is not meant to be directly exposed to
the internet**, login system or not. If you want to reach this dashboard
from outside your LAN, put one of these in front of it instead of forwarding
a port straight to it:

- **Tailscale or Cloudflare Tunnel** -- zero-config, no open inbound port on
  your router at all. Simplest option for personal/family use.
- **A reverse proxy with TLS** (e.g. [Caddy](https://caddyserver.com/), which
  provisions Let's Encrypt certs automatically from a one-line config) if you
  specifically want a public URL.

You can also create the first account from the command line, before ever
turning `auth.enabled` on: `python webapp.py --create-user yourname --role editor`.

## Map (dormant)

`features.map_enabled` shows a "location" link (opens OpenStreetMap) on any
call that has latitude/longitude set -- but nothing populates those columns
today. Checked this project's own real SDRTrunk logs directly (1,200 files)
and found no GPS/location data anywhere in them; this ships as scaffolding
(`location.py`'s `LocationPlugin` extension point, defaulting to a no-op)
for whenever a real source -- a GPS-equipped radio's location bursts, a USB
GPS puck on the machine running RadioScribe, etc. -- is wired up for your
setup.

## Editable transcripts & notes

`features.editing_enabled` (off by default) lets an editor account correct
a call's transcript and attach a free-form note, from the History page only
(not Live, since Live's feed re-renders on every poll and would wipe an
in-progress edit). Edits update the database/dashboard/PDF export; the
original daily `.txt` logs are left untouched as a record of what was
actually transcribed at the time. An "edited" badge marks any transcript
that's been changed from Whisper's original output.

## Running 24/7 (auto-start + crash recovery)

On Windows, run this once to register both processes as Scheduled Tasks that
start at login and restart automatically if they ever crash:

```
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
```

This registers "RadioScribe Pipeline" and "RadioScribe Dashboard" tasks, each
running a small supervisor script ([scripts/run_radioscribe.ps1](scripts/run_radioscribe.ps1),
[scripts/run_webapp.ps1](scripts/run_webapp.ps1)) that relaunches the process
if it ever exits, logging restarts to `logs/supervisor_*.log`. To start them
immediately instead of waiting for your next login:

```
Start-ScheduledTask -TaskName "RadioScribe Pipeline"
Start-ScheduledTask -TaskName "RadioScribe Dashboard"
```

To remove auto-start: `powershell -ExecutionPolicy Bypass -File scripts\uninstall_autostart.ps1`.

The capture tool itself isn't registered as a separate task -- if you set
`capture.auto_launch: true` and the right `executable` path in `config.yaml`,
`radioscribe.py` already launches and restarts it itself.

For the future Linux deployment, template systemd units are in
[scripts/radioscribe.service](scripts/radioscribe.service) and
[scripts/webapp.service](scripts/webapp.service) (edit `WorkingDirectory`/`User`
before installing).

Both `radioscribe.py` and `webapp.py` also write their own rotating
diagnostics log (`logs/radioscribe_app.log`, `logs/webapp_app.log`, capped at
5MB x 3 files) separate from the daily call-transcript logs, so failures are
visible even when running headlessly with no attached console.

## Web dashboard

- **Live feed** (`/`) -- scrolling transcript feed that polls for new calls
  every few seconds. Talkgroup headers and time formatting follow the same
  rules as the plain-text logs (a bare `HH:MM:SS` while the radio has been
  active in the last `logging.active_window_seconds`, otherwise a full
  date/time; a header reprints on talkgroup change or after
  `logging.header_silence_minutes` of silence). A sort toggle (newest-first
  or newest-last, persisted in the browser) and a "Clear view" button
  (display-only -- doesn't touch the database) are both available.
- **History** (`/history`) -- filter by date, talkgroup, or keyword, with
  pagination, and an "Export as PDF" button that applies the same filters.
  A "Clear all call history" button permanently deletes every logged call
  (database + daily text logs) after a confirmation prompt -- diagnostics/
  supervisor logs are never touched by it.
- A version badge in the sidebar checks this project's GitHub repo for
  updates on click (fails quietly if offline -- this app doesn't require
  internet access to run).
- Responsive layout with a dark/light theme based on system preference, and a
  PWA manifest/service worker so it can be "Added to Home Screen" on a phone
  as an app shortcut. (Only the static shell is cached for install purposes --
  transcripts always come from the network.)

## Log format

Each transcribed line in `logs/YYYY-MM-DD.log`:

- Shows only `HH:MM:SS` when it follows another call within the last
  `logging.active_window_seconds` (radio has been "active"); otherwise shows
  the full date and time.
- Prints a `--- Talkgroup Name ---` header only when the talkgroup changes
  from the previous call, or after `logging.header_silence_minutes` of
  silence.
- Uses the friendly name from `logging.talkgroups` when available, falling
  back to the raw talkgroup ID.
- Hides radio IDs unless `logging.show_radio_id: true`.
- Filters out known Whisper hallucinations on silence/noise
  (`logging.hallucination_phrases`) and produces no line at all for
  empty/no-speech transcriptions.

## Notifications

Set `notifications.enabled: true` and point `notifications.ntfy` at your
[ntfy](https://ntfy.sh) server/topic (self-hosted or ntfy.sh). Rules under
`notifications.rules` match on `all`, a specific `talkgroup` list, or
`keyword` substrings in the transcript.

## Upgrading from v1.x

v2.0.0 renames the `sdrtrunk:` config section to `capture:` and adds a
`plugin: sdrtrunk` key. A compatibility shim reads an old-style `sdrtrunk:`
section automatically (logging a warning) so an existing deployment won't
break on upgrade, but you should migrate `config.yaml` to the new section
name -- see [config.example.yaml](config.example.yaml).

## Roadmap

Implemented so far: transcription pipeline (hardened against per-file
transcription/DB/disk errors, an unreachable recordings folder at boot, and
crashes -- see [Running 24/7](#running-247-auto-start--crash-recovery)),
daily text logs, SQLite-backed web dashboard (live feed + history + PDF
export), ntfy notifications, optional capture-tool auto-launch with
restart-on-exit, Windows auto-start with crash-restart, a capture-tool
plugin architecture (see [Capture plugins](#capture-plugins)), batch mode
(see [Batch mode](#batch-mode)), named session profiles (see
[Sessions](#sessions)), optional multi-user login (see
[Multi-user login & remote access](#multi-user-login--remote-access)), and
editable transcripts/notes.

Not yet built (tracked here so scope is clear):

- **DSD-FME plugin** -- placeholder only (see [Capture plugins](#capture-plugins));
  needs real sample filenames from an actual DSD-FME setup to implement for real.
- **Capture-tool watchdog** -- the current auto-launch relaunches the capture
  tool when its process *exits*, but doesn't yet detect a hung-but-still-running
  process (e.g. SDRTrunk stalled on a dead control channel).
- **A real GPS data source** -- the `location.py` extension point and
  `features.map_enabled` display exist (see [Map (dormant)](#map-dormant)),
  but nothing produces coordinates yet; this project's own SDRTrunk logs
  don't carry any today.
- **Rdio Scanner integration** -- wire up SDRTrunk's streaming-to-Rdio-Scanner
  feature alongside this transcription pipeline so audio playback and text
  are both available from a phone.
- **Multi-talkgroup / multi-site support** -- switching between multiple
  SDRTrunk site configs, likely via config-swap-and-restart since SDRTrunk has
  no live control API.
- **Native audio recording/segmentation** -- a longer-term, undecided idea:
  RadioScribe doing its own capture/segmentation (per key-up or fixed
  duration) instead of depending on an external tool's file output at all.
  Licensing considerations may keep this a separate/pluggable component
  rather than built-in -- not decided yet.

## License

MIT -- see [LICENSE](LICENSE).
