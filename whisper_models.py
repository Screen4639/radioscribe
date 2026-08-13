"""Tiny, dependency-free helper for checking whether a Whisper model is
already cached on disk -- used by webapp.py's Preferences page to decide
whether changing whisper.model needs a download before a restart, without
importing faster_whisper/ctranslate2 (which radioscribe.py needs but the
dashboard deliberately avoids -- see scanjobs.py's module docstring).

Deliberately a duplicate of faster_whisper.utils._MODELS rather than an
import from it, for that reason. Keep in sync if the supported model list
ever changes. This is a best-effort UI hint, not the authoritative check --
that's load_whisper_model()'s local_files_only=True in radioscribe.py,
which always has the final say regardless of what this says.
"""

from pathlib import Path

_MODEL_REPO_IDS = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "tiny": "Systran/faster-whisper-tiny",
    "base.en": "Systran/faster-whisper-base.en",
    "base": "Systran/faster-whisper-base",
    "small.en": "Systran/faster-whisper-small.en",
    "small": "Systran/faster-whisper-small",
    "medium.en": "Systran/faster-whisper-medium.en",
    "medium": "Systran/faster-whisper-medium",
    "large-v1": "Systran/faster-whisper-large-v1",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large": "Systran/faster-whisper-large-v3",
    "distil-large-v2": "Systran/faster-distil-whisper-large-v2",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
    "distil-large-v3.5": "distil-whisper/distil-large-v3.5-ct2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}

_REQUIRED_EXACT_FILES = ("model.bin", "tokenizer.json")


def is_model_cached(model_name: str, whisper_model_dir: str) -> bool:
    """A raw "org/name" model id (not one of the shorthand names above) is
    passed through as-is, matching faster_whisper's own handling."""
    repo_id = _MODEL_REPO_IDS.get(model_name, model_name)
    repo_dir_name = "models--" + repo_id.replace("/", "--")
    snapshots_dir = Path(whisper_model_dir) / repo_dir_name / "snapshots"
    if not snapshots_dir.is_dir():
        return False

    for snapshot in snapshots_dir.iterdir():
        if not snapshot.is_dir():
            continue
        # vocabulary file is .json for some models, .txt for others --
        # matches faster_whisper.utils.download_model's own "vocabulary.*"
        # allow_pattern.
        if all((snapshot / f).exists() for f in _REQUIRED_EXACT_FILES) and any(snapshot.glob("vocabulary.*")):
            return True
    return False
