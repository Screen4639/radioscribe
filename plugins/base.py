"""Versioned capture-plugin interface.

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
from enum import Enum
from pathlib import Path
from typing import Final


CAPTURE_API_VERSION: Final = 1


class CaptureCapability(str, Enum):
    """Features a plugin can truthfully advertise to the application."""

    FILE_INGEST = "file_ingest"
    METADATA = "metadata"
    NATIVE_DEVICE = "native_device"
    LIVE_AUDIO = "live_audio"


class CapturePluginError(RuntimeError):
    """Base class for actionable plugin failures."""


class CaptureConfigurationError(CapturePluginError):
    """The plugin cannot start with the supplied configuration."""


class CaptureRuntimeError(CapturePluginError):
    """The capture source failed after it had started."""


@dataclass(frozen=True)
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

    api_version: int = CAPTURE_API_VERSION
    capabilities: frozenset[CaptureCapability] = frozenset(
        {CaptureCapability.FILE_INGEST, CaptureCapability.METADATA}
    )

    def __init__(self, capture_cfg: dict):
        # Unused by the current plugins, but part of the interface from day
        # one so a future plugin needing its own config doesn't force
        # another interface break.
        self.capture_cfg = capture_cfg

    @classmethod
    def validate_contract(cls) -> None:
        """Fail fast when a plugin is incompatible or advertises invalid state."""
        name = getattr(cls, "name", None)
        api_version = getattr(cls, "api_version", None)
        capabilities = getattr(cls, "capabilities", None)
        if api_version != CAPTURE_API_VERSION:
            raise CaptureConfigurationError(
                f"capture plugin {name!r} uses API {api_version}; "
                f"RadioScribe supports API {CAPTURE_API_VERSION}"
            )
        if not isinstance(name, str) or not name.strip():
            raise CaptureConfigurationError("capture plugin must define a non-empty name")
        if not isinstance(capabilities, frozenset) or any(
            not isinstance(capability, CaptureCapability) for capability in capabilities
        ):
            raise CaptureConfigurationError(f"capture plugin {name!r} has invalid capabilities")
        if CaptureCapability.FILE_INGEST in capabilities and not cls.file_glob:
            raise CaptureConfigurationError(f"capture plugin {name!r} must define file_glob")

    def discover(self, directory: Path) -> tuple[Path, ...]:
        """Return a deterministic snapshot of files offered by this source."""
        if CaptureCapability.FILE_INGEST not in self.capabilities:
            raise CaptureConfigurationError(f"capture plugin {self.name!r} does not support file ingest")
        return tuple(sorted(directory.glob(self.file_glob)))

    @abstractmethod
    def parse_filename(self, name: str) -> ParsedCall | None:
        """Extract call metadata from a filename, or None if unrecognized."""
