"""RadioScribe: watches a capture-tool recordings folder, transcribes each
call with faster-whisper, and writes a searchable, human-readable log.

Run alongside webapp.py (which reads the same SQLite database) to get the
live web dashboard. Which capture tool's filename convention is understood
is selected via config.yaml's `capture.plugin` (see plugins/).
"""

import argparse
import logging
import logging.handlers
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from faster_whisper import WhisperModel

import location
import logstore
import notifier
import personnel
import pidlock
import plugins
import proclaunch
from plugins.base import CapturePlugin
from rsconfig import get_version, load_config

log = logging.getLogger("radioscribe")

POLL_INTERVAL_SECONDS = 2
FILE_STABLE_SECONDS = 2  # a file must not change size for this long before we read it


def is_hallucination(transcript: str, phrases: list) -> bool:
    lowered = transcript.strip().lower().strip(".! ")
    return any(lowered == phrase.lower() or phrase.lower() in lowered for phrase in phrases)


def transcribe(model: WhisperModel, audio_path: str, whisper_cfg: dict) -> str:
    segments, _info = model.transcribe(
        audio_path,
        beam_size=whisper_cfg.get("beam_size", 5),
        vad_filter=whisper_cfg.get("vad_filter", True),
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


def wait_for_stable_file(path: Path) -> bool:
    """Poll a file's size until it stops changing, so we don't read a call
    SDRTrunk is still writing. Returns False if the file vanished first."""
    last_size = -1
    stable_since = None
    while True:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return False

        if size != last_size:
            last_size = size
            stable_since = time.monotonic()
        elif time.monotonic() - stable_since >= FILE_STABLE_SECONDS:
            return True

        time.sleep(0.5)


class LogWriter:
    """Appends formatted lines to a daily transcript log, applying the same
    header/time-grouping rules the dashboard uses (see logstore.compute_display)."""

    def __init__(self, logs_dir: str, logging_cfg: dict, conn):
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.cfg = logging_cfg

        last = logstore.get_last_call(conn)
        self.last_epoch = last["epoch"] if last else None
        self.last_talkgroup = last["talkgroup_id"] if last else None

    def write(self, row: dict) -> None:
        prev = (
            {"epoch": self.last_epoch, "talkgroup_id": self.last_talkgroup}
            if self.last_epoch is not None
            else None
        )
        [display] = logstore.compute_display(
            [row],
            self.cfg["active_window_seconds"],
            self.cfg["header_silence_minutes"],
            prev_row=prev,
        )

        lines = []
        if display["show_header"]:
            lines.append("")
            lines.append(f"--- {row['talkgroup_name']} ---")

        radio_suffix = f"  [{row['radio_id']}]" if self.cfg.get("show_radio_id") and row["radio_id"] else ""
        lines.append(f"[{display['display_time']}] {row['transcript']}{radio_suffix}")

        log_file = self.logs_dir / f"{row['call_date']}.log"
        with log_file.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        self.last_epoch = row["epoch"]
        self.last_talkgroup = row["talkgroup_id"]


class ProcessLauncher:
    """Generic subprocess launcher/restart-on-exit for whatever capture tool
    config.yaml's `capture.executable` points at (SDRTrunk today; nothing
    here is SDRTrunk-specific)."""

    def __init__(self, cfg: dict, db_dir: Path, show_console: bool = False):
        self.cfg = cfg
        self.db_dir = db_dir
        self.show_console = show_console
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not self.cfg.get("auto_launch"):
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run_loop(self):
        while not self._stop.is_set():
            log.info("Launching capture tool: %s", self.cfg["executable"])
            try:
                proc = subprocess.Popen(
                    [self.cfg["executable"], *self.cfg.get("arguments", [])],
                    creationflags=proclaunch.creation_flags(self.show_console),
                )
                proc.wait()
                log.warning("Capture tool exited with code %s", proc.returncode)
            except OSError as exc:
                log.error("Failed to launch capture tool: %s", exc)

            if pidlock.has_no_restart_flag(self.db_dir):
                log.warning(
                    "Dashboard was shut down with 'keep recording' and the capture tool has now "
                    "exited -- stopping the whole live watcher instead of relaunching it."
                )
                os._exit(0)

            if not self.cfg.get("restart_on_exit") or self._stop.is_set():
                return
            time.sleep(self.cfg.get("restart_delay_seconds", 5))


def process_file(
    path: Path,
    model,
    conn,
    log_writer: LogWriter,
    cfg: dict,
    plugin: CapturePlugin,
    check_stability: bool = True,
    location_plugin: location.LocationPlugin | None = None,
    app_root: Path | None = None,
) -> str:
    """Transcribe and log one call. Returns a status string ("transcribed",
    "duplicate", "unrecognized", "empty", "hallucination", "error") -- used
    by run_batch() to report a summary; live mode just logs as it goes."""
    parsed = plugin.parse_filename(path.name)
    if parsed is None:
        log.warning("Skipping file with unrecognized name: %s", path.name)
        return "unrecognized"

    if check_stability and not wait_for_stable_file(path):
        return "error"

    try:
        transcript = transcribe(model, str(path), cfg["whisper"])
    except Exception:
        log.exception("Transcription failed for %s", path.name)
        return "error"

    if not transcript:
        return "empty"
    if is_hallucination(transcript, cfg["logging"]["hallucination_phrases"]):
        return "hallucination"

    talkgroup_id = parsed.talkgroup_id
    try:
        talkgroup_name = cfg["logging"]["talkgroups"].get(int(talkgroup_id), talkgroup_id) if talkgroup_id else "Unknown"
    except (TypeError, ValueError):
        talkgroup_name = talkgroup_id

    row = {
        "ts": parsed.ts.isoformat(),
        "epoch": parsed.ts.timestamp(),
        "call_date": parsed.ts.strftime("%Y-%m-%d"),
        "call_time": parsed.ts.strftime("%H:%M:%S"),
        "system_name": parsed.system_name,
        "talkgroup_id": talkgroup_id,
        "talkgroup_name": str(talkgroup_name),
        "radio_id": parsed.radio_id,
        "transcript": transcript,
        "audio_file": path.name,
    }

    coords = (location_plugin or location.NullLocationPlugin()).get_location(row)
    if coords:
        row["latitude"], row["longitude"] = coords

    if app_root and cfg.get("features", {}).get("personnel_enabled", False):
        # talkgroup_id is always a str (parsed straight from the filename);
        # team_talkgroups comes back from yaml as a list of ints -- coerce
        # to strings so the membership check below actually matches.
        team_talkgroup_ids = {str(t) for t in (cfg["logging"].get("team_talkgroups", []) or [])}
        # Fresh read every call, not cached in this long-lived cfg -- the
        # roster file is tiny, and this is what lets a radio reassignment
        # take effect on the very next call with no live-watcher restart.
        roster = personnel.load_roster(app_root)
        assigned_name = personnel.resolve_name(row["radio_id"], talkgroup_id, team_talkgroup_ids, roster)
        if assigned_name:
            row["assigned_name"] = assigned_name

    try:
        row_id = logstore.insert_call(conn, row)
    except sqlite3.Error:
        log.exception("Database write failed for %s -- call will be retried if the file reappears", path.name)
        return "error"
    if row_id is None:
        return "duplicate"  # already processed (e.g. reprocessed after a restart)

    log.info("[%s] %s: %s", row["call_time"], row["talkgroup_name"], transcript)

    try:
        log_writer.write(row)
    except OSError:
        log.exception("Failed to write daily text log for %s (call is still saved in the database)", path.name)

    try:
        notifier.maybe_notify(cfg["notifications"], row["talkgroup_name"], talkgroup_id, transcript)
    except Exception:
        log.exception("Notification dispatch failed for %s", path.name)

    return "transcribed"


def wait_for_recordings_dir(recordings_dir: Path, retry_seconds: int = 10) -> None:
    """Block until recordings_dir exists (or can be created). On a machine
    that auto-starts at boot, a removable drive or network share may not be
    mounted yet -- retry instead of crashing immediately."""
    warned = False
    while True:
        try:
            recordings_dir.mkdir(parents=True, exist_ok=True)
            return
        except OSError as exc:
            if not warned:
                log.warning(
                    "Recordings folder %s is not accessible yet (%s) -- retrying every %ss",
                    recordings_dir, exc, retry_seconds,
                )
                warned = True
            time.sleep(retry_seconds)


def load_whisper_model(cfg: dict) -> WhisperModel:
    log.info("Loading faster-whisper model '%s' (%s/%s)...",
              cfg["whisper"]["model"], cfg["whisper"]["device"], cfg["whisper"]["compute_type"])
    return WhisperModel(
        cfg["whisper"]["model"],
        device=cfg["whisper"]["device"],
        compute_type=cfg["whisper"]["compute_type"],
        download_root=cfg["paths"]["whisper_model_dir"],
    )


def watch_recordings(cfg: dict, plugin: CapturePlugin, app_root: Path | None = None) -> None:
    recordings_dir = Path(cfg["paths"]["recordings_dir"])
    wait_for_recordings_dir(recordings_dir)

    conn = logstore.connect(cfg["paths"]["db_path"])
    log_writer = LogWriter(cfg["paths"]["logs_dir"], cfg["logging"], conn)
    model = load_whisper_model(cfg)

    seen = logstore.known_audio_files(conn)
    log.info("Watching %s for new recordings (%s)...", recordings_dir, plugin.name)

    while True:
        try:
            current = {p.name: p for p in recordings_dir.glob(plugin.file_glob)}
        except OSError as exc:
            log.error("Could not list recordings folder: %s", exc)
            time.sleep(POLL_INTERVAL_SECONDS)
            continue

        for name, path in sorted(current.items()):
            if name in seen:
                continue
            seen.add(name)
            try:
                process_file(path, model, conn, log_writer, cfg, plugin, check_stability=True, app_root=app_root)
            except Exception:
                log.exception("Unexpected error processing %s -- continuing to watch for new calls", name)

        time.sleep(POLL_INTERVAL_SECONDS)


def run_batch(cfg: dict, plugin: CapturePlugin, batch_dir: Path, check_stability: bool, app_root: Path | None = None) -> None:
    """Process every not-yet-seen file in batch_dir once, then return (no
    infinite polling loop). Used for catching up on a backlog of previously
    recorded audio."""
    if not batch_dir.is_dir():
        log.error("Batch directory does not exist: %s", batch_dir)
        sys.exit(1)

    conn = logstore.connect(cfg["paths"]["db_path"])
    log_writer = LogWriter(cfg["paths"]["logs_dir"], cfg["logging"], conn)
    model = load_whisper_model(cfg)

    seen = logstore.known_audio_files(conn)
    files = sorted(p for p in batch_dir.glob(plugin.file_glob) if p.name not in seen)
    log.info("Batch mode: %d file(s) to process in %s (%s)", len(files), batch_dir, plugin.name)

    counts: dict[str, int] = {}
    for path in files:
        try:
            status = process_file(path, model, conn, log_writer, cfg, plugin, check_stability=check_stability, app_root=app_root)
        except Exception:
            log.exception("Unexpected error processing %s", path.name)
            status = "error"
        counts[status] = counts.get(status, 0) + 1

    summary = ", ".join(f"{n} {status}" for status, n in sorted(counts.items())) or "nothing to do"
    log.info("Batch complete: %d file(s) found, %s", len(files), summary)


def add_diagnostics_file_handler(logs_dir, filename: str = "radioscribe_app.log"):
    """A rotating diagnostics log (distinct from the daily call-transcript
    logs) so failures are visible even when running headlessly with no
    attached console -- including under pythonw.exe, where sys.stdout/stderr
    are literally None (not just redirected), so logging.basicConfig()'s
    console handler silently drops everything. Returns the handler, or None
    if it couldn't be attached (e.g. an unwritable fallback location) --
    callers should degrade gracefully, since this may run before config has
    even loaded successfully."""
    try:
        path = Path(logs_dir)
        path.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path / filename, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(handler)
        return handler
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description="RadioScribe transcription pipeline")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--version", action="version", version=f"RadioScribe {get_version()}")
    parser.add_argument(
        "--batch", action="store_true",
        help="Process a folder of previously recorded audio once, then exit, instead of watching live.",
    )
    parser.add_argument(
        "--batch-dir", default=None,
        help="Folder to process in --batch mode (default: paths.recordings_dir from config.yaml).",
    )
    parser.add_argument(
        "--no-stability-check", action="store_true",
        help="Skip waiting for each file's size to stabilize before reading it. Only safe if --batch-dir "
             "is a genuinely static archive, not a folder a capture tool might still be writing to.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Attach a fallback file handler before anything else can fail, so a
    # config-load failure is never silent -- with the console hidden
    # (pythonw.exe), the console-only basicConfig() handler above reaches no
    # one.
    fallback_logs_dir = Path(__file__).parent / "logs"
    bootstrap_handler = add_diagnostics_file_handler(fallback_logs_dir)
    log.info("RadioScribe %s starting up", get_version())

    try:
        cfg = load_config(args.config)
    except Exception:
        log.exception("Failed to load config from %s -- cannot continue", args.config)
        sys.exit(1)

    app_root = Path(args.config).resolve().parent

    real_logs_dir = Path(cfg["paths"]["logs_dir"])
    if bootstrap_handler is not None and real_logs_dir.resolve() != fallback_logs_dir.resolve():
        logging.getLogger().removeHandler(bootstrap_handler)
        bootstrap_handler.close()
        add_diagnostics_file_handler(real_logs_dir)
    elif bootstrap_handler is None:
        add_diagnostics_file_handler(real_logs_dir)

    try:
        plugin_cls = plugins.get_plugin(cfg["capture"]["plugin"])
    except ValueError:
        log.exception("Invalid capture.plugin in config")
        sys.exit(1)
    plugin = plugin_cls(cfg["capture"])
    if not plugin.implemented:
        log.error("capture.plugin '%s' is not implemented yet -- see plugins/%s.py", plugin.name, plugin.name.replace("-", ""))
        sys.exit(1)

    # The live watcher and a batch scan must never run at the same time --
    # both would load a separate whisper model and compete for the same CPU
    # cores. Enforced here (not just in whatever triggers a scan) so it holds
    # whether batch mode is started from the dashboard, the CLI, or a script.
    db_dir = Path(cfg["paths"]["db_path"]).parent
    live_pid_path = db_dir / "live.pid"
    batch_pid_path = db_dir / "batch.pid"

    if args.batch:
        running = pidlock.read_running_pid(live_pid_path)
        if running:
            log.error("The live watcher (PID %d) is running -- stop it before scanning; "
                      "only one can run at a time", running)
            sys.exit(1)
        running = pidlock.read_running_pid(batch_pid_path)
        if running:
            log.error("A batch scan (PID %d) is already running", running)
            sys.exit(1)

        batch_dir = Path(args.batch_dir) if args.batch_dir else Path(cfg["paths"]["recordings_dir"])
        pidlock.write_pid(batch_pid_path)
        try:
            run_batch(cfg, plugin, batch_dir, check_stability=not args.no_stability_check, app_root=app_root)
        finally:
            pidlock.remove_pid(batch_pid_path)
        sys.exit(0)

    running = pidlock.read_running_pid(batch_pid_path)
    if running:
        log.error("A batch scan (PID %d) is running -- wait for it to finish before "
                  "starting live watching; only one can run at a time", running)
        sys.exit(1)
    running = pidlock.read_running_pid(live_pid_path)
    if running:
        log.error("RadioScribe is already running (PID %d) -- not starting a second live watcher "
                  "(it would launch a second capture-tool instance too)", running)
        sys.exit(1)

    pidlock.clear_no_restart_flag(db_dir)  # a fresh start always resumes normal restart_on_exit behavior

    show_console = cfg.get("debug", {}).get("show_console", False)
    launcher = ProcessLauncher(cfg["capture"], db_dir, show_console=show_console)
    launcher.start()

    pidlock.write_pid(live_pid_path)
    try:
        watch_recordings(cfg, plugin, app_root=app_root)
    except KeyboardInterrupt:
        log.info("Shutting down.")
        launcher.stop()
        sys.exit(0)
    except Exception:
        log.exception("Fatal error -- exiting so the process supervisor can restart")
        launcher.stop()
        sys.exit(1)
    finally:
        pidlock.remove_pid(live_pid_path)


if __name__ == "__main__":
    main()
