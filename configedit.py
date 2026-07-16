"""Targeted, comment-preserving edits to config.yaml.

Deliberately does NOT do a yaml.safe_load + yaml.dump round-trip -- that
would strip the file's existing inline comments. Instead does a regex
replace of just the one line being changed, leaving everything else in the
file byte-for-byte identical.
"""

import re
from pathlib import Path

RECORDINGS_DIR_RE = re.compile(r'^(\s*recordings_dir:\s*)"[^"]*"(.*)$', re.MULTILINE)


def set_recordings_dir(config_path: str, new_path: str) -> None:
    path = Path(config_path)
    text = path.read_text(encoding="utf-8")

    # Use forward slashes even on Windows, consistent with the rest of this file.
    normalized = new_path.replace("\\", "/")

    new_text, count = RECORDINGS_DIR_RE.subn(rf'\1"{normalized}"\2', text, count=1)
    if count == 0:
        raise ValueError(f"Could not find a 'recordings_dir:' line in {config_path}")

    path.write_text(new_text, encoding="utf-8")
