"""Personnel roster + radio-assignment tracking -- global, current-state-only
(no checkout history), stored in a flat JSON file next to config.yaml/
users.json/sessions.json, following the exact same pattern as those.

Three radio "kinds":
- permanent: a person's own radio. Reassigning it is a deliberate, separately
  named action (reassign_permanent) so the UI can gate it behind an extra
  confirmation -- not something that happens by the same casual click as a
  pool radio changing hands.
- semi_permanent: persists across sessions like permanent, but reassigns
  through the normal assign_radio path, no extra gate.
- temporary: the shared/trailer pool. Casual assign/return, and reset to
  unassigned whenever a *new* session is created (see reset_temporary_
  assignments, called from sessions.create_session()) -- not on every
  session switch.

Resolution (see resolve_name) is deliberately a pure function taking an
already-loaded roster dict, not doing its own I/O -- radioscribe.py loads
the roster fresh once per processed call (the file is tiny; this avoids
caching it in the long-lived startup config, so a reassignment takes effect
on the very next call with no live-watcher restart needed) and the actual
resolved name gets baked into that call's row permanently, so History stays
forensically accurate even after a later reassignment.
"""

import json
import secrets
import threading
from pathlib import Path

_KINDS = ("permanent", "semi_permanent", "temporary")

_lock = threading.Lock()


def _personnel_path(app_root: Path) -> Path:
    return app_root / "personnel.json"


def _empty_roster() -> dict:
    return {"personnel": [], "radios": {}}


def load_roster(app_root: Path) -> dict:
    path = _personnel_path(app_root)
    if not path.exists():
        return _empty_roster()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return _empty_roster()
    data.setdefault("personnel", [])
    data.setdefault("radios", {})
    return data


def save_roster(app_root: Path, roster: dict) -> None:
    _personnel_path(app_root).write_text(json.dumps(roster, indent=2), encoding="utf-8")


def add_person(app_root: Path, name: str, title: str = "") -> str:
    with _lock:
        roster = load_roster(app_root)
        person_id = secrets.token_hex(4)
        roster["personnel"].append({"id": person_id, "name": name.strip(), "title": title.strip()})
        save_roster(app_root, roster)
        return person_id


def remove_person(app_root: Path, person_id: str) -> bool:
    """Removes a person and clears (doesn't error on) any radio still
    assigned to them."""
    with _lock:
        roster = load_roster(app_root)
        remaining = [p for p in roster["personnel"] if p["id"] != person_id]
        if len(remaining) == len(roster["personnel"]):
            return False
        roster["personnel"] = remaining
        for radio in roster["radios"].values():
            if radio.get("assigned_person_id") == person_id:
                radio["assigned_person_id"] = None
        save_roster(app_root, roster)
        return True


def add_radio(app_root: Path, radio_id: str, kind: str, team_number: str | None = None) -> None:
    if kind not in _KINDS:
        raise ValueError(f"Invalid radio kind: {kind!r}")
    with _lock:
        roster = load_roster(app_root)
        roster["radios"][radio_id] = {
            "kind": kind,
            "assigned_person_id": None,
            "assigned_guest_name": None,
            "team_number": (team_number or "").strip() or None,
        }
        save_roster(app_root, roster)


def set_team_number(app_root: Path, radio_id: str, team_number: str | None) -> bool:
    """Edits a radio's team/asset number (the sticker label) without
    touching its assignment -- separate from the real over-the-air radio_id,
    which is the roster's key and never changes."""
    with _lock:
        roster = load_roster(app_root)
        if radio_id not in roster["radios"]:
            return False
        roster["radios"][radio_id]["team_number"] = (team_number or "").strip() or None
        save_roster(app_root, roster)
        return True


def remove_radio(app_root: Path, radio_id: str) -> bool:
    with _lock:
        roster = load_roster(app_root)
        if radio_id not in roster["radios"]:
            return False
        del roster["radios"][radio_id]
        save_roster(app_root, roster)
        return True


def assign_radio(app_root: Path, radio_id: str, person_id: str | None = None, guest_name: str | None = None) -> bool:
    """General assignment path for semi_permanent/temporary radios -- casual,
    no confirmation gate. Use reassign_permanent for a permanent radio."""
    with _lock:
        roster = load_roster(app_root)
        if radio_id not in roster["radios"]:
            return False
        roster["radios"][radio_id]["assigned_person_id"] = person_id
        roster["radios"][radio_id]["assigned_guest_name"] = (guest_name or "").strip() or None
        save_roster(app_root, roster)
        return True


def return_radio(app_root: Path, radio_id: str) -> bool:
    with _lock:
        roster = load_roster(app_root)
        if radio_id not in roster["radios"]:
            return False
        roster["radios"][radio_id]["assigned_person_id"] = None
        roster["radios"][radio_id]["assigned_guest_name"] = None
        save_roster(app_root, roster)
        return True


def reassign_permanent(app_root: Path, radio_id: str, person_id: str) -> bool:
    """The deliberate, separately-named path for changing who a *permanent*
    radio belongs to -- the UI wires its own confirmation dialog to this
    action specifically, not to the general assign_radio."""
    with _lock:
        roster = load_roster(app_root)
        radio = roster["radios"].get(radio_id)
        if not radio or radio["kind"] != "permanent":
            return False
        radio["assigned_person_id"] = person_id
        radio["assigned_guest_name"] = None
        save_roster(app_root, roster)
        return True


def reset_temporary_assignments(app_root: Path) -> int:
    """Clears every `temporary`-kind radio back to unassigned. Called only
    when a brand-new session is created (sessions.create_session()), never
    on switching between existing sessions. Returns the number reset."""
    with _lock:
        roster = load_roster(app_root)
        count = 0
        for radio in roster["radios"].values():
            if radio["kind"] == "temporary" and (radio.get("assigned_person_id") or radio.get("assigned_guest_name")):
                radio["assigned_person_id"] = None
                radio["assigned_guest_name"] = None
                count += 1
        if count:
            save_roster(app_root, roster)
        return count


def resolve_name(radio_id: str | None, talkgroup_id: str | None, team_talkgroup_ids: set, roster: dict) -> str | None:
    """Pure lookup against an already-loaded roster -- no I/O. Returns the
    assigned person's name or guest name for this radio, only if the call's
    talkgroup is tagged as one of the team's own (team_talkgroup_ids)."""
    if not radio_id or not talkgroup_id or talkgroup_id not in team_talkgroup_ids:
        return None
    radio = roster["radios"].get(radio_id)
    if not radio:
        return None
    if radio.get("assigned_guest_name"):
        return radio["assigned_guest_name"]
    person_id = radio.get("assigned_person_id")
    if not person_id:
        return None
    for person in roster["personnel"]:
        if person["id"] == person_id:
            return person["name"]
    return None
