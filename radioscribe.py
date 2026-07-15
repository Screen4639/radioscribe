"""RadioScribe: watches an SDRTrunk recordings folder, transcribes each call
with faster-whisper, and writes a searchable, human-readable log.

Run alongside webapp.py (which reads the same SQLite database) to get the
live web dashboard.
"""

import argparse
import logging
import logging.handlers
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from faster_whisper import WhisperModel

import logstore
import notifier
from rsconfig import get_version, load_config

log = logging.getLogger("radioscribe")

# SDRTrunk's default per-call filename, e.g.:
#   20260713_213027Ohio_MARCS-IP_Statewide_TO_52730_FROM_9257928.mp3
# Patched talkgroups get a "P" prefix and may carry a bracketed patched-to id
# (TO_P51723_[51730]), the FROM radio id is sometimes absent, and SDRTrunk
# appends _V2/_V3 to avoid filename collisions -- all seen in real recordings.
FILENAME_PREFIX_RE = re.compile(r"^(?P<date>\d{8})_(?P<time>\d{6})")
TALKGROUP_TAIL_RE = re.compile(
    r"^P?(?P<talkgroup>\d+)(?:_\[(?P<patch_target>\d+)\])?"
    r"(?:_FROM_(?P<radio>\d+))?(?:_V\d+)?$",
    re.IGNORECASE,
)

POLL_INTERVAL_SECONDS = 2
FILE_STABLE_SECONDS = 2  # a file must not change size for this long before we read it


def parse_filename(name: str) -> dict | None:
    if not name.lower().endswith(".mp3"):
        return None
    body = name[:-4]

    prefix_match = FILENAME_PREFIX_RE.match(body)
    if not prefix_match:
        return None
    rest = body[prefix_match.end():]

    to_idx = rest.rfind("_TO_")
    if to_idx == -1:
        return None
    system = rest[:to_idx].strip("_") or None
    tail = rest[to_idx + len("_TO_"):]

    tail_match = TALKGROUP_TAIL_RE.match(tail)
    if not tail_match:
        return None

    ts = datetime.strptime(prefix_match.group("date") + prefix_match.group("time"), "%Y%m%d%H%M%S")
    # Prefer the bracketed "patched to" id -- it's the talkgroup a user is
    # likely to have actually named, since patch ids are often ephemeral.
    talkgroup_id = tail_match.group("patch_target") or tail_match.group("talkgroup")

    return {
        "ts": ts,
        "system_name": system,
        "talkgroup_id": talkgroup_id,
        "radio_id": tail_match.group("radio"),
    }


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


class SDRTrunkLauncher:
    def __init__(self, cfg: dict):
        self.cfg = cfg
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
            log.info("Launching SDRTrunk: %s", self.cfg["executable"])
            try:
                proc = subprocess.Popen([self.cfg["executable"], *self.cfg.get("arguments", [])])
                proc.wait()
                log.warning("SDRTrunk exited with code %s", proc.returncode)
            except OSError as exc:
                log.error("Failed to launch SDRTrunk: %s", exc)

            if not self.cfg.get("restart_on_exit") or self._stop.is_set():
                return
            time.sleep(self.cfg.get("restart_delay_seconds", 5))


def process_file(path: Path, model, conn, log_writer: LogWriter, cfg: dict) -> None:
    parsed = parse_filename(path.name)
    if parsed is None:
        log.warning("Skipping file with unrecognized name: %s", path.name)
        return

    if not wait_for_stable_file(path):
        return

    try:
        transcript = transcribe(model, str(path), cfg["whisper"])
    except Exception:
        log.exception("Transcription failed for %s", path.name)
        return

    if not transcript:
        return
    if is_hallucination(transcript, cfg["logging"]["hallucination_phrases"]):
        return

    talkgroup_id = parsed["talkgroup_id"]
    try:
        talkgroup_name = cfg["logging"]["talkgroups"].get(int(talkgroup_id), talkgroup_id) if talkgroup_id else "Unknown"
    except (TypeError, ValueError):
        talkgroup_name = talkgroup_id

    row = {
        "ts": parsed["ts"].isoformat(),
        "epoch": parsed["ts"].timestamp(),
        "call_date": parsed["ts"].strftime("%Y-%m-%d"),
        "call_time": parsed["ts"].strftime("%H:%M:%S"),
        "system_name": parsed["system_name"],
        "talkgroup_id": talkgroup_id,
        "talkgroup_name": str(talkgroup_name),
        "radio_id": parsed["radio_id"],
        "transcript": transcript,
        "audio_file": path.name,
    }

    try:
        row_id = logstore.insert_call(conn, row)
    except sqlite3.Error:
        log.exception("Database write failed for %s -- call will be retried if the file reappears", path.name)
        return
    if row_id is None:
        return  # already processed (e.g. reprocessed after a restart)

    log.info("[%s] %s: %s", row["call_time"], row["talkgroup_name"], transcript)

    try:
        log_writer.write(row)
    except OSError:
        log.exception("Failed to write daily text log for %s (call is still saved in the database)", path.name)

    try:
        notifier.maybe_notify(cfg["notifications"], row["talkgroup_name"], talkgroup_id, transcript)
    except Exception:
        log.exception("Notification dispatch failed for %s", path.name)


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


def watch_recordings(cfg: dict) -> None:
    recordings_dir = Path(cfg["paths"]["recordings_dir"])
    wait_for_recordings_dir(recordings_dir)

    conn = logstore.connect(cfg["paths"]["db_path"])
    log_writer = LogWriter(cfg["paths"]["logs_dir"], cfg["logging"], conn)

    log.info("Loading faster-whisper model '%s' (%s/%s)...",
              cfg["whisper"]["model"], cfg["whisper"]["device"], cfg["whisper"]["compute_type"])
    model = WhisperModel(
        cfg["whisper"]["model"],
        device=cfg["whisper"]["device"],
        compute_type=cfg["whisper"]["compute_type"],
        download_root=cfg["paths"]["whisper_model_dir"],
    )

    seen = logstore.known_audio_files(conn)
    log.info("Watching %s for new recordings...", recordings_dir)

    while True:
        try:
            current = {p.name: p for p in recordings_dir.glob("*.mp3")}
        except OSError as exc:
            log.error("Could not list recordings folder: %s", exc)
            time.sleep(POLL_INTERVAL_SECONDS)
            continue

        for name, path in sorted(current.items()):
            if name in seen:
                continue
            seen.add(name)
            try:
                process_file(path, model, conn, log_writer, cfg)
            except Exception:
                log.exception("Unexpected error processing %s -- continuing to watch for new calls", name)

        time.sleep(POLL_INTERVAL_SECONDS)


def add_diagnostics_file_handler(logs_dir: str) -> None:
    """A rotating diagnostics log (distinct from the daily call-transcript
    logs) so failures are visible even when running headlessly at boot with
    no attached console."""
    path = Path(logs_dir)
    path.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        path / "radioscribe_app.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)


def main():
    parser = argparse.ArgumentParser(description="RadioScribe transcription pipeline")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--version", action="version", version=f"RadioScribe {get_version()}")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("RadioScribe %s starting up", get_version())

    try:
        cfg = load_config(args.config)
    except Exception:
        log.exception("Failed to load config from %s -- cannot continue", args.config)
        sys.exit(1)

    add_diagnostics_file_handler(cfg["paths"]["logs_dir"])

    launcher = SDRTrunkLauncher(cfg["sdrtrunk"])
    launcher.start()

    try:
        watch_recordings(cfg)
    except KeyboardInterrupt:
        log.info("Shutting down.")
        launcher.stop()
        sys.exit(0)
    except Exception:
        log.exception("Fatal error -- exiting so the process supervisor can restart")
        launcher.stop()
        sys.exit(1)


if __name__ == "__main__":
    main()
