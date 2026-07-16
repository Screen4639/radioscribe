"""Config loading shared by radioscribe.py and webapp.py.

Kept dependency-free (just PyYAML) so the dashboard doesn't need to import
the transcription pipeline's heavier dependencies (faster-whisper) just to
read config.yaml.
"""

import logging
from pathlib import Path

import yaml

log = logging.getLogger("radioscribe.config")


def get_version() -> str:
    return (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()


def load_config(path: str) -> dict:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if "capture" not in cfg and "sdrtrunk" in cfg:
        log.warning(
            "config.yaml uses the old 'sdrtrunk:' section -- rename it to 'capture:' and add "
            "'plugin: sdrtrunk' (see CHANGELOG.md v2.0.0). Using it as-is for now."
        )
        cfg["capture"] = {"plugin": "sdrtrunk", **cfg["sdrtrunk"]}

    # Sections added after initial release -- fill in defaults for an
    # upgrading install's config.yaml that predates them, so templates that
    # reference e.g. cfg.auth.enabled directly (not via .get()) don't raise
    # on a plain dict-access chain that's missing a level.
    cfg.setdefault("debug", {}).setdefault("show_console", False)
    cfg.setdefault("auth", {}).setdefault("enabled", False)
    features = cfg.setdefault("features", {})
    features.setdefault("map_enabled", False)
    features.setdefault("editing_enabled", False)
    cfg.setdefault("logging", {}).setdefault("sdrtrunk_playlist_path", "")

    base_dir = config_path.parent.resolve()

    def resolve(p: str) -> str:
        pp = Path(p)
        return str(pp if pp.is_absolute() else (base_dir / pp).resolve())

    for key in ("recordings_dir", "logs_dir", "db_path", "whisper_model_dir"):
        cfg["paths"][key] = resolve(cfg["paths"][key])

    return cfg
