"""RadioScribe web dashboard: live transcript feed + searchable history.

Reads the same SQLite database radioscribe.py writes to. Run this as its own
process (`python webapp.py`) alongside the transcription pipeline.
"""

import argparse
import logging
import logging.handlers
import re
import sqlite3
import string
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

import configedit
import livecontrol
import logstore
import pidlock
import scanjobs
from rsconfig import get_version, load_config

DAILY_LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.log$")

log = logging.getLogger("radioscribe.webapp")
app = Flask(__name__)


@app.errorhandler(sqlite3.Error)
def handle_db_error(exc):
    log.exception("Database error handling %s", request.path)
    return jsonify(error="database temporarily unavailable"), 503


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
    return {
        "show_radio_id": app.config["RS_CONFIG"]["logging"].get("show_radio_id", False),
        "version": get_version(),
    }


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


@app.route("/history")
def history():
    conn = get_conn()
    talkgroups = logstore.distinct_talkgroups(conn)
    return render_template("history.html", talkgroups=talkgroups)


@app.route("/api/history")
def api_history():
    conn = get_conn()
    page_size = app.config["RS_CONFIG"]["dashboard"].get("page_size", 50)

    rows, total = logstore.search_calls(
        conn,
        date=request.args.get("date") or None,
        talkgroup_id=request.args.get("talkgroup") or None,
        keyword=request.args.get("keyword") or None,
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


def _db_dir() -> Path:
    return Path(app.config["RS_CONFIG"]["paths"]["db_path"]).parent


def _logs_dir() -> Path:
    return Path(app.config["RS_CONFIG"]["paths"]["logs_dir"])


def _enumerate_drives() -> list:
    drives = []
    for letter in string.ascii_uppercase:
        drive = f"{letter}:\\"
        if Path(drive).exists():
            drives.append({"name": drive, "path": drive})
    return drives


@app.route("/scan")
def scan_page():
    return render_template("scan.html")


@app.route("/api/browse")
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
        app.config["RS_CONFIG_PATH"], Path(path), bool(body.get("no_stability_check")), db_dir, _logs_dir()
    )
    if not started:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/scan/status")
def api_scan_status():
    db_dir = _db_dir()
    status = scanjobs.get_status(db_dir, _logs_dir())
    status["live_watcher_running"] = bool(pidlock.read_running_pid(db_dir / "live.pid"))
    return jsonify(status)


@app.route("/api/scan/cancel", methods=["POST"])
def api_scan_cancel():
    return jsonify(cancelled=scanjobs.cancel_scan(_db_dir()))


@app.route("/api/set-live-folder", methods=["POST"])
def api_set_live_folder():
    body = request.get_json(force=True, silent=True) or {}
    path = body.get("path")
    if not path or not Path(path).is_dir():
        return jsonify(error="Not a valid folder"), 400

    try:
        configedit.set_recordings_dir(app.config["RS_CONFIG_PATH"], path)
    except (OSError, ValueError) as exc:
        return jsonify(error=str(exc)), 500

    return jsonify(message="recordings_dir updated. Restart radioscribe.py for this to take effect.")


@app.route("/api/restart-live", methods=["POST"])
def api_restart_live():
    ok, message = livecontrol.restart_live(app.config["RS_CONFIG_PATH"], _db_dir(), _logs_dir())
    if not ok:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/stop-live", methods=["POST"])
def api_stop_live():
    ok, message = livecontrol.stop_live(_db_dir())
    if not ok:
        return jsonify(error=message), 409
    return jsonify(message=message)


@app.route("/api/clear-history", methods=["POST"])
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


def create_app(config_path: str = "config.yaml") -> Flask:
    app.config["RS_CONFIG"] = load_config(config_path)
    app.config["RS_CONFIG_PATH"] = str(Path(config_path).resolve())
    return app


def add_diagnostics_file_handler(logs_dir: str) -> None:
    """Rotating diagnostics log so failures are visible when running
    headlessly at boot with no attached console."""
    path = Path(logs_dir)
    path.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        path / "webapp_app.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)


def main():
    parser = argparse.ArgumentParser(description="RadioScribe web dashboard")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--version", action="version", version=f"RadioScribe {get_version()}")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("RadioScribe %s starting up", get_version())

    try:
        application = create_app(args.config)
    except Exception:
        log.exception("Failed to load config from %s -- cannot continue", args.config)
        raise SystemExit(1)

    add_diagnostics_file_handler(application.config["RS_CONFIG"]["paths"]["logs_dir"])

    dash_cfg = application.config["RS_CONFIG"]["dashboard"]
    application.run(host=dash_cfg.get("host", "0.0.0.0"), port=dash_cfg.get("port", 8420), threaded=True)


if __name__ == "__main__":
    main()
