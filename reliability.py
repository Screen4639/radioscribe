"""Operational health, recovery, retention, and diagnostic support."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import logstore
import pidlock
from rsconfig import get_version

log = logging.getLogger("radioscribe.reliability")
_SECRET_KEY = re.compile(r"(password|secret|token|api[_-]?key|credential)", re.I)
_SECRET_VALUE = re.compile(r"(?i)(password|secret|token|api[_-]?key|credential)(\s*[:=]\s*)([^\s,;]+)")


def redact(value: Any, key: str = "") -> Any:
    """Recursively redact secret-shaped fields without changing config shape."""
    if _SECRET_KEY.search(key):
        return "<redacted>" if value not in (None, "") else value
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub(r"\1\2<redacted>", value)
    return value


class RedactingJsonFormatter(logging.Formatter):
    """One JSON object per log line with stable operational fields."""

    def format(self, record: logging.LogRecord) -> str:
        message = redact(record.getMessage())
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "severity": record.levelname,
            "component": record.name,
            "event": getattr(record, "event", record.name.rsplit(".", 1)[-1]),
            "message": message,
        }
        for name in ("call_id", "job_id", "correlation_id"):
            if hasattr(record, name):
                payload[name] = getattr(record, name)
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def _path_check(path: Path, create: bool = False) -> dict:
    try:
        if create:
            path.mkdir(parents=True, exist_ok=True)
        exists = path.exists()
        return {"ok": exists and os.access(path, os.R_OK | os.W_OK), "path": str(path), "exists": exists}
    except OSError as exc:
        return {"ok": False, "path": str(path), "error": str(exc)}


def health_snapshot(cfg: dict, db_dir: Path | None = None) -> dict:
    """Return component-level readiness without mutating application data."""
    now = time.time()
    paths = cfg["paths"]
    recordings = Path(paths["recordings_dir"])
    logs = Path(paths["logs_dir"])
    db_path = Path(paths["db_path"])
    components: dict[str, dict] = {
        "recordings": _path_check(recordings),
        "logs": _path_check(logs),
    }
    try:
        usage = shutil.disk_usage(recordings if recordings.exists() else recordings.parent)
        free_mb = round(usage.free / 1024 / 1024, 1)
        threshold = int(cfg.get("reliability", {}).get("low_disk_mb", 1024))
        components["disk"] = {"ok": free_mb >= threshold, "free_mb": free_mb, "threshold_mb": threshold}
    except OSError as exc:
        components["disk"] = {"ok": False, "error": str(exc)}
    try:
        conn = logstore.connect(str(db_path))
        try:
            integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
            metrics = logstore.queue_metrics(conn)
            last = logstore.get_last_call(conn)
            components["database"] = {"ok": integrity == "ok", "integrity": integrity, "path": str(db_path)}
            components["queue"] = {"ok": True, **metrics}
            components["last_call"] = {
                "ok": True,
                "epoch": last["epoch"] if last else None,
                "age_seconds": round(now - last["epoch"], 1) if last else None,
            }
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        components["database"] = {"ok": False, "error": str(exc), "path": str(db_path)}
        components["queue"] = {"ok": False, "error": "database unavailable"}
        components["last_call"] = {"ok": False, "error": "database unavailable"}
    model_root = Path(paths["whisper_model_dir"])
    model_name = str(cfg.get("whisper", {}).get("model", ""))
    model_entries = list(model_root.glob("models--*")) if model_root.exists() else []
    components["model"] = {"ok": bool(model_entries), "name": model_name, "cache": str(model_root)}
    live_root = db_dir or db_path.parent
    live_pid = pidlock.read_running_pid(live_root / "live.pid")
    components["capture"] = {"ok": bool(live_pid), "running": bool(live_pid), "pid": live_pid}
    components["clock"] = {"ok": True, "utc": datetime.now(timezone.utc).isoformat(), "epoch": now}
    required = ("database", "recordings", "logs", "disk")
    return {
        "status": "ready" if all(components[n]["ok"] for n in required) else "degraded",
        "version": get_version(),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "components": components,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(cfg: dict, app_root: Path, destination: Path | None = None) -> Path:
    """Create a verified ZIP, using SQLite's online backup API for the DB."""
    backup_dir = destination or Path(cfg["paths"]["logs_dir"]) / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = backup_dir / f"radioscribe-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory(dir=backup_dir) as temp_name:
        temp = Path(temp_name)
        db_copy = temp / "calls.db"
        source = logstore.connect(cfg["paths"]["db_path"])
        target = sqlite3.connect(db_copy)
        try:
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("backup database integrity check failed")
        finally:
            target.close()
            source.close()
        files: list[tuple[Path, str]] = [(db_copy, "calls.db")]
        for name in ("config.yaml", "users.json", "personnel.json", "sessions.json", "secret_key"):
            path = app_root / name
            if path.is_file():
                files.append((path, name))
        manifest = {"version": get_version(), "created_at": datetime.now(timezone.utc).isoformat(), "files": {}}
        for path, archive_name in files:
            manifest["files"][archive_name] = _sha256(path)
        manifest_path = temp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        partial = final.with_suffix(".zip.part")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, archive_name in files:
                archive.write(path, archive_name)
            archive.write(manifest_path, "manifest.json")
        verify_backup(partial)
        os.replace(partial, final)
    log.info("Backup created", extra={"event": "backup.created", "correlation_id": stamp})
    return final


def verify_backup(path: Path) -> dict:
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for name, expected in manifest["files"].items():
            actual = hashlib.sha256(archive.read(name)).hexdigest()
            if actual != expected:
                raise ValueError(f"backup checksum mismatch: {name}")
        if "calls.db" in manifest["files"]:
            with tempfile.TemporaryDirectory() as temp_name:
                archive.extract("calls.db", temp_name)
                conn = sqlite3.connect(Path(temp_name) / "calls.db")
                try:
                    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("backup database integrity check failed")
                finally:
                    conn.close()
        return manifest


def restore_backup(path: Path, cfg: dict, app_root: Path) -> None:
    """Verify first, then atomically replace managed state files."""
    verify_backup(path)
    mapping = {"calls.db": Path(cfg["paths"]["db_path"])}
    mapping.update({name: app_root / name for name in ("config.yaml", "users.json", "personnel.json", "sessions.json", "secret_key")})
    with tempfile.TemporaryDirectory(dir=app_root) as temp_name, zipfile.ZipFile(path) as archive:
        temp = Path(temp_name)
        names = set(archive.namelist())
        for name, target in mapping.items():
            if name not in names:
                continue
            extracted = Path(archive.extract(name, temp))
            target.parent.mkdir(parents=True, exist_ok=True)
            replacement = target.with_suffix(target.suffix + ".restore")
            shutil.copy2(extracted, replacement)
            os.replace(replacement, target)
    log.warning("Backup restored; restart required", extra={"event": "backup.restored"})


def apply_retention(cfg: dict, now: float | None = None) -> dict:
    """Apply independently configured age policies; zero/missing means keep."""
    now = now or time.time()
    policy = cfg.get("retention", {})
    result = {"audio": 0, "transcripts": 0, "logs": 0, "exports": 0, "audit": 0}
    conn = logstore.connect(cfg["paths"]["db_path"])
    try:
        audio_days = int(policy.get("audio_days", 0) or 0)
        if audio_days:
            cutoff = now - audio_days * 86400
            rows = conn.execute("SELECT id, audio_file FROM calls WHERE epoch < ? AND audio_file != ''", (cutoff,)).fetchall()
            recordings = Path(cfg["paths"]["recordings_dir"])
            for row in rows:
                candidate = (recordings / row["audio_file"]).resolve()
                if candidate.parent == recordings.resolve() and candidate.is_file():
                    candidate.unlink()
                    result["audio"] += 1
            conn.execute("UPDATE calls SET audio_file = '' WHERE epoch < ?", (cutoff,))
        transcript_days = int(policy.get("transcript_days", 0) or 0)
        if transcript_days:
            cutoff = now - transcript_days * 86400
            # transcript_days can be shorter than audio_days (the policies are
            # independent) -- once a call's row is gone, nothing can ever find
            # its recording again to apply audio_days later, so any audio file
            # still referenced by a row about to be deleted here must be
            # cleaned up now or it orphans on disk forever.
            rows = conn.execute("SELECT audio_file FROM calls WHERE epoch < ? AND audio_file != ''", (cutoff,)).fetchall()
            recordings = Path(cfg["paths"]["recordings_dir"])
            for row in rows:
                candidate = (recordings / row["audio_file"]).resolve()
                if candidate.parent == recordings.resolve() and candidate.is_file():
                    candidate.unlink()
                    result["audio"] += 1
            conn.execute("DELETE FROM transcript_revisions WHERE call_id IN (SELECT id FROM calls WHERE epoch < ?)", (cutoff,))
            cur = conn.execute("DELETE FROM calls WHERE epoch < ?", (cutoff,))
            result["transcripts"] = cur.rowcount
        audit_days = int(policy.get("audit_days", 0) or 0)
        if audit_days:
            cur = conn.execute("DELETE FROM audit_events WHERE occurred_epoch < ?", (now - audit_days * 86400,))
            result["audit"] += cur.rowcount
        conn.commit()
    finally:
        conn.close()
    for key, folder, patterns in (
        # create_diagnostic_bundle() writes diagnostics-*.zip straight into
        # logs_dir -- without matching it here too, every downloaded bundle
        # would accumulate forever with no cleanup path at all.
        ("logs", Path(cfg["paths"]["logs_dir"]), ("*.log*", "diagnostics-*.zip")),
        ("exports", Path(cfg["paths"]["logs_dir"]) / "exports", ("*",)),
        ("audit", Path(cfg["paths"]["logs_dir"]), ("audit*.jsonl*",)),
    ):
        days = int(policy.get(f"{key}_days", 0) or 0)
        if not days or not folder.exists():
            continue
        cutoff = now - days * 86400
        for pattern in patterns:
            for item in folder.glob(pattern):
                if item.is_file() and item.stat().st_mtime < cutoff:
                    item.unlink()
                    result[key] += 1
    return result


def create_diagnostic_bundle(cfg: dict, app_root: Path, snapshot: dict) -> Path:
    output = Path(cfg["paths"]["logs_dir"]) / f"diagnostics-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.zip"
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("version.txt", get_version())
        archive.writestr("config-shape.json", json.dumps(redact(cfg), indent=2))
        archive.writestr("health.json", json.dumps(redact(snapshot), indent=2))
        for path in sorted(Path(cfg["paths"]["logs_dir"]).glob("*_app.log*")):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")[-250_000:]
                archive.writestr(f"logs/{path.name}", redact(text))
    return output


def main() -> None:
    """Offline recovery CLI; restore intentionally requires the dashboard/live watcher to be stopped."""
    import argparse
    from rsconfig import load_config

    parser = argparse.ArgumentParser(description="RadioScribe backup and recovery")
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("archive", nargs="?")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()
    cfg = load_config(args.config)
    app_root = Path(args.config).resolve().parent
    if args.action == "backup":
        print(create_backup(cfg, app_root))
        return
    if not args.archive:
        parser.error("verify and restore require an archive path")
    archive = Path(args.archive).resolve()
    if args.action == "verify":
        print(json.dumps(verify_backup(archive), indent=2))
        return
    db_dir = Path(cfg["paths"]["db_path"]).parent
    if pidlock.read_running_pid(db_dir / "live.pid"):
        raise SystemExit("Stop the live watcher before restoring a backup.")
    restore_backup(archive, cfg, app_root)
    print("Restore completed. Restart RadioScribe.")


if __name__ == "__main__":
    main()
