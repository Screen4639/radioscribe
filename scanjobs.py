"""Spawns and observes a `radioscribe.py --batch` subprocess on behalf of the
web dashboard, without webapp.py itself importing faster-whisper.

Deliberately has no lock file of its own -- it relies entirely on the same
batch.pid radioscribe.py already writes (see radioscribe.py's main()), so
scan status is correct even across a webapp.py restart mid-scan, and the
mutual-exclusion rule lives in exactly one place.
"""

import logging
import subprocess
import threading
from pathlib import Path

import pidlock
import proclaunch

log = logging.getLogger("radioscribe.webapp.scan")

_lock = threading.Lock()
_last_path: str | None = None  # only used for display; state itself comes from batch.pid


def _log_path(logs_dir: Path) -> Path:
    return logs_dir / "scan_latest.log"


def _pid_path(db_dir: Path) -> Path:
    return db_dir / "batch.pid"


def start_scan(
    config_path: str, batch_dir: Path, no_stability_check: bool, db_dir: Path, logs_dir: Path,
    show_console: bool = False,
) -> tuple[bool, str]:
    """Returns (started, message)."""
    global _last_path

    with _lock:
        running = pidlock.read_running_pid(_pid_path(db_dir))
        if running:
            return False, f"A scan is already running (PID {running})."

        script = Path(__file__).parent / "radioscribe.py"
        args = [
            proclaunch.python_executable(show_console), str(script),
            "--config", config_path,
            "--batch", "--batch-dir", str(batch_dir),
        ]
        if no_stability_check:
            args.append("--no-stability-check")

        popen_kwargs = {"creationflags": proclaunch.creation_flags(show_console)}
        log_file = None
        if not show_console:
            # A visible console with output silently redirected to a file
            # instead would defeat the point of showing it -- when debug
            # mode is on, let output go straight to the console instead
            # (the dashboard's own output_tail just has nothing new to show
            # for this job while it's visible).
            logs_dir.mkdir(parents=True, exist_ok=True)
            log_file = _log_path(logs_dir).open("w", encoding="utf-8")
            popen_kwargs["stdout"] = log_file
            popen_kwargs["stderr"] = subprocess.STDOUT

        try:
            subprocess.Popen(args, **popen_kwargs)
        except OSError as exc:
            if log_file:
                log_file.close()
            log.exception("Failed to start scan subprocess")
            return False, f"Failed to start scan: {exc}"

        _last_path = str(batch_dir)
        return True, "Scan started."


def get_status(db_dir: Path, logs_dir: Path) -> dict:
    running_pid = pidlock.read_running_pid(_pid_path(db_dir))
    log_file = _log_path(logs_dir)
    tail: list[str] = []
    summary = None

    if log_file.exists():
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        tail = lines[-30:]
        for line in reversed(lines):
            if "Batch complete:" in line:
                summary = line.split("Batch complete:", 1)[1].strip()
                break

    state = "running" if running_pid else ("done" if summary else "idle")
    return {
        "state": state,
        "path": _last_path,
        "output_tail": tail,
        "summary": summary,
    }


def cancel_scan(db_dir: Path) -> bool:
    pid_path = _pid_path(db_dir)
    pid = pidlock.read_running_pid(pid_path)
    if not pid:
        return False

    import os
    import signal
    try:
        os.kill(pid, signal.SIGTERM)  # on Windows this calls TerminateProcess, not a graceful signal
    except OSError:
        log.exception("Failed to cancel scan (PID %d)", pid)
        return False

    pidlock.remove_pid(pid_path)
    return True
