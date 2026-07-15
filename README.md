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
   - `paths.recordings_dir` -- point this at SDRTrunk's recording output folder
   - `logging.talkgroups` -- map talkgroup IDs to friendly names
   - `notifications` -- configure an ntfy server/topic and match rules if you
     want phone push alerts
3. Run the transcription pipeline:
   ```
   python radioscribe.py
   ```
4. In a second terminal, run the web dashboard:
   ```
   python webapp.py
   ```
   Then open `http://localhost:8420` (or `http://<hostname>.local:8420` from
   your phone on the same network).

Both processes read the same `config.yaml` and share the SQLite database in
`paths.db_path`, so they can be started/stopped independently.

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

SDRTrunk itself isn't registered as a separate task -- if you set
`sdrtrunk.auto_launch: true` and the right `executable` path in `config.yaml`,
`radioscribe.py` already launches and restarts SDRTrunk itself.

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
  pagination.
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

## Roadmap

Implemented so far: transcription pipeline (hardened against per-file
transcription/DB/disk errors, an unreachable recordings folder at boot, and
crashes -- see [Running 24/7](#running-247-auto-start--crash-recovery)),
daily text logs, SQLite-backed web dashboard (live feed + history), ntfy
notifications, optional SDRTrunk auto-launch with restart-on-exit, Windows
auto-start with crash-restart.

Not yet built (tracked here so scope is clear):

- **SDRTrunk watchdog** -- the current auto-launch relaunches SDRTrunk when
  the process *exits*, but doesn't yet detect a hung-but-still-running
  process (e.g. stalled on a dead control channel).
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

## License

MIT -- see [LICENSE](LICENSE).
