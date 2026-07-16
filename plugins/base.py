"""Capture-plugin interface.

A capture plugin knows how to make sense of a single capture/decode tool's
per-call audio filenames (SDRTrunk today; DSD-FME or others later). Every
plugin so far is file-based: some external tool writes one audio file per
call to a watched folder, and the plugin only needs to know that tool's
filename convention (`file_glob` + `parse_filename`). A future plugin that
does its own recording/segmentation instead of relying on an external tool's
output would need a broader interface than this -- not a concern today.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass
class ParsedCall:
    ts: datetime
    system_name: str | None
    talkgroup_id: str | None
    radio_id: str | None


class CapturePlugin(ABC):
    name: str
    file_glob: str = "*.mp3"
    implemented: bool = True  # False for stub plugins -- checked at startup so
                               # selecting one fails fast instead of only erroring
                               # once a file shows up to process

    def __init__(self, capture_cfg: dict):
        # Unused by the current plugins, but part of the interface from day
        # one so a future plugin needing its own config doesn't force
        # another interface break.
        self.capture_cfg = capture_cfg

    @abstractmethod
    def parse_filename(self, name: str) -> ParsedCall | None:
        """Extract call metadata from a filename, or None if unrecognized."""
