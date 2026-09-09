import subprocess
import sys
import time
from pathlib import Path

import livecontrol
import pidlock


def test_stop_live_if_running_drains_via_cooperative_flag(tmp_path):
    """Regression: a plain (non-forceful) taskkill can't deliver anything a
    headless Windows process can act on (confirmed empirically -- Windows
    refuses it outright for a process with no console/window), so the old
    "taskkill /T, then wait" approach never actually let anything drain; it
    just always burned the full timeout before force-killing. This spawns a
    real child that cooperates the way radioscribe.py's watch loop now does
    (polling pidlock.stop_requested each cycle, and handling SIGTERM as a
    drain request rather than dying) and checks that stop_live_if_running
    actually reaches and stops it, well inside the configured drain window
    instead of timing out and forcing it. The delivery mechanism differs by
    platform -- the stop flag on Windows, SIGTERM on POSIX -- but either way
    the watcher must exit 0 on its own."""
    db_dir = tmp_path
    child_script = tmp_path / "cooperative_child.py"
    child_script.write_text(
        "import signal, sys, time\n"
        f"sys.path.insert(0, {str(Path(__file__).parents[1])!r})\n"
        "import pidlock\n"
        "from pathlib import Path\n"
        f"db_dir = Path({str(db_dir)!r})\n"
        # Mirrors radioscribe.py: SIGTERM sets the same shutdown state the
        # stop flag does, rather than killing the process. On POSIX that is
        # what _request_tree_stop actually delivers.
        "stopping = False\n"
        "def _request_shutdown(signum, frame):\n"
        "    global stopping\n"
        "    stopping = True\n"
        "signal.signal(signal.SIGTERM, _request_shutdown)\n"
        f"Path({str(db_dir / 'child_ready')!r}).write_text('1')\n"
        "for _ in range(100):\n"
        "    if stopping or pidlock.stop_requested(db_dir):\n"
        "        sys.exit(0)\n"
        "    time.sleep(0.1)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    proc = subprocess.Popen([sys.executable, str(child_script)])
    try:
        pidlock.write_pid(db_dir / "live.pid", proc.pid)

        # Wait for the child's SIGTERM handler to be installed. Without this
        # the stop below can land during interpreter startup, where the
        # default disposition kills the process outright -- a race in the
        # test, not the behavior under test.
        ready = db_dir / "child_ready"
        deadline = time.monotonic() + 30
        while not ready.exists() and time.monotonic() < deadline:
            assert proc.poll() is None, "watcher child exited before it was ready"
            time.sleep(0.05)
        assert ready.exists(), "watcher child never signalled readiness"

        livecontrol.stop_live_if_running(db_dir, cfg={"reliability": {"shutdown_drain_seconds": 5}})

        assert proc.wait(timeout=1) == 0  # exited on its own once it saw the flag, not via force-kill
        assert not pidlock.stop_requested(db_dir)  # cleared once the watcher is confirmed stopped
    finally:
        if proc.poll() is None:
            proc.kill()
