"""RadioScribe web dashboard: live transcript feed + searchable history.

Reads the same SQLite database radioscribe.py writes to. Run this as its own
process (`python webapp.py`) alongside the transcription pipeline.
"""

import argparse
import logging
import logging.handlers
import re
import secrets
import sqlite3
import string
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from io import BytesIO
from pathlib import Path

from flask import Flask, Response, g, jsonify, make_response, redirect, render_template, request, send_file, session, url_for

import auth
import changelog
import configedit
import historyexport
import livecontrol
import logstore
import modeldownload
import personnel
import pidlock
import proclaunch
import scanjobs
import sdrtrunk_aliases
import sessions
import whisper_models
from rsconfig import get_version, load_config

DAILY_LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.log$")

log = logging.getLogger("radioscribe.webapp")
app = Flask(__name__)


@app.errorhandler(sqlite3.Error)
def handle_db_error(exc):
    log.exception("Database error handling %s", request.path)
    return jsonify(error="database temporarily unavailable"), 503


@app.route("/static/sw.js")
def service_worker():
    """Overrides Flask's generic static handler for this one file so the
    shell cache name can be tied to the running VERSION -- without this, the
    service worker's cache name never changes between releases, so once a
    browser caches app.js/style.css it keeps serving that exact copy forever,
    even after the server has a newer version (confirmed: this is why a UI
    update can appear to "not load" for an existing visitor)."""
    path = Path(__file__).resolve().parent / "static" / "sw.js"
    body = path.read_text(encoding="utf-8").replace("__CACHE_VERSION__", get_version())
    resp = Response(body, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def get_conn():
    if "conn" not in g:
        g.conn = logstore.connect(app.config["RS_CONFIG"]["paths"]["db_path"])
    return g.conn


@app.teardown_appcontext
def close_conn(_exc):
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


@app.context_processor
def inject_display_settings():
    logging_cfg = app.config["RS_CONFIG"]["logging"]
    features_cfg = app.config["RS_CONFIG"].get("features", {})
    auth_enabled = bool(app.config["RS_CONFIG"].get("auth", {}).get("enabled", False))
    # Rank-based, not "role == editor" -- an admin session must count as
    # elevated everywhere an editor does (nav links, edit controls, etc.),
    # matching how auth.require_role already treats them on the backend.
    is_elevated = (not auth_enabled) or auth.ROLE_RANK.get(session.get("role"), -1) >= auth.ROLE_RANK["editor"]
    # Personnel view access: editor+ always has it; otherwise only an account
    # individually granted can_view_personnel (Preferences > Accounts) does.
    personnel_access = is_elevated or bool(session.get("personnel_access"))
    viewers_can_edit_radios = bool(features_cfg.get("viewers_can_edit_radios", False))
    return {
        "show_radio_id": logging_cfg.get("show_radio_id", False),
        "active_window_seconds": logging_cfg["active_window_seconds"],
        "header_silence_minutes": logging_cfg["header_silence_minutes"],
        "version": get_version(),
        "auth_enabled": auth_enabled,
        "csrf_token": auth.generate_csrf_token() if auth_enabled else "",
        "current_username": session.get("user") if auth_enabled else None,
        "current_role": session.get("role") if auth_enabled else None,
        "is_elevated": is_elevated,
        "map_enabled": bool(features_cfg.get("map_enabled", False)),
        "editing_enabled": bool(features_cfg.get("editing_enabled", False)) and is_elevated,
        "personnel_enabled": bool(features_cfg.get("personnel_enabled", False)),
        "personnel_access": personnel_access,
        "can_edit_radios": is_elevated or (viewers_can_edit_radios and personnel_access),
        "viewers_can_edit_radios": viewers_can_edit_radios,
        "audio_output_enabled": bool(features_cfg.get("audio_output_enabled", False)),
    }


def _set_device_cookie(resp, device_id: str) -> None:
    """Persist the per-browser device id used for login rate limiting. Not a
    secret (just a random tag), but HttpOnly + a 1-year life keep it stable and
    out of page scripts. Secure flag mirrors the session-cookie decision so it
    behaves the same behind an HTTPS proxy vs. plain LAN."""
    resp.set_cookie(
        "rs_device", device_id,
        max_age=60 * 60 * 24 * 365,
        httponly=True,
        samesite="Lax",
        secure=app.config.get("SESSION_COOKIE_SECURE", False),
    )


@app.route("/login", methods=["GET", "POST"])
def login_page():
    app_root = app.config["RS_APP_ROOT"]
    error = None

    device_id = request.cookies.get("rs_device")
    new_device = not device_id
    if new_device:
        device_id = secrets.token_hex(16)

    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if auth.is_login_blocked(device_id, ip):
            error = "Too many failed attempts. Try again in a few minutes."
        else:
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            try:
                user = auth.verify_login(app_root, username, password)
            except auth.AccountPending:
                error = "This account is still pending approval."
                user = None
            if user:
                auth.clear_login_failures(device_id)
                session.clear()  # never reuse a pre-login session id
                session["user"] = user["username"]
                session["role"] = user["role"]
                session["personnel_access"] = bool(user.get("can_view_personnel", False))
                next_path = request.args.get("next") or url_for("live")
                resp = redirect(next_path)
                if new_device:
                    _set_device_cookie(resp, device_id)
                return resp
            if error is None:
                auth.record_login_failure(device_id, ip)
                error = "Invalid username or password."

    resp = make_response(render_template("login.html", error=error))
    if new_device:
        _set_device_cookie(resp, device_id)
    return resp


@app.route("/register", methods=["GET", "POST"])
def register_page():
    if not app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
        return redirect(url_for("live"))

    app_root = app.config["RS_APP_ROOT"]
    error = None
    message = None

    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if auth.is_registration_rate_limited(ip):
            error = "Too many requests. Try again later."
        else:
            auth.record_registration_attempt(ip)
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            if not username or len(password) < 8:
                error = "Username and a password of at least 8 characters are required."
            else:
                try:
                    auth.register_user(app_root, username, password)
                    message = "Request submitted. An admin needs to approve your account before you can log in."
                except ValueError:
                    error = "That username is already taken."

    return render_template("register.html", error=error, message=message)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login_page"))


@app.route("/")
def live():
    conn = get_conn()
    logging_cfg = app.config["RS_CONFIG"]["logging"]
    recent = logstore.get_recent_calls(conn, limit=100)
    display = logstore.compute_display(
        recent, logging_cfg["active_window_seconds"], logging_cfg["header_silence_minutes"]
    )
    last_id = display[-1]["id"] if display else 0
    return render_template("live.html", calls=display, last_id=last_id)


@app.route("/api/live")
def api_live():
    conn = get_conn()
    logging_cfg = app.config["RS_CONFIG"]["logging"]
    since_id = request.args.get("since_id", type=int, default=0)

    prev_row = conn.execute(
        "SELECT * FROM calls WHERE id = ?", (since_id,)
    ).fetchone()
    new_rows = logstore.get_calls_since(conn, since_id)
    display = logstore.compute_display(
        new_rows,
        logging_cfg["active_window_seconds"],
        logging_cfg["header_silence_minutes"],
        prev_row=prev_row,
    )
    return jsonify(calls=display, last_id=display[-1]["id"] if display else since_id)


@app.route("/api/audio/<int:call_id>")
def api_audio(call_id):
    """Serves a single call's recorded clip -- no require_role, just the
    blanket login gate, so viewer/editor/admin can all listen. Only
    reachable at all when features.audio_output_enabled is on (the Live
    page doesn't render any player/toggle otherwise, and nothing stops a
    hand-crafted request either, but there's nothing sensitive being
    guarded here beyond the same login wall every other route already has)."""
    conn = get_conn()
    row = conn.execute("SELECT audio_file FROM calls WHERE id = ?", (call_id,)).fetchone()
    if not row:
        return jsonify(error="No such call."), 404

    recordings_dir = Path(app.config["RS_CONFIG"]["paths"]["recordings_dir"]).resolve()
    audio_path = (recordings_dir / row["audio_file"]).resolve()
    if audio_path.parent != recordings_dir or not audio_path.is_file():
        return jsonify(error="Audio file not found."), 404

    return send_file(audio_path, conditional=True)


@app.route("/history")
def history():
    conn = get_conn()
    talkgroups = logstore.distinct_talkgroups(conn)
    assigned_names = logstore.distinct_assigned_names(conn)
    return render_template("history.html", talkgroups=talkgroups, assigned_names=assigned_names)


@app.route("/api/history")
def api_history():
    conn = get_conn()
    page_size = app.config["RS_CONFIG"]["dashboard"].get("page_size", 50)

    rows, total = logstore.search_calls(
        conn,
        date=request.args.get("date") or None,
        talkgroup_id=request.args.get("talkgroup") or None,
        keyword=request.args.get("keyword") or None,
        person=request.args.get("person") or None,
        page=request.args.get("page", type=int, default=1),
        page_size=page_size,
    )
    logging_cfg = app.config["RS_CONFIG"]["logging"]
    # Newest-first for display; grouping headers are computed in that same order.
    display = logstore.compute_display(
        list(reversed(rows)), logging_cfg["active_window_seconds"], logging_cfg["header_silence_minutes"]
    )
    display.reverse()
    return jsonify(calls=display, total=total, page_size=page_size)


@app.route("/api/calls/<int:call_id>/edit", methods=["POST"])
@auth.require_role("editor")
def api_edit_call(call_id):
    if not app.config["RS_CONFIG"].get("features", {}).get("editing_enabled", False):
        return jsonify(error="Editing is turned off in Preferences."), 403

    body = request.get_json(force=True, silent=True) or {}
    ok = logstore.update_call(get_conn(), call_id, transcript=body.get("transcript"), notes=body.get("notes"))
    if not ok:
        return jsonify(error="No such call."), 404

    row = get_conn().execute("SELECT edited FROM calls WHERE id = ?", (call_id,)).fetchone()
    return jsonify(message="Saved.", edited=bool(row["edited"]))


@app.route("/api/history/export.pdf")
def api_history_export_pdf():
    conn = get_conn()
    rows = logstore.search_calls_all(
        conn,
        date=request.args.get("date") or None,
        talkgroup_id=request.args.get("talkgroup") or None,
        keyword=request.args.get("keyword") or None,
        person=request.args.get("person") or None,
    )
    logging_cfg = app.config["RS_CONFIG"]["logging"]
    display = logstore.compute_display(
        rows, logging_cfg["active_window_seconds"], logging_cfg["header_silence_minutes"]
    )
    pdf_bytes = historyexport.build_pdf(display)

    filename = f"radioscribe-history-{datetime.now().strftime('%Y%m%d-%H%M%S')}.pdf"
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


def _db_dir() -> Path:
    return Path(app.config["RS_CONFIG"]["paths"]["db_path"]).parent


def _logs_dir() -> Path:
    return Path(app.config["RS_CONFIG"]["paths"]["logs_dir"])


def _show_console() -> bool:
    return bool(app.config["RS_CONFIG"].get("debug", {}).get("show_console", False))


_CHANGELOG_CHECK_URL = "https://raw.githubusercontent.com/Screen4639/radioscribe/main/CHANGELOG.md"
_REPO_URL = "https://github.com/Screen4639/radioscribe"


def _version_tuple(version: str) -> tuple:
    parts = []
    for part in version.strip().split("."):
        try:
            parts.append(int(part))
        except ValueError:
            break
    return tuple(parts)


@app.route("/api/version-history")
def api_version_history():
    """Powers the sidebar's Version History dialog: merges this install's
    own CHANGELOG.md (always available, reflects what's actually installed)
    with the latest CHANGELOG.md on GitHub (best-effort -- shows release
    notes for versions not yet pulled, but degrades to local-only if
    offline)."""
    current = get_version()
    local_path = Path(__file__).resolve().parent / "CHANGELOG.md"
    local_text = local_path.read_text(encoding="utf-8") if local_path.exists() else ""
    merged = {entry["version"]: entry for entry in changelog.parse_entries(local_text)}

    checked_remote = False
    try:
        req = urllib.request.Request(_CHANGELOG_CHECK_URL, headers={"User-Agent": "RadioScribe"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            remote_text = resp.read().decode("utf-8")
        checked_remote = True
        for entry in changelog.parse_entries(remote_text):
            merged.setdefault(entry["version"], entry)  # local copy wins if both have it
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass

    entries = sorted(merged.values(), key=lambda e: _version_tuple(e["version"]), reverse=True)
    for entry in entries:
        entry["current"] = entry["version"] == current

    latest = entries[0]["version"] if entries else current
    return jsonify(
        current=current,
        latest=latest,
        up_to_date=_version_tuple(current) >= _version_tuple(latest),
        checked_remote=checked_remote,
        repo_url=_REPO_URL,
        entries=entries,
    )


def _enumerate_drives() -> list:
    drives = []
    for letter in string.ascii_uppercase:
        drive = f"{letter}:\\"
        if Path(drive).exists():
            drives.append({"name": drive, "path": drive})
    return drives


def _reload_config() -> None:
    """Re-read config.yaml from disk into the in-memory cache, so a
    Preferences save takes effect for this dashboard process (dashboard
    display settings, paths used by /api/browse's default, etc.) without
    needing to restart webapp.py. Does NOT affect an already-running
    radioscribe.py, which holds its own config in memory for its whole
    run -- that still needs a Restart Live Watcher click."""
    app.config["RS_CONFIG"] = load_config(app.config["RS_CONFIG_PATH"])


def _autostart_registered() -> bool:
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-ScheduledTask -TaskName 'RadioScribe Pipeline' -ErrorAction SilentlyContinue) -ne $null"],
            capture_output=True, text=True, timeout=15,
            creationflags=proclaunch.creation_flags(False),
        )
        return result.stdout.strip().lower() == "true"
    except (OSError, subprocess.TimeoutExpired):
        return False


@app.route("/preferences")
@auth.require_role("editor")
def preferences_page():
    accounts = auth.load_users(app.config["RS_APP_ROOT"])
    return render_template(
        "preferences.html", cfg=app.config["RS_CONFIG"],
        accounts=[
            {"username": u["username"], "role": u["role"], "can_view_personnel": u.get("can_view_personnel", False)}
            for u in accounts if u.get("enabled", True)
        ],
        pending_accounts=[{"username": u["username"], "role": u["role"]} for u in accounts if not u.get("enabled", True)],
    )


_PATH_KEYS = ("paths.recordings_dir", "paths.logs_dir")

# Sections radioscribe.py (the live watcher) reads at startup and keeps in
# memory for its whole run -- a change here needs a live-watcher restart to
# take effect. dashboard/features/auth/debug are dashboard-only and don't
# need one.
_LIVE_WATCHER_SCALAR_PREFIXES = ("paths.", "capture.", "whisper.", "logging.", "notifications.")


def _get_dotted(data: dict, dotted_key: str):
    node = data
    for part in dotted_key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _live_watcher_restart_needed(old_cfg: dict, body: dict) -> bool:
    scalars = body.get("scalars") or {}
    for key, value in scalars.items():
        if key.startswith(_LIVE_WATCHER_SCALAR_PREFIXES) and _get_dotted(old_cfg, key) != value:
            return True

    talkgroups = body.get("talkgroups")
    if talkgroups is not None:
        old = {str(k): str(v) for k, v in (old_cfg.get("logging", {}).get("talkgroups") or {}).items()}
        new = {str(k): str(v) for k, v in talkgroups.items()}
        if old != new:
            return True

    rules = body.get("notification_rules")
    if rules is not None and rules != (old_cfg.get("notifications", {}).get("rules") or []):
        return True

    team_talkgroups = body.get("team_talkgroups")
    if team_talkgroups is not None:
        old = sorted(str(i) for i in (old_cfg.get("logging", {}).get("team_talkgroups") or []))
        new = sorted(str(i) for i in team_talkgroups)
        if old != new:
            return True

    return False


def _model_download_needed(old_cfg: dict, body: dict) -> bool:
    """True when this save changes whisper.model to something that isn't
    downloaded yet -- radioscribe.py's live/batch modes never download on
    their own (see radioscribe.py's load_whisper_model), so a restart after
    a change like this would otherwise just fail with a clear-but-avoidable
    error instead of the dashboard offering "Download now" up front."""
    scalars = body.get("scalars") or {}
    if "whisper.model" not in scalars:
        return False
    new_model = scalars["whisper.model"]
    if new_model == _get_dotted(old_cfg, "whisper.model"):
        return False
    return not whisper_models.is_model_cached(new_model, old_cfg["paths"]["whisper_model_dir"])


@app.route("/api/sdrtrunk-aliases/preview")
@auth.require_role("editor")
def api_sdrtrunk_aliases_preview():
    path = request.args.get("path") or app.config["RS_CONFIG"]["logging"].get("sdrtrunk_playlist_path", "")
    if not path:
        return jsonify(error="No SDRTrunk playlist path given."), 400

    try:
        aliases = sdrtrunk_aliases.parse_playlist(path)
    except (OSError, ET.ParseError) as exc:
        return jsonify(error=f"Couldn't read that playlist file: {exc}"), 400

    existing = app.config["RS_CONFIG"]["logging"].get("talkgroups", {}) or {}
    existing = {str(k): v for k, v in existing.items()}
    heard = {row["talkgroup_id"] for row in logstore.distinct_talkgroups(get_conn()) if row["talkgroup_id"]}
    relevant_ids = set(existing.keys()) | heard

    matches = []
    for talkgroup_id in relevant_ids:
        proposed = aliases.get(talkgroup_id)
        if not proposed:
            continue
        current = existing.get(talkgroup_id)
        if proposed == current:
            continue
        matches.append({"talkgroup_id": talkgroup_id, "current_name": current, "proposed_name": proposed})

    matches.sort(key=lambda m: int(m["talkgroup_id"]) if m["talkgroup_id"].isdigit() else 0)
    return jsonify(matches=matches, total_aliases_parsed=len(aliases))


@app.route("/api/preferences", methods=["POST"])
@auth.require_role("editor")
def api_save_preferences():
    body = request.get_json(force=True, silent=True) or {}
    config_path = app.config["RS_CONFIG_PATH"]
    restart_needed = _live_watcher_restart_needed(app.config["RS_CONFIG"], body)
    download_needed = _model_download_needed(app.config["RS_CONFIG"], body)

    try:
        scalars = body.get("scalars")
        if scalars:
            # The folder-browser fills path fields with Path.__str__()'s
            # backslash form on Windows -- normalize to forward slashes,
            # matching this project's documented config.yaml convention
            # ("use forward slashes even on Windows") and what the old
            # set_recordings_dir used to do.
            for key in _PATH_KEYS:
                if key in scalars and isinstance(scalars[key], str):
                    scalars[key] = scalars[key].replace("\\", "/")

            if scalars.get("auth.enabled") is True and not app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
                elevated = [u for u in auth.load_users(app.config["RS_APP_ROOT"]) if auth.ROLE_RANK.get(u["role"], -1) >= auth.ROLE_RANK["editor"]]
                if not elevated:
                    return jsonify(error="Create at least one editor or admin account below before turning login on -- "
                                          "otherwise nobody could log back in."), 400

            configedit.update_scalars(config_path, scalars)

        talkgroups = body.get("talkgroups")
        if talkgroups is not None:
            configedit.set_talkgroups(config_path, talkgroups)

        rules = body.get("notification_rules")
        if rules is not None:
            configedit.set_notification_rules(config_path, rules)

        team_talkgroups = body.get("team_talkgroups")
        if team_talkgroups is not None:
            configedit.set_team_talkgroups(config_path, team_talkgroups)
    except (OSError, ValueError, KeyError) as exc:
        return jsonify(error=f"Failed to save: {exc}"), 500

    _reload_config()
    live_watcher_running = bool(pidlock.read_running_pid(_db_dir() / "live.pid"))
    if download_needed:
        message = "Preferences saved. The new Whisper model isn't downloaded yet -- download it before restarting."
    elif restart_needed and live_watcher_running:
        message = "Preferences saved. Some changes need the live watcher restarted to take effect."
    elif restart_needed:
        message = "Preferences saved. These changes will take effect next time the live watcher starts."
    else:
        message = "Preferences saved."
    return jsonify(
        message=message,
        restart_recommended=restart_needed,
        download_needed=download_needed,
        live_watcher_running=live_watcher_running,
    )


@app.route("/api/accounts")
@auth.require_role("editor")
def api_accounts_list():
    users = auth.load_users(app.config["RS_APP_ROOT"])
    return jsonify(accounts=[{"username": u["username"], "role": u["role"], "enabled": u.get("enabled", True)} for u in users])


@app.route("/api/accounts", methods=["POST"])
@auth.require_role("editor")
def api_accounts_create():
    body = request.get_json(force=True, silent=True) or {}
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    role = body.get("role")
    if not username or not password or role not in auth.ROLE_RANK:
        return jsonify(error="Username, password, and a valid role are required."), 400
    if len(password) < 8:
        return jsonify(error="Password must be at least 8 characters."), 400
    if role == "admin" and session.get("role") != "admin":
        return jsonify(error="Only admins can create admin accounts."), 403

    try:
        auth.create_user(app.config["RS_APP_ROOT"], username, password, role)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(message=f"Created {role} account '{username}'.")


@app.route("/api/accounts/<username>", methods=["DELETE"])
@auth.require_role("editor")
def api_accounts_delete(username):
    app_root = app.config["RS_APP_ROOT"]
    users = auth.load_users(app_root)
    target = next((u for u in users if u["username"] == username.strip().lower()), None)
    if not target:
        return jsonify(error="No such account."), 404

    if auth.ROLE_RANK.get(target["role"], -1) >= auth.ROLE_RANK["editor"]:
        elevated = [u for u in users if auth.ROLE_RANK.get(u["role"], -1) >= auth.ROLE_RANK["editor"]]
        if len(elevated) <= 1:
            return jsonify(error="Can't delete the last editor/admin account -- create another one first."), 400

    auth.delete_user(app_root, username)
    return jsonify(message=f"Deleted account '{username}'.")


@app.route("/api/accounts/<username>/approve", methods=["POST"])
@auth.require_role("editor")
def api_accounts_approve(username):
    if not auth.approve_user(app.config["RS_APP_ROOT"], username):
        return jsonify(error="No such account."), 404
    return jsonify(message=f"Approved '{username}'.")


@app.route("/api/accounts/<username>/personnel-access", methods=["POST"])
@auth.require_role("editor")
def api_accounts_set_personnel_access(username):
    body = request.get_json(force=True, silent=True) or {}
    allowed = bool(body.get("allowed"))
    if not auth.set_personnel_access(app.config["RS_APP_ROOT"], username, allowed):
        return jsonify(error="No such account."), 404
    return jsonify(message="Granted personnel access." if allowed else "Revoked personnel access.")


@app.route("/api/accounts/<username>/role", methods=["POST"])
@auth.require_role("admin")
def api_accounts_set_role(username):
    body = request.get_json(force=True, silent=True) or {}
    new_role = body.get("role")
    if new_role not in auth.ROLE_RANK:
        return jsonify(error="Invalid role."), 400

    app_root = app.config["RS_APP_ROOT"]
    users = auth.load_users(app_root)
    username = username.strip().lower()
    target = next((u for u in users if u["username"] == username), None)
    if not target:
        return jsonify(error="No such account."), 404

    if auth.ROLE_RANK.get(target["role"], -1) >= auth.ROLE_RANK["editor"] and auth.ROLE_RANK[new_role] < auth.ROLE_RANK["editor"]:
        elevated = [u for u in users if auth.ROLE_RANK.get(u["role"], -1) >= auth.ROLE_RANK["editor"]]
        if len(elevated) <= 1:
            return jsonify(error="Can't demote the last editor/admin account -- promote another account first."), 400

    auth.set_user_role(app_root, username, new_role)
    return jsonify(message=f"Changed {username}'s role to {new_role}.")


@app.route("/sessions")
@auth.require_role("editor")
def sessions_page():
    config_path = app.config["RS_CONFIG_PATH"]
    return render_template(
        "sessions.html",
        session_list=sessions.list_sessions(config_path),
        active_id=sessions.get_active_id(config_path),
        live_watcher_running=bool(pidlock.read_running_pid(_db_dir() / "live.pid")),
        sessions_root=sessions.get_sessions_root(config_path),
    )


@app.route("/api/sessions/root", methods=["POST"])
@auth.require_role("editor")
def api_sessions_set_root():
    body = request.get_json(force=True, silent=True) or {}
    path = (body.get("path") or "").strip()
    if not path or not Path(path).is_dir():
        return jsonify(error="That folder doesn't exist."), 400
    sessions.set_sessions_root(app.config["RS_CONFIG_PATH"], path)
    return jsonify(message="Sessions folder updated.", path=path)


@app.route("/api/sessions", methods=["POST"])
@auth.require_role("editor")
def api_sessions_create():
    body = request.get_json(force=True, silent=True) or {}
    name = (body.get("name") or "").strip()
    base_dir = (body.get("base_dir") or "").strip()
    if not name or not base_dir:
        return jsonify(error="A session name and a folder are both required."), 400

    try:
        session_id = sessions.create_session(app.config["RS_CONFIG_PATH"], name, base_dir)
    except OSError as exc:
        return jsonify(error=f"Couldn't create session: {exc}"), 500
    return jsonify(message=f"Session '{name}' created.", id=session_id)


@app.route("/api/sessions/<session_id>/activate", methods=["POST"])
@auth.require_role("editor")
def api_sessions_activate(session_id):
    db_dir = _db_dir()
    live_pid = pidlock.read_running_pid(db_dir / "live.pid")
    if live_pid:
        return jsonify(error=f"Stop the live watcher (PID {live_pid}) before switching sessions."), 409
    batch_pid = pidlock.read_running_pid(db_dir / "batch.pid")
    if batch_pid:
        return jsonify(error=f"A batch scan (PID {batch_pid}) is running -- wait for it to finish first."), 409

    ok, message = sessions.activate_session(app.config["RS_CONFIG_PATH"], session_id)
    if not ok:
        return jsonify(error=message), 404
    _reload_config()
    return jsonify(message=message)


@app.route("/personnel")
@auth.require_personnel_view()
def personnel_page():
    roster = personnel.load_roster(app.config["RS_APP_ROOT"])
    person_names = {p["id"]: p["name"] for p in roster["personnel"]}
    return render_template("personnel.html", roster=roster, person_names=person_names)


@app.route("/api/personnel", methods=["POST"])
@auth.require_role("editor")
def api_personnel_add():
    body = request.get_json(force=True, silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify(error="A name is required."), 400
    person_id = personnel.add_person(app.config["RS_APP_ROOT"], name, body.get("title") or "")
    return jsonify(message=f"Added '{name}'.", id=person_id)


@app.route("/api/personnel/<person_id>", methods=["DELETE"])
@auth.require_role("editor")
def api_personnel_remove(person_id):
    if not personnel.remove_person(app.config["RS_APP_ROOT"], person_id):
        return jsonify(error="No such person."), 404
    return jsonify(message="Removed.")


@app.route("/api/radios", methods=["POST"])
@auth.require_role("editor")
def api_radios_add():
    body = request.get_json(force=True, silent=True) or {}
    radio_id = (body.get("radio_id") or "").strip()
    kind = body.get("kind")
    team_number = body.get("team_number") or None
    if not radio_id or kind not in ("permanent", "semi_permanent", "temporary"):
        return jsonify(error="A radio ID and a valid kind are required."), 400
    personnel.add_radio(app.config["RS_APP_ROOT"], radio_id, kind, team_number=team_number)
    return jsonify(message=f"Added radio '{radio_id}'.")


@app.route("/api/radios/<radio_id>/team-number", methods=["POST"])
@auth.require_role("editor")
def api_radios_set_team_number(radio_id):
    body = request.get_json(force=True, silent=True) or {}
    if not personnel.set_team_number(app.config["RS_APP_ROOT"], radio_id, body.get("team_number")):
        return jsonify(error="No such radio."), 404
    return jsonify(message="Saved.")


@app.route("/api/radios/<radio_id>", methods=["DELETE"])
@auth.require_role("editor")
def api_radios_remove(radio_id):
    if not personnel.remove_radio(app.config["RS_APP_ROOT"], radio_id):
        return jsonify(error="No such radio."), 404
    return jsonify(message="Removed.")


@app.route("/api/radios/<radio_id>/assign", methods=["POST"])
@auth.require_radio_edit()
def api_radios_assign(radio_id):
    body = request.get_json(force=True, silent=True) or {}
    person_id = body.get("person_id") or None
    guest_name = body.get("guest_name") or None
    if not person_id and not guest_name:
        return jsonify(error="Pick a person or enter a guest name."), 400
    if not personnel.assign_radio(app.config["RS_APP_ROOT"], radio_id, person_id=person_id, guest_name=guest_name):
        return jsonify(error="No such radio."), 404
    return jsonify(message="Assigned.")


@app.route("/api/radios/<radio_id>/return", methods=["POST"])
@auth.require_radio_edit()
def api_radios_return(radio_id):
    if not personnel.return_radio(app.config["RS_APP_ROOT"], radio_id):
        return jsonify(error="No such radio."), 404
    return jsonify(message="Returned to pool.")


@app.route("/api/radios/<radio_id>/reassign", methods=["POST"])
@auth.require_radio_edit()
def api_radios_reassign(radio_id):
    """The deliberate, confirmation-gated path (gated in the UI, not here)
    for changing who a *permanent* radio belongs to."""
    body = request.get_json(force=True, silent=True) or {}
    person_id = (body.get("person_id") or "").strip()
    if not person_id:
        return jsonify(error="Pick a person to reassign this radio to."), 400
    if not personnel.reassign_permanent(app.config["RS_APP_ROOT"], radio_id, person_id):
        return jsonify(error="No such permanent radio."), 404
    return jsonify(message="Reassigned.")


@app.route("/api/autostart/status")
@auth.require_role("editor")
def api_autostart_status():
    return jsonify(registered=_autostart_registered())


@app.route("/api/autostart", methods=["POST"])
@auth.require_role("editor")
def api_autostart():
    body = request.get_json(force=True, silent=True) or {}
    enable = bool(body.get("enabled"))
    script_name = "install_autostart.ps1" if enable else "uninstall_autostart.ps1"
    script_path = Path(__file__).parent / "scripts" / script_name

    try:
        result = subprocess.run(
            ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            capture_output=True, text=True, timeout=30,
            creationflags=proclaunch.creation_flags(False),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return jsonify(error=f"Failed to run {script_name}: {exc}"), 500

    output = (result.stdout + result.stderr).strip()
    if result.returncode != 0:
        return jsonify(error=output or f"{script_name} exited with code {result.returncode}"), 500
    return jsonify(message=output or "Done.", registered=enable)


@app.route("/api/browse")
@auth.require_role("editor")
def api_browse():
    raw_path = request.args.get("path")
    recordings_parent = Path(app.config["RS_CONFIG"]["paths"]["recordings_dir"]).parent

    if raw_path == "__drives__" or (not raw_path and not recordings_parent.exists()):
        return jsonify(path="This PC", parent=None, folders=_enumerate_drives(), is_drive_list=True)

    target = Path(raw_path) if raw_path else recordings_parent

    try:
        if not target.is_dir():
            return jsonify(error=f"Not a folder: {target}"), 400
        entries = sorted((p for p in target.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    except PermissionError:
        return jsonify(error=f"Permission denied: {target}"), 403
    except OSError as exc:
        return jsonify(error=str(exc)), 400

    parent = target.parent
    # At a drive root, Path("C:\\").parent == Path("C:\\") -- navigating "up" from
    # a drive root lists drives instead of looping on the same path.
    parent_value = "__drives__" if parent == target else str(parent)

    return jsonify(
        path=str(target),
        parent=parent_value,
        folders=[{"name": p.name, "path": str(p)} for p in entries],
        is_drive_list=False,
    )


@app.route("/api/scan", methods=["POST"])
@auth.require_role("editor")
def api_scan_start():
    body = request.get_json(force=True, silent=True) or {}
    path = body.get("path")
    if not path or not Path(path).is_dir():
        return jsonify(error="Not a valid folder"), 400

    db_dir = _db_dir()
    running = pidlock.read_running_pid(db_dir / "live.pid")
    if running:
        return jsonify(error=f"The live watcher (PID {running}) is running -- stop it before scanning."), 409

    started, message = scanjobs.start_scan(
        app.config["RS_CONFIG_PATH"], Path(path), bool(body.get("no_stability_check")), db_dir, _logs_dir(),
        show_console=_show_console(),
    )
    if not started:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/scan/status")
@auth.require_role("editor")
def api_scan_status():
    db_dir = _db_dir()
    status = scanjobs.get_status(db_dir, _logs_dir())
    status["live_watcher_running"] = bool(pidlock.read_running_pid(db_dir / "live.pid"))
    return jsonify(status)


@app.route("/api/scan/cancel", methods=["POST"])
@auth.require_role("editor")
def api_scan_cancel():
    return jsonify(cancelled=scanjobs.cancel_scan(_db_dir()))


@app.route("/api/download-model", methods=["POST"])
@auth.require_role("editor")
def api_download_model_start():
    started, message = modeldownload.start_download(
        app.config["RS_CONFIG_PATH"], _db_dir(), _logs_dir(), show_console=_show_console(),
    )
    if not started:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/download-model/status")
@auth.require_role("editor")
def api_download_model_status():
    return jsonify(modeldownload.get_status(_db_dir(), _logs_dir()))


@app.route("/api/restart-live", methods=["POST"])
@auth.require_role("editor")
def api_restart_live():
    ok, message = livecontrol.restart_live(
        app.config["RS_CONFIG_PATH"], _db_dir(), _logs_dir(), show_console=_show_console()
    )
    if not ok:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/stop-live", methods=["POST"])
@auth.require_role("editor")
def api_stop_live():
    ok, message = livecontrol.stop_live(_db_dir())
    if not ok:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/clear-history", methods=["POST"])
@auth.require_role("editor")
def api_clear_history():
    body = request.get_json(force=True, silent=True) or {}
    if not body.get("confirm"):
        return jsonify(error="Confirmation required"), 400

    deleted = logstore.clear_all_calls(get_conn())

    removed_logs = 0
    for f in _logs_dir().glob("*.log"):
        if DAILY_LOG_RE.match(f.name):
            f.unlink()
            removed_logs += 1

    return jsonify(message=f"Cleared {deleted} call(s) and {removed_logs} daily log file(s).")


@app.route("/api/shutdown", methods=["POST"])
@auth.require_role("editor")
def api_shutdown():
    """Shuts down this dashboard process. Two modes:

    - "stop_all" (default): also stops the live watcher and its capture tool
      (e.g. SDRTrunk) -- nothing of RadioScribe's is left running afterward.
      Always "succeeds" from the caller's perspective whether or not a live
      watcher or batch scan happened to be running.
    - "keep_recording": leaves the live watcher and capture tool running
      unattended, closing only the dashboard. Also sets a flag so that if the
      capture tool is later closed manually (with no dashboard left to stop
      it from), the live watcher stops itself instead of relaunching it
      forever per capture.restart_on_exit."""
    body = request.get_json(force=True, silent=True) or {}
    mode = body.get("mode", "stop_all")

    if mode == "keep_recording":
        pidlock.set_no_restart_flag(_db_dir())
        message = "Dashboard shutting down. The live watcher keeps recording in the background."
    else:
        scanjobs.cancel_scan(_db_dir())
        livecontrol.stop_live_if_running(_db_dir())
        message = "Shutting down. Close this tab; relaunch RadioScribe to use it again."

    response = jsonify(message=message)

    def _terminate(_exc=None):
        # sys.exit() only ends this request's worker thread, not the process
        # -- os._exit() is what actually terminates it. Fires once Werkzeug
        # has fully closed this response, so the client reliably gets the
        # confirmation before the process disappears.
        import os
        import threading
        threading.Timer(0.5, os._exit, args=(0,)).start()

    response.call_on_close(_terminate)
    return response


def create_app(config_path: str = "config.yaml") -> Flask:
    app.config["RS_CONFIG"] = load_config(config_path)
    app.config["RS_CONFIG_PATH"] = str(Path(config_path).resolve())
    app_root = Path(app.config["RS_CONFIG_PATH"]).parent
    app.config["RS_APP_ROOT"] = app_root
    app.secret_key = auth.get_or_create_secret_key(app_root)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    sessions.ensure_default_session(app.config["RS_CONFIG_PATH"], app.config["RS_CONFIG"])
    return app


@app.before_request
def _auth_gate():
    # Secure-flag decided per-request from how this request actually arrived
    # (direct TLS, or a reverse proxy terminating TLS in front of us) --
    # correct for both plain-HTTP LAN use and a proxied/tunneled deployment,
    # without a separate config toggle to keep in sync.
    app.config["SESSION_COOKIE_SECURE"] = (
        request.is_secure or request.headers.get("X-Forwarded-Proto", "") == "https"
    )

    if not app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
        return None
    if request.endpoint == "static":
        return None

    if request.method == "POST" and not auth.csrf_valid():
        return jsonify(error="Invalid or missing CSRF token"), 403

    if request.endpoint in ("login_page", "register_page"):
        return None

    if not session.get("user"):
        if request.path.startswith("/api/"):
            return jsonify(error="Login required"), 401
        return redirect(url_for("login_page", next=request.path))
    return None


def add_diagnostics_file_handler(logs_dir, filename: str = "webapp_app.log"):
    """Rotating diagnostics log so failures are visible when running
    headlessly with no attached console -- including under pythonw.exe,
    where sys.stdout/stderr are literally None, not just redirected. Returns
    the handler, or None if it couldn't be attached; callers should degrade
    gracefully since this may run before config has even loaded."""
    try:
        path = Path(logs_dir)
        path.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path / filename, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(handler)
        return handler
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description="RadioScribe web dashboard")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--version", action="version", version=f"RadioScribe {get_version()}")
    parser.add_argument("--create-user", metavar="USERNAME", help="Create a login account and exit (bootstrap the first account before turning auth.enabled on).")
    parser.add_argument("--role", choices=("viewer", "editor", "admin"), default="editor", help="Role for --create-user (default: editor).")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.create_user:
        import getpass
        app_root = Path(args.config).resolve().parent
        password = getpass.getpass(f"Password for {args.create_user!r}: ")
        try:
            auth.create_user(app_root, args.create_user, password, args.role)
        except ValueError as exc:
            print(f"Error: {exc}")
            raise SystemExit(1)
        print(f"Created {args.role} account {args.create_user!r}.")
        raise SystemExit(0)

    fallback_logs_dir = Path(__file__).parent / "logs"
    bootstrap_handler = add_diagnostics_file_handler(fallback_logs_dir)
    log.info("RadioScribe %s starting up", get_version())

    try:
        application = create_app(args.config)
    except Exception:
        log.exception("Failed to load config from %s -- cannot continue", args.config)
        raise SystemExit(1)

    real_logs_dir = Path(application.config["RS_CONFIG"]["paths"]["logs_dir"])
    if bootstrap_handler is not None and real_logs_dir.resolve() != fallback_logs_dir.resolve():
        logging.getLogger().removeHandler(bootstrap_handler)
        bootstrap_handler.close()
        add_diagnostics_file_handler(real_logs_dir)
    elif bootstrap_handler is None:
        add_diagnostics_file_handler(real_logs_dir)

    dash_cfg = application.config["RS_CONFIG"]["dashboard"]
    application.run(host=dash_cfg.get("host", "0.0.0.0"), port=dash_cfg.get("port", 8420), threaded=True)


if __name__ == "__main__":
    main()
