# RadioScribe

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

- Python 3.10+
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

## Scan page (dashboard folder browser)

Open `/scan` in the web dashboard to browse folders on the machine running
`webapp.py` and, without touching the CLI:

- **Scan this folder** -- runs batch mode against the folder you're
  browsing (spawned as a `radioscribe.py --batch` subprocess, so the
  dashboard itself never needs the transcription dependencies). Disabled
  while the live watcher is running, per the mutual-exclusion rule above.
- **Set as live folder** -- updates `config.yaml`'s `recordings_dir` to the
  folder you're browsing (a targeted edit that leaves the rest of the file,
  including comments, untouched). Takes effect the next time you restart
  `radioscribe.py` -- there's no live hot-reload of the running watcher.
- A **Cancel** button appears while a scan is running.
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

Scan status survives a `webapp.py` restart (it's derived from a PID file on
disk, not in-memory state), so an in-progress scan isn't lost if the
dashboard crashes or gets redeployed mid-scan.

**Network exposure note:** like the rest of the dashboard, this is reachable
by anything on your LAN if `dashboard.host` is `0.0.0.0` (the default). The
Scan page adds filesystem browsing and a subprocess-launch trigger on top of
the existing read-only views -- fine on a trusted home network, but worth
knowing before exposing this dashboard beyond it (see also
[Remote access](#roadmap) in the roadmap, still unbuilt).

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
  `logging.header_silence_minutes` of silence).
- **History** (`/history`) -- filter by date, talkgroup, or keyword, with
  pagination. A "Clear all call history" button permanently deletes every
  logged call (database + daily text logs) after a confirmation prompt --
  diagnostics/supervisor logs are never touched by it.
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
daily text logs, SQLite-backed web dashboard (live feed + history), ntfy
notifications, optional capture-tool auto-launch with restart-on-exit,
Windows auto-start with crash-restart, a capture-tool plugin architecture
(see [Capture plugins](#capture-plugins)), and batch mode (see
[Batch mode](#batch-mode)).

Not yet built (tracked here so scope is clear):

- **DSD-FME plugin** -- placeholder only (see [Capture plugins](#capture-plugins));
  needs real sample filenames from an actual DSD-FME setup to implement for real.
- **Capture-tool watchdog** -- the current auto-launch relaunches the capture
  tool when its process *exits*, but doesn't yet detect a hung-but-still-running
  process (e.g. SDRTrunk stalled on a dead control channel).
- **Remote access** -- reachable from outside the home network via
  self-hosted WireGuard, and via the device's own WiFi hotspot when mobile.
- **Rdio Scanner integration** -- wire up SDRTrunk's streaming-to-Rdio-Scanner
  feature alongside this transcription pipeline so audio playback and text
  are both available from a phone.
- **GPS tagging** -- tag each logged call with location from a USB GPS puck,
  for mobile/vehicle deployments.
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
