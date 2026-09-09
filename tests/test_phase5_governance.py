import time

import logstore
import reliability


def _call(audio_file="call.wav"):
    return {
        "ts": "2026-08-26T12:00:00Z", "epoch": time.time(), "call_date": "2026-08-26",
        "call_time": "12:00:00", "system_name": "Test", "talkgroup_id": "1",
        "talkgroup_name": "Dispatch", "radio_id": "42", "transcript": "machine output",
        "audio_file": audio_file,
    }


def test_transcript_original_and_revision_history_are_preserved(tmp_path):
    conn = logstore.connect(str(tmp_path / "calls.db"))
    call_id = logstore.insert_call(conn, _call())
    assert logstore.update_call(conn, call_id, transcript="corrected", editor="alex", reason="Compared with audio")

    history = logstore.transcript_history(conn, call_id)
    assert history["original_transcript"] == "machine output"
    assert history["current_transcript"] == "corrected"
    assert history["revisions"] == [{
        "revision": 1, "transcript": "corrected", "editor": "alex",
        "reason": "Compared with audio", "created_at": history["revisions"][0]["created_at"],
    }]
    conn.close()


def test_audit_event_has_actor_time_context_and_structured_details(tmp_path):
    conn = logstore.connect(str(tmp_path / "calls.db"))
    event_id = logstore.append_audit_event(
        conn, "call.edit", actor="alex", target_type="call", target_id=7,
        session_id="session-1", device_id="device-1", remote_addr="127.0.0.1",
        details={"fields": ["transcript"]},
    )
    event = logstore.list_audit_events(conn)[0]
    assert event["id"] == event_id
    assert event["occurred_at"].endswith("Z")
    assert event["actor"] == "alex"
    assert event["target_id"] == "7"
    assert event["details"] == {"fields": ["transcript"]}
    conn.close()


def test_original_transcript_survives_the_queued_then_complete_path(tmp_path):
    """insert_pending_call() writes transcript="" as a placeholder before
    transcription even starts; complete_call() must still capture that first
    real Whisper output as the immutable original, not the empty placeholder
    it was inserted with (this is the normal live-watcher path, not just the
    synchronous/batch path that inserts a finished transcript directly)."""
    conn = logstore.connect(str(tmp_path / "calls.db"))
    call_id = logstore.insert_pending_call(conn, _call() | {"transcript": "", "transcription_state": "queued"})
    logstore.complete_call(conn, call_id, "machine output")

    history = logstore.transcript_history(conn, call_id)
    assert history["original_transcript"] == "machine output"
    assert history["current_transcript"] == "machine output"
    conn.close()


def test_clear_all_calls_also_removes_revision_history(tmp_path):
    """Clear History is a deletion feature -- it must not leave a deleted
    call's full corrected-transcript text sitting in transcript_revisions
    forever just because this connection doesn't PRAGMA-enable foreign_keys
    (so the table's ON DELETE CASCADE never actually fires on its own)."""
    conn = logstore.connect(str(tmp_path / "calls.db"))
    call_id = logstore.insert_call(conn, _call())
    logstore.update_call(conn, call_id, transcript="corrected", editor="alex", reason="fix")
    assert conn.execute("SELECT COUNT(*) FROM transcript_revisions").fetchone()[0] == 1

    logstore.clear_all_calls(conn)

    assert conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM transcript_revisions").fetchone()[0] == 0
    conn.close()


def test_audit_retention_is_database_backed(tmp_path):
    db = tmp_path / "calls.db"
    logs = tmp_path / "logs"
    recordings = tmp_path / "recordings"
    logs.mkdir()
    recordings.mkdir()
    cfg = {"paths": {"db_path": str(db), "logs_dir": str(logs), "recordings_dir": str(recordings)},
           "retention": {"audit_days": 30}}
    conn = logstore.connect(str(db))
    logstore.append_audit_event(conn, "old.event")
    conn.execute("UPDATE audit_events SET occurred_epoch = ?", (time.time() - 31 * 86400,))
    conn.commit()
    conn.close()

    removed = reliability.apply_retention(cfg)
    conn = logstore.connect(str(db))
    assert removed["audit"] == 1
    assert logstore.list_audit_events(conn) == []
    conn.close()
