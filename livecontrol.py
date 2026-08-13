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
import proclaunch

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


def stop_live_if_running(db_dir: Path) -> None:
    """Tree-kill the live watcher if one is running, and wait for it (and
    everything it launched) to actually exit before returning. A no-op,
    not an error, if nothing was running -- used by both stop_live (which
    reports "not running" to the user as a no-op) and the shutdown
    handler (which doesn't care either way, since it's shutting down the
    rest of the system regardless)."""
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

    stop_live_if_running(db_dir)
    return True, "Live watcher stopped."


def restart_live(config_path: str, db_dir: Path, logs_dir: Path, show_console: bool = False,
                  verify_timeout: float = 20.0) -> tuple[bool, str]:
    batch_pid = pidlock.read_running_pid(db_dir / "batch.pid")
    if batch_pid:
        return False, f"A batch scan (PID {batch_pid}) is running -- wait for it to finish or cancel it first."

    stop_live_if_running(db_dir)

    # Recorded *before* spawning so _verify_live_started only looks at this
    # session's output, not a stale "Watching ..." line left over from
    # whatever ran before.
    diagnostics_log = logs_dir / "radioscribe_app.log"
    start_offset = diagnostics_log.stat().st_size if diagnostics_log.exists() else 0

    script = Path(__file__).parent / "radioscribe.py"
    args = [proclaunch.python_executable(show_console), str(script), "--config", config_path]
    popen_kwargs = {"creationflags": proclaunch.creation_flags(show_console)}

    log_file = None
    if not show_console:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = (logs_dir / "live_console.log").open("w", encoding="utf-8")
        popen_kwargs["stdout"] = log_file
        popen_kwargs["stderr"] = subprocess.STDOUT

    try:
        subprocess.Popen(args, **popen_kwargs)
    except OSError as exc:
        if log_file:
            log_file.close()
        log.exception("Failed to relaunch radioscribe.py")
        return False, f"Failed to relaunch: {exc}"

    return _verify_live_started(db_dir, diagnostics_log, start_offset, verify_timeout)


def _verify_live_started(db_dir: Path, diagnostics_log: Path, start_offset: int, timeout: float) -> tuple[bool, str]:
    """Polls the diagnostics log for up to `timeout` seconds for either the
    live watcher's own "reached the watch loop" line or a clear failure
    signature, instead of assuming a spawned subprocess means success --
    that assumption stopped being safe once startup can fail fast (see
    radioscribe.py's ModelNotCachedError, used specifically so a bad
    Preferences change like an uncached whisper.model doesn't block
    everything silently the way the 2026-08-03 incident did)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if diagnostics_log.exists():
            with diagnostics_log.open("r", encoding="utf-8", errors="replace") as f:
                f.seek(start_offset)
                new_text = f.read()
            if "Watching " in new_text and "for new recordings" in new_text:
                return True, "Live watcher restarted and is watching for recordings."
            if "is not fully downloaded to" in new_text:
                return False, ("Live watcher failed to start: the configured Whisper model isn't "
                                "downloaded yet. Use Download Model, then restart again.")
            if "Fatal error" in new_text:
                return False, "Live watcher failed to start -- see radioscribe_app.log for details."
        if not pidlock.read_running_pid(db_dir / "live.pid"):
            # Exited already with no recognized message in the log -- still
            # a failure, just one we can't give a specific reason for.
            return False, "Live watcher exited immediately after restart -- see radioscribe_app.log for details."
        time.sleep(0.5)

    return True, "Live watcher restarting -- taking longer than usual to confirm; check the Live page shortly."
