"""Spawns and observes a `radioscribe.py --download-model` subprocess on
behalf of the web dashboard, so an operator changing whisper.model to a
size that isn't cached yet never needs a terminal -- mirrors scanjobs.py's
pattern exactly: no lock file of its own, relies entirely on the same
download.pid radioscribe.py already writes (see radioscribe.py's main()),
so status is correct even across a webapp.py restart mid-download.
"""

import logging
import os
import subprocess
from pathlib import Path

import pidlock
import proclaunch

log = logging.getLogger("radioscribe.webapp.modeldownload")


def _log_path(logs_dir: Path) -> Path:
    return logs_dir / "download_latest.log"


def _pid_path(db_dir: Path) -> Path:
    return db_dir / "download.pid"


def start_download(config_path: str, db_dir: Path, logs_dir: Path, show_console: bool = False) -> tuple[bool, str]:
    """Returns (started, message). radioscribe.py's own main() re-checks
    these same PID files before actually downloading (so the mutual
    exclusion holds regardless of how --download-model gets invoked) --
    the checks here just give a faster, clearer error than waiting for the
    subprocess to spawn and immediately exit."""
    live_pid = pidlock.read_running_pid(db_dir / "live.pid")
    if live_pid:
        return False, f"The live watcher (PID {live_pid}) is running -- stop it before downloading a model."
    batch_pid = pidlock.read_running_pid(db_dir / "batch.pid")
    if batch_pid:
        return False, f"A batch scan (PID {batch_pid}) is running -- wait for it to finish before downloading a model."
    running = pidlock.read_running_pid(_pid_path(db_dir))
    if running:
        return False, f"A model download is already running (PID {running})."

    script = Path(__file__).parent / "radioscribe.py"
    args = [
        proclaunch.python_executable(show_console), str(script),
        "--config", config_path, "--download-model",
    ]
    popen_kwargs = {"creationflags": proclaunch.creation_flags(show_console)}

    # This is the one subprocess that must actually reach the network for
    # model files -- webapp.py's own environment defaults HF_HUB_OFFLINE to
    # 1 (run_webapp.ps1 / the systemd unit), and child processes otherwise
    # inherit that, which would make every download fail immediately.
    env = os.environ.copy()
    env.pop("HF_HUB_OFFLINE", None)
    popen_kwargs["env"] = env

    log_file = None
    if not show_console:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = _log_path(logs_dir).open("w", encoding="utf-8")
        popen_kwargs["stdout"] = log_file
        popen_kwargs["stderr"] = subprocess.STDOUT

    try:
        subprocess.Popen(args, **popen_kwargs)
    except OSError as exc:
        if log_file:
            log_file.close()
        log.exception("Failed to start model-download subprocess")
        return False, f"Failed to start download: {exc}"

    return True, "Model download started."


def get_status(db_dir: Path, logs_dir: Path) -> dict:
    running_pid = pidlock.read_running_pid(_pid_path(db_dir))
    log_file = _log_path(logs_dir)
    tail: list[str] = []
    succeeded = None

    if log_file.exists():
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        tail = lines[-30:]
        for line in reversed(lines):
            if "downloaded and verified" in line:
                succeeded = True
                break
            if "Model download/verification failed" in line or "failed integrity verification" in line:
                succeeded = False
                break

    state = "running" if running_pid else ("done" if succeeded else ("failed" if succeeded is False else "idle"))
    return {"state": state, "output_tail": tail}
