"""RadioScribe web dashboard: live transcript feed + searchable history.

Reads the same SQLite database radioscribe.py writes to. Run this as its own
process (`python webapp.py`) alongside the transcription pipeline.
"""

import argparse
import logging
import logging.handlers
import sqlite3
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

import logstore
from rsconfig import get_version, load_config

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


def create_app(config_path: str = "config.yaml") -> Flask:
    app.config["RS_CONFIG"] = load_config(config_path)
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
    application.run(host=dash_cfg.get("host", "0.0.0.0"), port=dash_cfg.get("port", 8420))


if __name__ == "__main__":
    main()
