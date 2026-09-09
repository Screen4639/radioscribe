import json
import logging
import os
import time
import zipfile
from pathlib import Path

import logstore
import reliability


def config(root: Path) -> dict:
    for name in ("recordings", "logs", "models"):
        (root / name).mkdir()
    return {
        "paths": {
            "recordings_dir": str(root / "recordings"), "logs_dir": str(root / "logs"),
            "db_path": str(root / "calls.db"), "whisper_model_dir": str(root / "models"),
        },
        "whisper": {"model": "tiny"}, "reliability": {"low_disk_mb": 64}, "retention": {},
    }


def record(name="call.mp3", epoch=None):
    epoch = epoch or time.time()
    return {
        "ts": "2026-01-01T00:00:00", "epoch": epoch, "call_date": "2026-01-01",
        "call_time": "00:00:00", "system_name": "Test", "talkgroup_id": "1",
        "talkgroup_name": "Dispatch", "radio_id": "2", "transcript": "test",
        "audio_file": name,
    }


def test_redaction_and_json_formatter():
    assert reliability.redact({"bot_token": "abc", "nested": {"password": "pw"}}) == {
        "bot_token": "<redacted>", "nested": {"password": "<redacted>"}
    }
    formatter = reliability.RedactingJsonFormatter()
    output = json.loads(formatter.format(logging.LogRecord("worker", logging.INFO, "", 1, "token=abc", (), None)))
    assert output["message"] == "token=<redacted>"
    assert output["severity"] == "INFO"


def test_backup_is_verified_and_contains_managed_state(tmp_path):
    cfg = config(tmp_path)
    (tmp_path / "config.yaml").write_text("config_version: 1", encoding="utf-8")
    conn = logstore.connect(cfg["paths"]["db_path"])
    logstore.insert_call(conn, record())
    conn.close()
    backup = reliability.create_backup(cfg, tmp_path)
    manifest = reliability.verify_backup(backup)
    assert {"calls.db", "config.yaml"} <= set(manifest["files"])
    with zipfile.ZipFile(backup) as archive:
        assert "manifest.json" in archive.namelist()


def test_retry_metrics_and_quarantine(tmp_path):
    cfg = config(tmp_path)
    conn = logstore.connect(cfg["paths"]["db_path"])
    call_id = logstore.insert_call(conn, {**record(), "transcription_state": "queued", "priority": "primary", "queued_at": time.time()})
    logstore.quarantine_call(conn, call_id, "malformed")
    assert logstore.queue_metrics(conn)["quarantined"] == 1
    assert logstore.retry_failed_call(conn, call_id)
    assert logstore.queue_metrics(conn)["depth"] == 1
    conn.close()


def test_retention_removes_old_audio_and_transcript(tmp_path):
    cfg = config(tmp_path)
    cfg["retention"] = {"audio_days": 1, "transcript_days": 2}
    audio = tmp_path / "recordings" / "old.mp3"
    audio.write_bytes(b"audio")
    conn = logstore.connect(cfg["paths"]["db_path"])
    logstore.insert_call(conn, record("old.mp3", time.time() - 3 * 86400))
    conn.close()
    removed = reliability.apply_retention(cfg)
    assert removed["audio"] == 1 and removed["transcripts"] == 1
    assert not audio.exists()


def test_retention_does_not_orphan_audio_when_transcript_days_shorter(tmp_path):
    """Regression: transcript_days and audio_days are independent policies,
    so transcript_days can be the shorter one. Deleting a call's row before
    its audio_days cutoff used to leave the recording on disk with nothing
    left in the database to ever find and delete it again."""
    cfg = config(tmp_path)
    cfg["retention"] = {"audio_days": 30, "transcript_days": 1}
    audio = tmp_path / "recordings" / "old.mp3"
    audio.write_bytes(b"audio")
    conn = logstore.connect(cfg["paths"]["db_path"])
    logstore.insert_call(conn, record("old.mp3", time.time() - 2 * 86400))
    conn.close()
    removed = reliability.apply_retention(cfg)
    assert removed["audio"] == 1 and removed["transcripts"] == 1
    assert not audio.exists()


def test_retention_removes_old_diagnostic_bundles(tmp_path):
    """Regression: create_diagnostic_bundle() writes diagnostics-*.zip
    straight into logs_dir, but none of the retention glob patterns matched
    that filename -- every downloaded bundle accumulated forever with no
    cleanup path at all, working against the whole point of disk retention."""
    cfg = config(tmp_path)
    cfg["retention"] = {"logs_days": 1}
    bundle = tmp_path / "logs" / "diagnostics-20260101T000000Z.zip"
    bundle.write_bytes(b"zip")
    old = time.time() - 2 * 86400
    os.utime(bundle, (old, old))
    removed = reliability.apply_retention(cfg)
    assert removed["logs"] == 1
    assert not bundle.exists()


def test_health_reports_database_and_queue(tmp_path):
    cfg = config(tmp_path)
    logstore.connect(cfg["paths"]["db_path"]).close()
    snapshot = reliability.health_snapshot(cfg)
    assert snapshot["components"]["database"]["ok"]
    assert snapshot["components"]["queue"]["depth"] == 0
