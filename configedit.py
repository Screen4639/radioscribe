"""Comment- and formatting-preserving edits to config.yaml, via ruamel.yaml's
round-trip mode -- replaces the old regex line-surgery approach, which only
ever safely handled a single scalar value.

Structural sections (talkgroups, notification rules) are replaced as whole
blocks rather than patched key-by-key: ruamel's comment reattachment on
individual add/remove within a mapping/list has documented rough edges
(e.g. a trailing/dangling comment with no following sibling -- which this
project's `talkgroups:` block has -- can get dropped when a new key is
appended after it). Whole-block replacement sacrifices per-item comments in
that specific section but avoids that fragility, and everything elsewhere
in the file is untouched.
"""

import os
import tempfile
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

import rsconfig

_yaml = YAML(typ="rt")
_yaml.width = 4096  # this file's inline comments make many lines >100 chars;
# avoid ruamel reflowing them on dump
_yaml.preserve_quotes = True
_yaml.indent(mapping=2, sequence=4, offset=2)  # matches this project's config.yaml
# style (list items indented under
# their key, not flush with it --
# ruamel's own default is flush)


def load(config_path: str):
    with open(config_path, "r", encoding="utf-8") as f:
        return _yaml.load(f)


def save(config_path: str, data) -> None:
    """Atomic write: dump to a temp file in the same directory, flush and
    fsync it, then os.replace() it onto config_path. os.replace() is atomic
    on both POSIX and Windows, so a crash or power loss mid-write leaves the
    original config.yaml untouched instead of truncated or half-written."""
    data["config_version"] = rsconfig.CONFIG_VERSION
    path = Path(config_path)
    fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            _yaml.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _quoted(value: Any) -> Any:
    return DoubleQuotedScalarString(value) if isinstance(value, str) else value


def _quoted_deep(value: Any) -> Any:
    """Like _quoted, but recurses into dicts/lists -- for structured values
    (e.g. a list of notification-rule dicts) where every string leaf should
    match this file's existing double-quoted convention."""
    if isinstance(value, str):
        return _quoted(value)
    if isinstance(value, dict):
        return {k: _quoted_deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_quoted_deep(v) for v in value]
    return value


def _set_path(data, dotted_key: str, value: Any) -> None:
    parts = dotted_key.split(".")
    node = data
    for part in parts[:-1]:
        # Auto-create missing intermediate mappings so scalar keys under a
        # section that an older config.yaml predates (e.g. the newer
        # notifications.telegram / notifications.email blocks) can still be
        # written instead of KeyError-ing.
        if part not in node:
            node[part] = CommentedMap()
        node = node[part]
    node[parts[-1]] = _quoted_deep(value)


def update_scalars(config_path: str, updates: dict) -> None:
    """updates: {"paths.recordings_dir": "...", "whisper.model": "...", ...}
    -- for single scalar values only. Use update_preferences for the
    structured sections. Validated against rsconfig._SCALAR_SCHEMA before the
    file is ever opened for writing."""
    rsconfig.validate_scalars(updates)
    data = load(config_path)
    for dotted_key, value in updates.items():
        _set_path(data, dotted_key, value)
    save(config_path, data)


def update_preferences(
    config_path: str,
    *,
    scalars: dict | None = None,
    talkgroups: dict | None = None,
    notification_rules: list | None = None,
    team_talkgroups: list | None = None,
    monitoring_groups: list | None = None,
) -> None:
    """Apply one Preferences request with exactly one atomic file replace.

    Validation happens before the config is loaded for mutation. Building all
    section changes in memory and calling save() once prevents a late dump or
    replace failure from leaving only the earlier sections applied.
    """
    if scalars is not None:
        rsconfig.validate_scalars(scalars)
    if talkgroups is not None:
        rsconfig.validate_talkgroups(talkgroups)
    if notification_rules is not None:
        rsconfig.validate_notification_rules(notification_rules)
    if team_talkgroups is not None:
        rsconfig.validate_team_talkgroups(team_talkgroups)
    if monitoring_groups is not None:
        rsconfig.validate_monitoring_groups(monitoring_groups)

    data = load(config_path)
    if scalars is not None:
        for dotted_key, value in scalars.items():
            _set_path(data, dotted_key, value)
    if talkgroups is not None:
        data["logging"]["talkgroups"] = {int(k): _quoted(str(v)) for k, v in talkgroups.items()}
    if notification_rules is not None:
        data["notifications"]["rules"] = _quoted_deep(notification_rules)
    if team_talkgroups is not None:
        data["logging"]["team_talkgroups"] = [int(i) for i in team_talkgroups]
    if monitoring_groups is not None:
        data["monitoring_groups"] = _quoted_deep(monitoring_groups)
    save(config_path, data)
