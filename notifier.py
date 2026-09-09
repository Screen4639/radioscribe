"""Alert delivery -- when a call matches a notification rule, fan it out to
every channel the user has turned on.

Channels supported: ntfy push (original), Telegram bot messages, and email
via SMTP. All three use only the standard library (urllib / smtplib) so no
extra HTTP dependency is required -- deliberately kept minimal for
restrictive/proxied networks. Adding another webhook-style channel (e.g.
Discord) later is a small drop-in: write a `_send_<name>` and add one line
to `_dispatch`.

Each channel is guarded independently: one channel failing (bad token,
SMTP down) logs a warning and never blocks the others or the pipeline.
"""

import logging
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage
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
            _dispatch(notif_cfg, talkgroup_name, transcript)
            return  # one match is enough; don't send duplicates for overlapping rules


def notify_system_alert(notif_cfg: dict, title: str, body: str) -> None:
    """Send an operational alert (startup failure, heartbeat stall, etc.)
    straight to every enabled channel, bypassing the call-matching rules
    above -- these aren't calls, they're alerts about RadioScribe itself,
    and should always go out whenever notifications are configured."""
    if not notif_cfg.get("enabled"):
        return
    _dispatch(notif_cfg, title, body)


def _dispatch(notif_cfg: dict, title: str, body: str) -> None:
    """Send the alert to every enabled channel. Each is isolated so one
    misconfigured channel can't suppress the others."""
    ntfy_cfg = notif_cfg.get("ntfy") or {}
    if ntfy_cfg.get("server") and ntfy_cfg.get("topic"):
        _guarded("ntfy", _send_ntfy, ntfy_cfg, title, body)

    telegram_cfg = notif_cfg.get("telegram") or {}
    if telegram_cfg.get("enabled") and telegram_cfg.get("bot_token") and telegram_cfg.get("chat_id"):
        _guarded("telegram", _send_telegram, telegram_cfg, title, body)

    email_cfg = notif_cfg.get("email") or {}
    if email_cfg.get("enabled") and email_cfg.get("smtp_host") and email_cfg.get("to"):
        _guarded("email", _send_email, email_cfg, title, body)


def _guarded(name: str, fn, cfg: dict, title: str, body: str) -> None:
    try:
        fn(cfg, title, body)
    except Exception as exc:  # noqa: BLE001 -- a bad channel must never break the pipeline
        log.warning("%s alert failed: %s", name, exc)


def _ascii_title(title: str) -> str:
    """HTTP headers must be latin-1; fall back to a plain title if the
    talkgroup name contains characters that won't survive that encoding."""
    try:
        title.encode("latin-1")
        return title
    except UnicodeEncodeError:
        return "RadioScribe Alert"


def _send_ntfy(ntfy_cfg: dict, title: str, body: str) -> None:
    server = ntfy_cfg["server"].rstrip("/")
    # The server is operator-supplied config; keep urlopen off file:// and
    # other local-handler schemes even if it is set to something odd.
    if not server.startswith(("http://", "https://")):
        raise RuntimeError(f"ntfy server must be an http(s) URL, got {server!r}")
    url = f"{server}/{ntfy_cfg['topic']}"
    req = urllib.request.Request(
        url,
        data=body.encode("utf-8"),
        method="POST",
        headers={"Title": _ascii_title(title)},
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except URLError as exc:
        raise RuntimeError(str(exc)) from exc


def _send_telegram(tg_cfg: dict, title: str, body: str) -> None:
    """Telegram Bot API sendMessage. bot_token comes from @BotFather; chat_id
    is the numeric id of the person/group the bot posts to."""
    url = f"https://api.telegram.org/bot{tg_cfg['bot_token']}/sendMessage"
    text = f"\U0001f6a8 {title}\n{body}" if title else body
    data = urllib.parse.urlencode({
        "chat_id": str(tg_cfg["chat_id"]),
        "text": text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except URLError as exc:
        raise RuntimeError(str(exc)) from exc


def _send_email(email_cfg: dict, title: str, body: str) -> None:
    """Plain SMTP with optional STARTTLS. `to` may be one address or several
    separated by commas/whitespace. `from` defaults to the login username."""
    recipients = [addr for addr in email_cfg["to"].replace(",", " ").split() if addr]
    if not recipients:
        return

    msg = EmailMessage()
    msg["Subject"] = f"RadioScribe: {title}" if title else "RadioScribe Alert"
    msg["From"] = email_cfg.get("from") or email_cfg.get("username") or "radioscribe@localhost"
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)

    host = email_cfg["smtp_host"]
    port = int(email_cfg.get("smtp_port", 587))
    with smtplib.SMTP(host, port, timeout=15) as server:
        if email_cfg.get("use_tls", True):
            server.starttls()
        username = email_cfg.get("username")
        password = email_cfg.get("password")
        if username and password:
            server.login(username, password)
        server.send_message(msg)
