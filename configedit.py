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

from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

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
    with open(config_path, "w", encoding="utf-8") as f:
        _yaml.dump(data, f)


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
    -- for single scalar values only. Use set_talkgroups/set_notification_rules
    for the structured sections."""
    data = load(config_path)
    for dotted_key, value in updates.items():
        _set_path(data, dotted_key, value)
    save(config_path, data)


def set_talkgroups(config_path: str, mapping: dict) -> None:
    """Replaces the whole logging.talkgroups block. mapping: {52730: "County
    Fire Dispatch", ...} -- keys coerced to int, values quoted strings."""
    data = load(config_path)
    data["logging"]["talkgroups"] = {int(k): _quoted(str(v)) for k, v in mapping.items()}
    save(config_path, data)


def set_notification_rules(config_path: str, rules: list) -> None:
    """Replaces the whole notifications.rules block. Each rule is a plain
    dict matching the existing schema (name/enabled/match/keywords|talkgroups)."""
    data = load(config_path)
    data["notifications"]["rules"] = _quoted_deep(rules)
    save(config_path, data)


def set_team_talkgroups(config_path: str, ids: list) -> None:
    """Replaces the whole logging.team_talkgroups list -- which talkgroups
    are "ours" for personnel-name resolution, separate from the talkgroups
    dict's id->name mapping."""
    data = load(config_path)
    data["logging"]["team_talkgroups"] = [int(i) for i in ids]
    save(config_path, data)
