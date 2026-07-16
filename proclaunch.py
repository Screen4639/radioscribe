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
