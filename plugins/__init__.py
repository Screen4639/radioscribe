from .base import CapturePlugin, ParsedCall
from .dsdfme import DSDFMEPlugin
from .sdrtrunk import SDRTrunkPlugin

PLUGINS: dict[str, type[CapturePlugin]] = {
    "sdrtrunk": SDRTrunkPlugin,
    "dsd-fme": DSDFMEPlugin,
}


def get_plugin(name: str) -> type[CapturePlugin]:
    try:
        return PLUGINS[name]
    except KeyError:
        valid = ", ".join(sorted(PLUGINS))
        raise ValueError(f"Unknown capture plugin '{name}' -- valid options: {valid}") from None


__all__ = ["CapturePlugin", "ParsedCall", "get_plugin"]
