"""Config loading shared by radioscribe.py and webapp.py.

Kept dependency-free (just PyYAML) so the dashboard doesn't need to import
the transcription pipeline's heavier dependencies (faster-whisper) just to
read config.yaml.
"""

import logging
import os
from pathlib import Path

import yaml

log = logging.getLogger("radioscribe.config")

_VALID_PRIORITIES = {"primary", "secondary", "none"}
_VALID_CAPTURE_MODES = {"file", "native_simulator"}
CONFIG_VERSION = 1

_SECRET_ENV_VARS = {
    "notifications.telegram.bot_token": "RADIOSCRIBE_TELEGRAM_BOT_TOKEN",
    "notifications.email.password": "RADIOSCRIBE_SMTP_PASSWORD",
}


def get_version() -> str:
    return (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()


def validate_monitoring_groups(groups: list) -> None:
    """Fills in per-channel defaults and enforces the invariants the rest of
    the app relies on: unique group/channel ids, at most one talkgroup route
    per channel, and at most one Primary channel overall. Primary means
    transcription-queue priority, not exclusive transcription -- every
    transcribe_enabled channel can be transcribed; Primary just jumps the
    shared queue (see the Monitoring Groups & Listening Workspace plan)."""
    if not isinstance(groups, list):
        raise ValueError("monitoring_groups must be a list.")

    seen_group_ids = set()
    seen_channel_ids = set()
    seen_routes = set()
    primary_seen = False

    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Each monitoring_groups entry must be a mapping.")
        if "id" not in group:
            raise ValueError("Each monitoring_groups entry needs an 'id'.")
        if group["id"] in seen_group_ids:
            raise ValueError(f"Duplicate monitoring group id: {group['id']!r}")
        seen_group_ids.add(group["id"])
        group.setdefault("name", group["id"])
        group.setdefault("enabled", True)
        channels = group.setdefault("channels", [])
        if not isinstance(channels, list):
            raise ValueError(f"Monitoring group {group['id']!r}'s 'channels' must be a list.")

        for channel in channels:
            if not isinstance(channel, dict):
                raise ValueError(f"A channel in monitoring group {group['id']!r} must be a mapping.")
            if "id" not in channel:
                raise ValueError(f"A channel in monitoring group {group['id']!r} needs an 'id'.")
            if "talkgroup_id" not in channel:
                raise ValueError(f"Channel {channel['id']!r} needs a 'talkgroup_id'.")
            try:
                channel["talkgroup_id"] = int(channel["talkgroup_id"])
            except (TypeError, ValueError):
                raise ValueError(
                    f"Channel {channel['id']!r} has a non-numeric talkgroup_id "
                    f"{channel['talkgroup_id']!r} -- it would never match a real call."
                )
            if channel["id"] in seen_channel_ids:
                raise ValueError(f"Duplicate channel id: {channel['id']!r}")
            seen_channel_ids.add(channel["id"])

            channel.setdefault("name", channel["id"])
            channel.setdefault("system_name", "")
            channel.setdefault("recording_enabled", True)
            channel.setdefault("transcribe_enabled", True)
            channel.setdefault("priority", "secondary" if channel["transcribe_enabled"] else "none")

            if channel["priority"] not in _VALID_PRIORITIES:
                raise ValueError(
                    f"Channel {channel['id']!r} has invalid priority {channel['priority']!r} "
                    f"(must be one of {sorted(_VALID_PRIORITIES)})."
                )
            if not channel["transcribe_enabled"] and channel["priority"] != "none":
                log.warning(
                    "Channel %r has transcribe_enabled: false but priority: %r -- forcing "
                    "priority to 'none' (a channel that isn't transcribed can't have queue priority).",
                    channel["id"],
                    channel["priority"],
                )
                channel["priority"] = "none"
            elif channel["transcribe_enabled"] and channel["priority"] == "none":
                log.warning(
                    "Channel %r has transcribe_enabled: true but priority: none -- forcing priority "
                    "to 'secondary' (a transcribed channel needs a real queue priority, or its jobs "
                    "would never be picked up).",
                    channel["id"],
                )
                channel["priority"] = "secondary"
            if channel["priority"] == "primary":
                if primary_seen:
                    raise ValueError(
                        "Only one channel across all monitoring_groups may have priority: primary "
                        f"(found a second one: {channel['id']!r})."
                    )
                primary_seen = True

            route = (str(channel["talkgroup_id"]), channel["system_name"])
            if route in seen_routes:
                raise ValueError(
                    f"talkgroup_id {channel['talkgroup_id']!r} (system_name={channel['system_name']!r}) "
                    f"is claimed by more than one monitoring_groups channel."
                )
            seen_routes.add(route)


def _is_bool(v) -> bool:
    return isinstance(v, bool)


def _is_str(v) -> bool:
    return isinstance(v, str)


def _is_nonempty_str(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def _is_capture_mode(v) -> bool:
    return isinstance(v, str) and v in _VALID_CAPTURE_MODES


def _is_str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(i, str) for i in v)


def _int_range(lo: int | None = None, hi: int | None = None):
    def check(v) -> bool:
        if isinstance(v, bool) or not isinstance(v, int):
            return False
        if lo is not None and v < lo:
            return False
        if hi is not None and v > hi:
            return False
        return True

    return check


# Every dotted key api_save_preferences' `scalars` payload is allowed to set,
# and what a valid value looks like. An unrecognized key is left unchecked
# here (not this validator's job -- configedit._set_path already tolerates
# unknown/future keys); this only rejects a *known* key holding a value the
# rest of the app can't use (e.g. a string where a port number is expected).
_SCALAR_SCHEMA: dict[str, tuple] = {
    "paths.recordings_dir": (_is_nonempty_str, "a non-empty path"),
    "paths.logs_dir": (_is_nonempty_str, "a non-empty path"),
    "capture.plugin": (_is_nonempty_str, "a non-empty string"),
    "capture.mode": (_is_capture_mode, f"one of {sorted(_VALID_CAPTURE_MODES)}"),
    "capture.auto_launch": (_is_bool, "true or false"),
    "capture.executable": (_is_str, "a string"),
    "capture.arguments": (_is_str_list, "a list of strings"),
    "capture.restart_on_exit": (_is_bool, "true or false"),
    "capture.restart_delay_seconds": (_int_range(0), "a non-negative integer"),
    "whisper.model": (_is_nonempty_str, "a non-empty string"),
    "whisper.device": (_is_nonempty_str, "a non-empty string"),
    "whisper.compute_type": (_is_nonempty_str, "a non-empty string"),
    "whisper.beam_size": (_int_range(1), "an integer >= 1"),
    "whisper.vad_filter": (_is_bool, "true or false"),
    "logging.active_window_seconds": (_int_range(0), "a non-negative integer"),
    "logging.header_silence_minutes": (_int_range(0), "a non-negative integer"),
    "logging.show_radio_id": (_is_bool, "true or false"),
    "logging.hallucination_phrases": (_is_str_list, "a list of strings"),
    "logging.sdrtrunk_playlist_path": (_is_str, "a string"),
    "notifications.enabled": (_is_bool, "true or false"),
    "notifications.ntfy.server": (_is_str, "a string"),
    "notifications.ntfy.topic": (_is_str, "a string"),
    "notifications.telegram.enabled": (_is_bool, "true or false"),
    "notifications.telegram.bot_token": (_is_str, "a string"),
    "notifications.telegram.chat_id": (_is_str, "a string"),
    "notifications.email.enabled": (_is_bool, "true or false"),
    "notifications.email.smtp_host": (_is_str, "a string"),
    "notifications.email.smtp_port": (_int_range(1, 65535), "an integer between 1 and 65535"),
    "notifications.email.use_tls": (_is_bool, "true or false"),
    "notifications.email.username": (_is_str, "a string"),
    "notifications.email.password": (_is_str, "a string"),
    "notifications.email.from": (_is_str, "a string"),
    "notifications.email.to": (_is_str, "a string"),
    "dashboard.host": (_is_nonempty_str, "a non-empty string"),
    "dashboard.port": (_int_range(1, 65535), "an integer between 1 and 65535"),
    "dashboard.page_size": (_int_range(1), "an integer >= 1"),
    "dashboard.trusted_proxy_hops": (_int_range(0, 8), "an integer between 0 and 8"),
    "dashboard.max_request_bytes": (_int_range(1024), "an integer >= 1024"),
    "debug.show_console": (_is_bool, "true or false"),
    "auth.enabled": (_is_bool, "true or false"),
    "features.map_enabled": (_is_bool, "true or false"),
    "features.editing_enabled": (_is_bool, "true or false"),
    "features.personnel_enabled": (_is_bool, "true or false"),
    "features.viewers_can_edit_radios": (_is_bool, "true or false"),
    "features.audio_output_enabled": (_is_bool, "true or false"),
    "reliability.low_disk_mb": (_int_range(64), "an integer >= 64"),
    "reliability.max_transcription_retries": (_int_range(0, 20), "an integer between 0 and 20"),
    "reliability.retry_base_seconds": (_int_range(1), "an integer >= 1"),
    "reliability.shutdown_drain_seconds": (_int_range(0, 3600), "an integer between 0 and 3600"),
    "retention.audio_days": (_int_range(0), "a non-negative integer"),
    "retention.transcript_days": (_int_range(0), "a non-negative integer"),
    "retention.logs_days": (_int_range(0), "a non-negative integer"),
    "retention.exports_days": (_int_range(0), "a non-negative integer"),
    "retention.audit_days": (_int_range(0), "a non-negative integer"),
}

_VALID_RULE_MATCH_TYPES = {"all", "talkgroup", "keyword"}


def validate_scalars(updates: dict) -> None:
    """Validate a {"dotted.key": value} scalar-update dict (the shape
    api_save_preferences' `scalars` field uses) against _SCALAR_SCHEMA.
    Raises ValueError listing every problem found -- not just the first --
    so a bad save can be corrected in one round trip instead of one field
    per request."""
    errors = []
    for key, value in updates.items():
        check = _SCALAR_SCHEMA.get(key)
        if check is None:
            continue
        predicate, description = check
        if not predicate(value):
            errors.append(f"{key} must be {description} (got {value!r})")
    if errors:
        raise ValueError("; ".join(errors))


def validate_talkgroups(mapping) -> None:
    if not isinstance(mapping, dict):
        raise ValueError("talkgroups must be a mapping of talkgroup id to display name.")
    for talkgroup_id, name in mapping.items():
        try:
            int(talkgroup_id)
        except (TypeError, ValueError):
            raise ValueError(f"talkgroups: {talkgroup_id!r} is not a valid talkgroup id.")
        if not isinstance(name, str):
            raise ValueError(f"talkgroups: the name for {talkgroup_id!r} must be a string.")


def validate_team_talkgroups(ids) -> None:
    if not isinstance(ids, list):
        raise ValueError("team_talkgroups must be a list of talkgroup ids.")
    for talkgroup_id in ids:
        try:
            int(talkgroup_id)
        except (TypeError, ValueError):
            raise ValueError(f"team_talkgroups: {talkgroup_id!r} is not a valid talkgroup id.")


def validate_notification_rules(rules) -> None:
    if not isinstance(rules, list):
        raise ValueError("notification_rules must be a list.")
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"notification_rules[{i}] must be an object.")
        if "name" in rule and not isinstance(rule["name"], str):
            raise ValueError(f"notification_rules[{i}].name must be a string.")
        if "enabled" in rule and not isinstance(rule["enabled"], bool):
            raise ValueError(f"notification_rules[{i}].enabled must be true or false.")
        match = rule.get("match", "all")
        if match not in _VALID_RULE_MATCH_TYPES:
            raise ValueError(
                f"notification_rules[{i}].match must be one of {sorted(_VALID_RULE_MATCH_TYPES)} (got {match!r})."
            )
        if "keywords" in rule and not _is_str_list(rule["keywords"]):
            raise ValueError(f"notification_rules[{i}].keywords must be a list of strings.")
        if "talkgroups" in rule and not isinstance(rule["talkgroups"], list):
            raise ValueError(f"notification_rules[{i}].talkgroups must be a list.")


def load_config(path: str) -> dict:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if not isinstance(cfg, dict):
        raise ValueError("Configuration root must be a YAML mapping.")
    version = cfg.get("config_version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("config_version must be a positive integer.")
    if version > CONFIG_VERSION:
        raise ValueError(
            f"Configuration version {version} is newer than this RadioScribe build supports ({CONFIG_VERSION})."
        )
    cfg["config_version"] = CONFIG_VERSION

    if "capture" not in cfg and "sdrtrunk" in cfg:
        log.warning(
            "config.yaml uses the old 'sdrtrunk:' section -- rename it to 'capture:' and add "
            "'plugin: sdrtrunk' (see CHANGELOG.md v2.0.0). Using it as-is for now."
        )
        cfg["capture"] = {"plugin": "sdrtrunk", **cfg["sdrtrunk"]}

    capture_cfg = cfg.get("capture")
    if not isinstance(capture_cfg, dict):
        raise ValueError("capture must be a mapping.")
    capture_cfg.setdefault("mode", "file")
    if not _is_capture_mode(capture_cfg["mode"]):
        raise ValueError(f"capture.mode must be one of {sorted(_VALID_CAPTURE_MODES)}.")

    # Sections added after initial release -- fill in defaults for an
    # upgrading install's config.yaml that predates them, so templates that
    # reference e.g. cfg.auth.enabled directly (not via .get()) don't raise
    # on a plain dict-access chain that's missing a level. A section present
    # in the YAML but left blank (e.g. "debug:" with nothing under it) parses
    # to None, which dict.setdefault() would NOT replace (the key already
    # exists) -- so section() below treats an explicit None the same as a
    # missing key.
    def section(key: str, default):
        if cfg.get(key) is None:
            cfg[key] = default
        return cfg[key]

    section("debug", {}).setdefault("show_console", False)
    section("auth", {}).setdefault("enabled", False)
    dashboard_cfg = section("dashboard", {})
    dashboard_cfg.setdefault("host", "127.0.0.1")
    dashboard_cfg.setdefault("port", 8420)
    dashboard_cfg.setdefault("page_size", 50)
    dashboard_cfg.setdefault("trusted_proxy_hops", 0)
    dashboard_cfg.setdefault("max_request_bytes", 1_048_576)
    features = section("features", {})
    features.setdefault("map_enabled", False)
    features.setdefault("editing_enabled", False)
    features.setdefault("personnel_enabled", False)
    features.setdefault("audio_output_enabled", False)
    logging_cfg = section("logging", {})
    logging_cfg.setdefault("sdrtrunk_playlist_path", "")
    logging_cfg.setdefault("team_talkgroups", [])

    monitoring_groups = section("monitoring_groups", [])
    validate_monitoring_groups(monitoring_groups)
    section("transcription", {}).setdefault("max_secondary_wait_seconds", 60)
    reliability_cfg = section("reliability", {})
    reliability_cfg.setdefault("low_disk_mb", 1024)
    reliability_cfg.setdefault("max_transcription_retries", 3)
    reliability_cfg.setdefault("retry_base_seconds", 5)
    reliability_cfg.setdefault("shutdown_drain_seconds", 30)
    retention_cfg = section("retention", {})
    for key in ("audio_days", "transcript_days", "logs_days", "exports_days", "audit_days"):
        retention_cfg.setdefault(key, 0)

    # Alert channels beyond the original ntfy block -- setdefault so configs
    # written before these existed still render/save without KeyError.
    notif_cfg = section("notifications", {})
    notif_cfg.setdefault("enabled", False)
    notif_cfg.setdefault("ntfy", {})
    telegram_cfg = notif_cfg.setdefault("telegram", {})
    telegram_cfg.setdefault("enabled", False)
    telegram_cfg.setdefault("bot_token", "")
    telegram_cfg.setdefault("chat_id", "")
    email_cfg = notif_cfg.setdefault("email", {})
    email_cfg.setdefault("enabled", False)
    email_cfg.setdefault("smtp_host", "")
    email_cfg.setdefault("smtp_port", 587)
    email_cfg.setdefault("use_tls", True)
    email_cfg.setdefault("username", "")
    email_cfg.setdefault("password", "")
    email_cfg.setdefault("from", "")
    email_cfg.setdefault("to", "")

    # Deployment secrets may live outside config.yaml. Environment values
    # deliberately override YAML so a checked-in/template config can contain
    # only empty placeholders.
    for dotted_key, env_name in _SECRET_ENV_VARS.items():
        value = os.environ.get(env_name)
        if value is None:
            continue
        target = cfg
        parts = dotted_key.split(".")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value

    base_dir = config_path.parent.resolve()

    def resolve(p: str) -> str:
        pp = Path(p)
        return str(pp if pp.is_absolute() else (base_dir / pp).resolve())

    for key in ("recordings_dir", "logs_dir", "db_path", "whisper_model_dir"):
        cfg["paths"][key] = resolve(cfg["paths"][key])

    return cfg
