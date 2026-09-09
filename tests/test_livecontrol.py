import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import livecontrol
import pidlock
import proclaunch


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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows tree-kill uses taskkill /T, not process groups")
def test_force_stop_reaches_the_capture_tool_on_posix(tmp_path):
    """Regression: stopping the watcher used to leave the capture tool it
    launched still running, so the next launch started a second one
    competing for the same tuner. POSIX has no tree-kill, so the watcher is
    started in its own process group and the capture tool inherits it --
    this checks the forced stop actually reaches that grandchild."""
    db_dir = tmp_path
    grandchild_pid_file = tmp_path / "capture.pid"
    watcher_script = tmp_path / "watcher.py"
    # Ignores SIGTERM so only the forced killpg can stop it -- this asserts
    # the group is reached, not that a cooperative drain happened. The pid
    # is published by rename so the test can never read a partial write.
    watcher_script.write_text(
        "import os, signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
        f"tmp = {str(grandchild_pid_file) + '.tmp'!r}\n"
        "with open(tmp, 'w') as fh:\n"
        "    fh.write(str(child.pid))\n"
        f"os.replace(tmp, {str(grandchild_pid_file)!r})\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    grandchild_pid = None
    proc = subprocess.Popen([sys.executable, str(watcher_script)], **proclaunch.process_group_kwargs())
    try:
        pidlock.write_pid(db_dir / "live.pid", proc.pid)

        deadline = time.monotonic() + 30
        while not grandchild_pid_file.exists() and time.monotonic() < deadline:
            assert proc.poll() is None, "watcher exited before launching its capture tool"
            time.sleep(0.05)
        assert grandchild_pid_file.exists(), "watcher never launched its capture tool"
        grandchild_pid = int(grandchild_pid_file.read_text())

        assert os.getpgid(proc.pid) == proc.pid  # watcher leads its own group
        assert os.getpgid(grandchild_pid) == proc.pid  # capture tool inherited it

        # drain_seconds 0 so the ignored SIGTERM times out into the forced path quickly
        livecontrol.stop_live_if_running(db_dir, cfg={"reliability": {"shutdown_drain_seconds": 0}})

        proc.wait(timeout=10)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.kill(grandchild_pid, 0)
            except OSError:
                break  # gone, which is the point
            time.sleep(0.1)
        else:
            raise AssertionError("capture tool survived the watcher being stopped")
    finally:
        for pid in (proc.pid, grandchild_pid):
            if pid is None:
                continue
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
