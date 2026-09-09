from .base import (
    CAPTURE_API_VERSION,
    CaptureCapability,
    CaptureConfigurationError,
    CapturePlugin,
    CapturePluginError,
    CaptureRuntimeError,
    ParsedCall,
)
from .dsdfme import DSDFMEPlugin
from .sdrtrunk import SDRTrunkPlugin

PLUGINS: dict[str, type[CapturePlugin]] = {
    "sdrtrunk": SDRTrunkPlugin,
    "dsd-fme": DSDFMEPlugin,
}


def get_plugin(name: str) -> type[CapturePlugin]:
    try:
        plugin = PLUGINS[name]
        plugin.validate_contract()
        return plugin
    except KeyError:
        valid = ", ".join(sorted(PLUGINS))
        raise ValueError(f"Unknown capture plugin '{name}' -- valid options: {valid}") from None


__all__ = [
    "CAPTURE_API_VERSION",
    "CaptureCapability",
    "CaptureConfigurationError",
    "CapturePlugin",
    "CapturePluginError",
    "CaptureRuntimeError",
    "ParsedCall",
    "get_plugin",
]
