"""Restarts the live watcher (radioscribe.py) on behalf of the web
dashboard. radioscribe.py launches its capture tool (e.g. SDRTrunk) as a
child process -- Windows does not terminate children when a parent process
dies, so a plain kill of just the watcher would leave the capture tool
running independently, and a fresh watcher would then launch a *second*
capture-tool instance competing for the same hardware.

`taskkill /F /T` kills the entire process tree rooted at a PID, confirmed
empirically against a 3-level chain (python -> cmd wrapper -> grandchild,
matching radioscribe.py -> cmd.exe -> java.exe for a .bat-launched tool) --
all three died, not just the top-level process.
"""

import logging
import subprocess
import sys
import time
from pathlib import Path

import pidlock

log = logging.getLogger("radioscribe.webapp.livecontrol")


def _kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        # POSIX: kills only the watcher itself. ProcessLauncher doesn't put
        # its child in its own process group yet, so a real tree-kill isn't
        # wired up for this platform -- fine for now since Windows is the
        # only platform actually deployed/tested.
        import os
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _stop_live_if_running(db_dir: Path) -> None:
    """Tree-kill the live watcher if one is running, and wait for it (and
    everything it launched) to actually exit before returning."""
    live_pid_path = db_dir / "live.pid"
    running = pidlock.read_running_pid(live_pid_path)
    if not running:
        return

    log.info("Stopping live watcher: terminating PID %d (and its process tree)", running)
    _kill_tree(running)

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and pidlock.read_running_pid(live_pid_path):
        time.sleep(0.5)
    pidlock.remove_pid(live_pid_path)  # belt-and-suspenders if the watcher didn't clean up on its own


def stop_live(db_dir: Path) -> tuple[bool, str]:
    """Stop the live watcher (and its capture tool) and leave it stopped --
    unlike restart_live, nothing gets relaunched afterward."""
    if not pidlock.read_running_pid(db_dir / "live.pid"):
        return False, "Live watcher is not running."

    _stop_live_if_running(db_dir)
    return True, "Live watcher stopped."


def restart_live(config_path: str, db_dir: Path, logs_dir: Path) -> tuple[bool, str]:
    batch_pid = pidlock.read_running_pid(db_dir / "batch.pid")
    if batch_pid:
        return False, f"A batch scan (PID {batch_pid}) is running -- wait for it to finish or cancel it first."

    _stop_live_if_running(db_dir)

    script = Path(__file__).parent / "radioscribe.py"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = (logs_dir / "live_console.log").open("w", encoding="utf-8")
    try:
        subprocess.Popen(
            [sys.executable, str(script), "--config", config_path],
            stdout=log_file, stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        log_file.close()
        log.exception("Failed to relaunch radioscribe.py")
        return False, f"Failed to relaunch: {exc}"

    return True, "Live watcher restarting."
