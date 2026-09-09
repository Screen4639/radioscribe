"""Shared helpers for spawning radioscribe.py/capture-tool subprocesses
hidden or visible, based on the debug.show_console config flag.

Windows-specific distinction (pythonw.exe / CREATE_NO_WINDOW / CREATE_NEW_CONSOLE
are Windows concepts) -- on POSIX both paths behave identically since consoles
aren't attached to a process the same way.
"""

import subprocess
import sys
from pathlib import Path


def python_executable(show_console: bool) -> str:
    """Resolve the sibling pythonw.exe/python.exe next to the current
    interpreter. pythonw.exe is a GUI-subsystem executable that never
    allocates a console regardless of creation flags -- the only way to get
    a visible console back is to launch python.exe instead. Falls back to
    sys.executable if the expected sibling doesn't exist (non-Windows, or an
    unusual install layout)."""
    if sys.platform != "win32":
        return sys.executable
    exe = Path(sys.executable)
    target_name = "python.exe" if show_console else "pythonw.exe"
    sibling = exe.with_name(target_name)
    return str(sibling) if sibling.exists() else sys.executable


def creation_flags(show_console: bool) -> int:
    if sys.platform != "win32":
        return 0
    return subprocess.CREATE_NEW_CONSOLE if show_console else subprocess.CREATE_NO_WINDOW


def process_group_kwargs() -> dict:
    """POSIX: give the child its own process group/session, so the watcher
    and the capture tool it launches can be signalled as one tree the way
    `taskkill /T` does on Windows. Without this the watcher shares whatever
    group launched it, and stopping it leaves the capture tool running --
    a second one then starts on the next launch, competing for the tuner.
    Windows walks parent PIDs instead and needs no equivalent flag."""
    if sys.platform == "win32":
        return {}
    return {"start_new_session": True}
