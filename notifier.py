"""ntfy push notifications, sent via stdlib urllib so no extra HTTP dependency
is required (kept minimal for restrictive/proxied networks)."""

import logging
import urllib.request
from urllib.error import URLError

log = logging.getLogger("radioscribe.notifier")


def _rule_matches(rule: dict, talkgroup_id: str, transcript: str) -> bool:
    if not rule.get("enabled", True):
        return False

    match = rule.get("match", "all")
    if match == "all":
        return True
    if match == "talkgroup":
        return str(talkgroup_id) in {str(t) for t in rule.get("talkgroups", [])}
    if match == "keyword":
        lowered = transcript.lower()
        return any(kw.lower() in lowered for kw in rule.get("keywords", []))
    return False


def maybe_notify(notif_cfg: dict, talkgroup_name: str, talkgroup_id: str, transcript: str) -> None:
    if not notif_cfg.get("enabled"):
        return

    for rule in notif_cfg.get("rules", []):
        if _rule_matches(rule, talkgroup_id, transcript):
            _send(notif_cfg["ntfy"], talkgroup_name, transcript)
            return


def _ascii_title(talkgroup_name: str) -> str:
    """HTTP headers must be latin-1; fall back to a plain title if the
    talkgroup name contains characters that won't survive that encoding."""
    try:
        talkgroup_name.encode("latin-1")
        return talkgroup_name
    except UnicodeEncodeError:
        return "RadioScribe Alert"


def _send(ntfy_cfg: dict, talkgroup_name: str, transcript: str) -> None:
    url = f"{ntfy_cfg['server'].rstrip('/')}/{ntfy_cfg['topic']}"
    body = transcript.encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Title": _ascii_title(talkgroup_name)},
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except URLError as exc:
        log.warning("ntfy push failed: %s", exc)
