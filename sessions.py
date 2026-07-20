"""Named session/save-file profiles -- each one bundles its own database,
recordings folder, and logs folder, so you can keep separate scanner setups
(e.g. different counties, or a "test" vs "real" setup) without them mixing
call history.

config.yaml's `paths.*` remain the single source of truth for what
radioscribe.py/webapp.py actually use at any given moment -- switching
sessions rewrites those three scalars (via configedit.update_scalars, same
mechanism the Preferences page already uses) rather than introducing a
second, parallel way of locating data.

The registry (`sessions.json`, gitignored, next to config.yaml) is
app-owned and never hand-edited, so it's plain JSON rather than configedit's
comment-preserving ruamel.yaml round-trip.
"""

import json
import re
from datetime import datetime
from pathlib import Path

import configedit
import logstore
import personnel


def _sessions_path(config_path: str) -> Path:
    return Path(config_path).resolve().parent / "sessions.json"


def _load_registry(config_path: str) -> dict:
    path = _sessions_path(config_path)
    if not path.exists():
        return {"sessions": [], "active_id": None, "sessions_root": None}
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"sessions": [], "active_id": None, "sessions_root": None}
    registry.setdefault("sessions_root", None)
    return registry


def _save_registry(config_path: str, registry: dict) -> None:
    _sessions_path(config_path).write_text(json.dumps(registry, indent=2), encoding="utf-8")


def ensure_default_session(config_path: str, cfg: dict) -> None:
    """Auto-creates a single "Default" session pointing at whatever
    config.yaml already has, if sessions.json doesn't exist yet -- so an
    existing install (fresh or upgrading) is never silently orphaned or
    picker-blocked by this feature. Called on every webapp.py startup;
    a no-op once the registry exists."""
    if _sessions_path(config_path).exists():
        return
    now = datetime.now().isoformat()
    registry = {
        "sessions": [{
            "id": "default",
            "name": "Default",
            "db_path": cfg["paths"]["db_path"],
            "recordings_dir": cfg["paths"]["recordings_dir"],
            "logs_dir": cfg["paths"]["logs_dir"],
            "created_at": now,
            "last_used_at": now,
        }],
        "active_id": "default",
        "sessions_root": None,
    }
    _save_registry(config_path, registry)


def list_sessions(config_path: str) -> list[dict]:
    return _load_registry(config_path)["sessions"]


def get_active_id(config_path: str) -> str | None:
    return _load_registry(config_path).get("active_id")


def get_session(config_path: str, session_id: str) -> dict | None:
    for s in list_sessions(config_path):
        if s["id"] == session_id:
            return s
    return None


def get_sessions_root(config_path: str) -> str | None:
    return _load_registry(config_path).get("sessions_root")


def set_sessions_root(config_path: str, path: str) -> None:
    registry = _load_registry(config_path)
    registry["sessions_root"] = path
    _save_registry(config_path, registry)


def _make_id(name: str, existing: list[dict]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "session"
    existing_ids = {s["id"] for s in existing}
    candidate = slug
    n = 2
    while candidate in existing_ids:
        candidate = f"{slug}-{n}"
        n += 1
    return candidate


def create_session(config_path: str, name: str, base_dir: str) -> str:
    """Creates a fresh, empty database and folders under `base_dir`, and
    registers the session. Connects to the new database immediately (rather
    than waiting for the dashboard's next request) so a bad path fails with
    a clear error right away instead of a 500 on the next Live page load."""
    registry = _load_registry(config_path)
    session_id = _make_id(name, registry["sessions"])

    base = Path(base_dir)
    db_path = base / "data.db"
    recordings_dir = base / "recordings"
    logs_dir = base / "logs"
    recordings_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    conn = logstore.connect(str(db_path))
    conn.close()

    now = datetime.now().isoformat()
    registry["sessions"].append({
        "id": session_id,
        "name": name,
        "db_path": str(db_path).replace("\\", "/"),
        "recordings_dir": str(recordings_dir).replace("\\", "/"),
        "logs_dir": str(logs_dir).replace("\\", "/"),
        "created_at": now,
        "last_used_at": now,
    })
    _save_registry(config_path, registry)

    # Only a brand-new session resets the shared/pool radio assignments --
    # switching between existing sessions (activate_session) never touches
    # them. Permanent/semi_permanent assignments are untouched either way.
    personnel.reset_temporary_assignments(Path(config_path).resolve().parent)

    return session_id


def activate_session(config_path: str, session_id: str) -> tuple[bool, str]:
    session = get_session(config_path, session_id)
    if not session:
        return False, "No such session."

    configedit.update_scalars(config_path, {
        "paths.db_path": session["db_path"].replace("\\", "/"),
        "paths.recordings_dir": session["recordings_dir"].replace("\\", "/"),
        "paths.logs_dir": session["logs_dir"].replace("\\", "/"),
    })

    registry = _load_registry(config_path)
    registry["active_id"] = session_id
    for s in registry["sessions"]:
        if s["id"] == session_id:
            s["last_used_at"] = datetime.now().isoformat()
    _save_registry(config_path, registry)
    return True, f"Switched to session '{session['name']}'."


def rename_session(config_path: str, session_id: str, new_name: str) -> bool:
    registry = _load_registry(config_path)
    for s in registry["sessions"]:
        if s["id"] == session_id:
            s["name"] = new_name
            _save_registry(config_path, registry)
            return True
    return False
