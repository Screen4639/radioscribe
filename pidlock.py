"""Minimal PID-file mutual exclusion, used to guarantee the live watcher and
a batch scan never run at the same time (both would otherwise load a
separate whisper model and compete for the same CPU cores).

Liveness checking is platform-specific. On POSIX, os.kill(pid, 0) correctly
checks an arbitrary process. On Windows, os.kill(pid, 0) only works reliably
for the *calling* process's own PID -- checking another process's PID raises
OSError (WinError 87) even when it's genuinely alive (confirmed empirically),
which would make every cross-process check here misreport "not running" and
delete a live PID file out from under a running process. Windows liveness
uses OpenProcess + GetExitCodeProcess instead (also confirmed empirically:
OpenProcess alone succeeds even for an already-exited process as long as a
handle is still held elsewhere, so GetExitCodeProcess's STILL_ACTIVE check is
required too). No extra dependency (e.g. psutil) needed either way.
"""

import os
import sys
from pathlib import Path

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259

    def _pid_alive(pid: int) -> bool:
        handle = ctypes.windll.kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = wintypes.DWORD()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == _STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
else:
    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def write_pid(path: Path, pid: int | None = None) -> None:
    """Write `pid` (defaults to the calling process's own PID) to `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(pid if pid is not None else os.getpid()), encoding="utf-8")


def remove_pid(path: Path) -> None:
    path.unlink(missing_ok=True)


def read_running_pid(path: Path) -> int | None:
    """Return the PID recorded in `path` if that process is still alive,
    else None -- and clean up a stale file left behind by a crash."""
    if not path.exists():
        return None
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None

    if _pid_alive(pid):
        return pid
    path.unlink(missing_ok=True)  # stale -- process is gone
    return None


def _no_restart_flag_path(db_dir: Path) -> Path:
    return db_dir / "no_restart.flag"


def set_no_restart_flag(db_dir: Path) -> None:
    """Marks that the capture tool should not be relaunched on its next exit
    -- set by the dashboard's "close dashboard, keep recording" shutdown
    choice right before it exits itself, so a later manual close of the
    capture tool (e.g. SDRTrunk) stops the whole live watcher too instead of
    endlessly relaunching it with no dashboard left to stop it from."""
    path = _no_restart_flag_path(db_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def clear_no_restart_flag(db_dir: Path) -> None:
    _no_restart_flag_path(db_dir).unlink(missing_ok=True)


def has_no_restart_flag(db_dir: Path) -> bool:
    return _no_restart_flag_path(db_dir).exists()


def _stop_requested_path(db_dir: Path) -> Path:
    return db_dir / "stop_requested.flag"


def request_stop(db_dir: Path) -> None:
    """Cooperative stop signal the live watcher's own loop polls for.

    A plain (non-forceful) taskkill cannot deliver anything a headless
    pythonw.exe process can act on -- confirmed empirically: Windows refuses
    it outright ("This process can only be terminated forcefully") for a
    process with no console/window, so it never reaches the watcher's
    SIGTERM handler. This flag file is what actually lets a dashboard-
    initiated stop drain in-flight work instead of always falling through to
    the force-kill fallback."""
    path = _stop_requested_path(db_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def clear_stop_request(db_dir: Path) -> None:
    _stop_requested_path(db_dir).unlink(missing_ok=True)


def stop_requested(db_dir: Path) -> bool:
    return _stop_requested_path(db_dir).exists()
