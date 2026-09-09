import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import channels
import logstore
import radioscribe
from plugins.base import CapturePlugin, ParsedCall


class FixturePlugin(CapturePlugin):
    name = "fixture"

    def parse_filename(self, name: str):
        if not name.endswith(".mp3"):
            return None
        parts = Path(name).stem.split("-")
        if len(parts) != 3:
            return None
        return ParsedCall(
            ts=datetime(2026, 8, 25, 12, 0, 0),
            system_name=parts[0],
            talkgroup_id=parts[1],
            radio_id=parts[2],
        )


def configured_groups():
    return [
        {
            "id": "dispatch",
            "name": "Dispatch",
            "enabled": True,
            "channels": [
                {
                    "id": "fire",
                    "name": "Fire",
                    "talkgroup_id": 100,
                    "system_name": "County",
                    "recording_enabled": True,
                    "transcribe_enabled": True,
                    "priority": "primary",
                },
                {
                    "id": "events",
                    "name": "Events",
                    "talkgroup_id": 200,
                    "system_name": "",
                    "recording_enabled": True,
                    "transcribe_enabled": False,
                    "priority": "none",
                },
                {
                    "id": "transcript-only",
                    "name": "Transcript only",
                    "talkgroup_id": 300,
                    "system_name": "",
                    "recording_enabled": False,
                    "transcribe_enabled": True,
                    "priority": "secondary",
                },
            ],
        }
    ]


def fixture_config(root: Path, groups=None):
    return {
        "paths": {
            "recordings_dir": str(root / "recordings"),
            "logs_dir": str(root / "logs"),
            "db_path": str(root / "calls.db"),
        },
        "whisper": {},
        "logging": {"talkgroups": {}, "hallucination_phrases": []},
        "notifications": {"enabled": False},
        "features": {"personnel_enabled": False},
        "monitoring_groups": [] if groups is None else groups,
    }


def queued_record(name: str, priority: str, queued_at: float, channel_id: str):
    return {
        "ts": "2026-08-25T12:00:00",
        "epoch": 1.0,
        "call_date": "2026-08-25",
        "call_time": "12:00:00",
        "system_name": "County",
        "talkgroup_id": "100",
        "talkgroup_name": "Fire",
        "radio_id": "7",
        "audio_file": name,
        "channel_id": channel_id,
        "group_id": "dispatch",
        "priority": priority,
        "transcription_state": "queued",
        "queued_at": queued_at,
    }


class ChannelResolutionTests(unittest.TestCase):
    def test_legacy_mode_records_and_transcribes_everything(self):
        decision = channels.ChannelIndex([]).resolve("999", "Unknown System")
        self.assertTrue(decision.matched)
        self.assertTrue(decision.recording_enabled)
        self.assertTrue(decision.transcribe_enabled)
        self.assertEqual("secondary", decision.priority)

    def test_exact_system_match_wins_and_wrong_system_is_unlisted(self):
        index = channels.ChannelIndex(configured_groups())
        self.assertEqual("fire", index.resolve(100, "County").channel_id)
        self.assertFalse(index.resolve(100, "Different").matched)

    def test_system_agnostic_channel_matches_any_system(self):
        decision = channels.ChannelIndex(configured_groups()).resolve("200", "Any System")
        self.assertEqual("events", decision.channel_id)
        self.assertTrue(decision.recording_enabled)
        self.assertFalse(decision.transcribe_enabled)

    def test_unlisted_call_is_rejected_when_groups_are_configured(self):
        decision = channels.ChannelIndex(configured_groups()).resolve("999", "County")
        self.assertFalse(decision.matched)
        self.assertFalse(decision.recording_enabled)
        self.assertFalse(decision.transcribe_enabled)

    def test_channel_in_disabled_group_is_unlisted(self):
        groups = configured_groups()
        groups[0]["enabled"] = False
        decision = channels.ChannelIndex(groups).resolve("100", "County")
        self.assertFalse(decision.matched)
        self.assertFalse(decision.recording_enabled)
        self.assertFalse(decision.transcribe_enabled)


class PipelineDecisionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "recordings").mkdir()
        self.conn = logstore.connect(str(self.root / "calls.db"))
        self.plugin = FixturePlugin({})
        self.log_writer = mock.Mock()

    def tearDown(self):
        self.conn.close()
        self.temp_dir.cleanup()

    def make_audio(self, name):
        path = self.root / "recordings" / name
        path.write_bytes(b"fixture audio")
        return path

    @mock.patch("radioscribe.transcribe", return_value="received")
    def test_legacy_mode_preserves_and_transcribes(self, transcribe):
        path = self.make_audio("County-999-7.mp3")
        cfg = fixture_config(self.root)
        result = radioscribe.process_file(
            path, object(), self.conn, self.log_writer, cfg, self.plugin,
            channels.ChannelIndex([]), check_stability=False,
        )
        self.assertEqual("transcribed", result)
        self.assertTrue(path.exists())
        self.assertEqual("received", logstore.get_last_call(self.conn)["transcript"])
        transcribe.assert_called_once()

    def test_unlisted_audio_is_deleted_without_history_row(self):
        path = self.make_audio("County-999-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        result = radioscribe.process_file(
            path, object(), self.conn, self.log_writer, cfg, self.plugin,
            channels.ChannelIndex(cfg["monitoring_groups"]), check_stability=False,
        )
        self.assertEqual("discarded", result)
        self.assertFalse(path.exists())
        self.assertIsNone(logstore.get_last_call(self.conn))

    @mock.patch("radioscribe.transcribe")
    def test_record_only_channel_keeps_audio_without_transcribing(self, transcribe):
        path = self.make_audio("County-200-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        result = radioscribe.process_file(
            path, object(), self.conn, self.log_writer, cfg, self.plugin,
            channels.ChannelIndex(cfg["monitoring_groups"]), check_stability=False,
        )
        self.assertEqual("recorded", result)
        self.assertTrue(path.exists())
        self.assertEqual("off", logstore.get_last_call(self.conn)["transcription_state"])
        transcribe.assert_not_called()

    @mock.patch("radioscribe.transcribe", return_value="transcript")
    def test_transcript_only_channel_deletes_audio_after_success(self, _transcribe):
        path = self.make_audio("County-300-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        result = radioscribe.process_file(
            path, object(), self.conn, self.log_writer, cfg, self.plugin,
            channels.ChannelIndex(cfg["monitoring_groups"]), check_stability=False,
        )
        self.assertEqual("transcribed", result)
        self.assertFalse(path.exists())
        self.assertEqual("transcript", logstore.get_last_call(self.conn)["transcript"])

    @mock.patch("radioscribe.transcribe", side_effect=RuntimeError("model failure"))
    def test_failed_transcription_retains_audio_when_recording_is_enabled(self, _transcribe):
        path = self.make_audio("County-100-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        result = radioscribe.process_file(
            path, object(), self.conn, self.log_writer, cfg, self.plugin,
            channels.ChannelIndex(cfg["monitoring_groups"]), check_stability=False,
        )
        self.assertEqual("error", result)
        self.assertTrue(path.exists())
        self.assertIsNone(logstore.get_last_call(self.conn))

    @mock.patch("radioscribe.transcribe", return_value="transcript")
    def test_duplicate_file_is_not_inserted_twice(self, _transcribe):
        path = self.make_audio("County-100-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        args = (path, object(), self.conn, self.log_writer, cfg, self.plugin,
                channels.ChannelIndex(cfg["monitoring_groups"]))
        self.assertEqual("transcribed", radioscribe.process_file(*args, check_stability=False))
        self.assertEqual("duplicate", radioscribe.process_file(*args, check_stability=False))
        count = self.conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        self.assertEqual(1, count)

    def test_failed_call_does_not_mask_other_still_queued_calls_on_same_channel(self):
        # Regression test: _refresh_channel_backlog_status(failed=True) used
        # to report "failed" unconditionally, even when another call on the
        # same channel was still legitimately queued and would process fine.
        logstore.upsert_channel_status(self.conn, "fire", "dispatch")
        logstore.insert_pending_call(self.conn, queued_record("a.mp3", "secondary", 1.0, "fire"))
        logstore.insert_pending_call(self.conn, queued_record("b.mp3", "secondary", 2.0, "fire"))
        radioscribe._refresh_channel_backlog_status(self.conn, "fire", "dispatch", failed=True)
        status = self.conn.execute(
            "SELECT transcription_state FROM channel_status WHERE channel_id = ?", ("fire",)
        ).fetchone()
        self.assertEqual("queued", status["transcription_state"])

    def test_failed_call_reports_failed_once_nothing_else_is_queued(self):
        logstore.upsert_channel_status(self.conn, "fire", "dispatch")
        logstore.insert_pending_call(self.conn, queued_record("a.mp3", "secondary", 1.0, "fire"))
        logstore.mark_transcription_failed(self.conn, logstore.get_last_call(self.conn)["id"])
        radioscribe._refresh_channel_backlog_status(self.conn, "fire", "dispatch", failed=True)
        status = self.conn.execute(
            "SELECT transcription_state FROM channel_status WHERE channel_id = ?", ("fire",)
        ).fetchone()
        self.assertEqual("failed", status["transcription_state"])

    def test_transient_recording_error_is_retried_on_next_snapshot(self):
        path = self.make_audio("County-100-7.mp3")
        cfg = fixture_config(self.root, configured_groups())
        seen = set()
        index = channels.ChannelIndex(cfg["monitoring_groups"])
        with mock.patch("radioscribe._record_file", side_effect=["error", "queued"]) as record:
            radioscribe._record_new_files({path.name: path}, seen, self.conn, cfg, self.plugin, index)
            self.assertNotIn(path.name, seen)
            radioscribe._record_new_files({path.name: path}, seen, self.conn, cfg, self.plugin, index)
        self.assertIn(path.name, seen)
        self.assertEqual(2, record.call_count)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.conn = logstore.connect(str(self.root / "calls.db"))

    def tearDown(self):
        self.conn.close()
        self.temp_dir.cleanup()

    def test_primary_precedes_recent_secondary(self):
        now = time.time()
        logstore.insert_pending_call(self.conn, queued_record("secondary.mp3", "secondary", now, "secondary"))
        logstore.insert_pending_call(self.conn, queued_record("primary.mp3", "primary", now + 1, "primary"))
        self.assertEqual("primary.mp3", logstore.next_queued_call(self.conn, 60)["audio_file"])

    def test_old_secondary_eventually_precedes_primary(self):
        now = time.time()
        logstore.insert_pending_call(self.conn, queued_record("secondary.mp3", "secondary", now - 61, "secondary"))
        logstore.insert_pending_call(self.conn, queued_record("primary.mp3", "primary", now, "primary"))
        self.assertEqual("secondary.mp3", logstore.next_queued_call(self.conn, 60)["audio_file"])

    def test_restart_requeues_transcribing_calls(self):
        call_id = logstore.insert_pending_call(
            self.conn, queued_record("interrupted.mp3", "primary", time.time(), "primary")
        )
        logstore.mark_transcribing(self.conn, call_id)
        self.assertEqual(1, logstore.requeue_stuck_transcriptions(self.conn))
        self.assertEqual("queued", self.conn.execute(
            "SELECT transcription_state FROM calls WHERE id = ?", (call_id,)
        ).fetchone()[0])

    @mock.patch("radioscribe.transcribe", side_effect=FileNotFoundError("missing audio"))
    def test_missing_audio_marks_queued_call_failed(self, _transcribe):
        cfg = fixture_config(self.root, configured_groups())
        call_id = logstore.insert_pending_call(
            self.conn, queued_record("missing.mp3", "primary", time.time(), "fire")
        )
        logstore.upsert_channel_status(
            self.conn, "fire", "dispatch", transcription_state="queued", last_call_id=call_id,
        )
        row = self.conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        radioscribe._transcribe_queued_call(
            row, object(), self.conn, mock.Mock(), cfg,
            channels.ChannelIndex(cfg["monitoring_groups"]), self.root / "recordings",
        )
        state = self.conn.execute(
            "SELECT transcription_state FROM calls WHERE id = ?", (call_id,)
        ).fetchone()[0]
        self.assertEqual("quarantined", state)
        channel_state = self.conn.execute(
            "SELECT transcription_state FROM channel_status WHERE channel_id = 'fire'"
        ).fetchone()[0]
        self.assertEqual("failed", channel_state)


class MigrationSafetyTests(unittest.TestCase):
    # Deliberately the *original* schema (no latitude/longitude/notes/edited/
    # assigned_name either), not literally VERSION's schema -- those columns
    # were themselves added via _ADDED_COLUMNS in earlier releases. Starting
    # from before them is a superset of upgrading from any real released
    # database: it exercises the same ALTER TABLE path plus the older ones,
    # so it's strictly broader coverage, not a mismatch with "last released."
    ORIGINAL_SCHEMA = """
        CREATE TABLE calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            epoch REAL NOT NULL,
            call_date TEXT NOT NULL,
            call_time TEXT NOT NULL,
            system_name TEXT,
            talkgroup_id TEXT,
            talkgroup_name TEXT,
            radio_id TEXT,
            transcript TEXT NOT NULL,
            audio_file TEXT NOT NULL UNIQUE
        );
    """

    # Reconstructed from logstore.py at the v2.8.0 commit. Keep this fixture
    # separate from ORIGINAL_SCHEMA: the historical-chain test proves every
    # migration composes, while this one catches assumptions specific to the
    # exact schema operators are upgrading from today.
    V2_8_0_SCHEMA = ORIGINAL_SCHEMA + """
        ALTER TABLE calls ADD COLUMN latitude REAL;
        ALTER TABLE calls ADD COLUMN longitude REAL;
        ALTER TABLE calls ADD COLUMN notes TEXT;
        ALTER TABLE calls ADD COLUMN edited INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE calls ADD COLUMN assigned_name TEXT;
        CREATE INDEX idx_calls_date ON calls(call_date);
        CREATE INDEX idx_calls_talkgroup ON calls(talkgroup_id);
        CREATE INDEX idx_calls_epoch ON calls(epoch);
    """

    def test_upgrade_creates_backup_that_can_be_restored(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "released.db"
            old = sqlite3.connect(db_path)
            old.executescript(self.ORIGINAL_SCHEMA)
            old.execute(
                "INSERT INTO calls (ts, epoch, call_date, call_time, transcript, audio_file) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("2026-08-01T12:00:00", 1.0, "2026-08-01", "12:00:00", "original", "call.mp3"),
            )
            old.commit()
            old.close()

            upgraded = logstore.connect(str(db_path))
            upgraded_columns = {
                row[1] for row in upgraded.execute("PRAGMA table_info(calls)")
            }
            self.assertIn("transcription_state", upgraded_columns)
            self.assertEqual("original", upgraded.execute(
                "SELECT transcript FROM calls WHERE audio_file = 'call.mp3'"
            ).fetchone()[0])
            upgraded.close()

            backups = list(root.glob("released.db.pre-migration-*.bak"))
            self.assertEqual(1, len(backups))
            restored = sqlite3.connect(backups[0])
            restored_columns = {
                row[1] for row in restored.execute("PRAGMA table_info(calls)")
            }
            self.assertNotIn("transcription_state", restored_columns)
            self.assertEqual("original", restored.execute(
                "SELECT transcript FROM calls WHERE audio_file = 'call.mp3'"
            ).fetchone()[0])
            restored.close()

    def test_upgrade_from_exact_v2_8_schema_preserves_data_and_backup(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "v2.8.0.db"
            old = sqlite3.connect(db_path)
            old.executescript(self.V2_8_0_SCHEMA)
            old.execute(
                "INSERT INTO calls (ts, epoch, call_date, call_time, transcript, audio_file, "
                "latitude, longitude, notes, edited, assigned_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("2026-07-24T12:00:00", 1.0, "2026-07-24", "12:00:00",
                 "released", "released.mp3", 40.0, -75.0, "keep", 1, "Unit 7"),
            )
            old.commit()
            old.close()

            upgraded = logstore.connect(str(db_path))
            row = upgraded.execute(
                "SELECT * FROM calls WHERE audio_file = 'released.mp3'"
            ).fetchone()
            self.assertEqual("released", row["transcript"])
            self.assertEqual("keep", row["notes"])
            self.assertEqual("Unit 7", row["assigned_name"])
            self.assertEqual("complete", row["transcription_state"])
            self.assertIsNone(row["channel_id"])
            self.assertIsNotNone(upgraded.execute(
                "SELECT name FROM sqlite_master WHERE name = 'channel_status'"
            ).fetchone())
            upgraded.close()

            backups = list(root.glob("v2.8.0.db.pre-migration-*.bak"))
            self.assertEqual(1, len(backups))
            restored = sqlite3.connect(backups[0])
            columns = {row[1] for row in restored.execute("PRAGMA table_info(calls)")}
            self.assertIn("assigned_name", columns)
            self.assertNotIn("channel_id", columns)
            self.assertEqual("keep", restored.execute(
                "SELECT notes FROM calls WHERE audio_file = 'released.mp3'"
            ).fetchone()[0])
            restored.close()

    def test_current_schema_does_not_create_repeated_backups(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "current.db"
            logstore.connect(str(db_path)).close()
            logstore.connect(str(db_path)).close()
            self.assertEqual([], list(db_path.parent.glob("current.db.pre-migration-*.bak")))


if __name__ == "__main__":
    unittest.main()
