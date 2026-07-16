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

    base_dir = config_path.parent.resolve()

    def resolve(p: str) -> str:
        pp = Path(p)
        return str(pp if pp.is_absolute() else (base_dir / pp).resolve())

    for key in ("recordings_dir", "logs_dir", "db_path", "whisper_model_dir"):
        cfg["paths"][key] = resolve(cfg["paths"][key])

    return cfg
