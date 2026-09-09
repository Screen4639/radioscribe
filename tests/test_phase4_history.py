import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import yaml

import logstore
import webapp


def _insert(conn, *, when: datetime, tg: str, channel: str, state: str, transcript: str) -> int:
    stamp = when.astimezone(timezone.utc)
    return logstore.insert_call(
        conn,
        {
            "ts": stamp.isoformat(),
            "epoch": stamp.timestamp(),
            "call_date": stamp.strftime("%Y-%m-%d"),
            "call_time": stamp.strftime("%H:%M:%S"),
            "system_name": "Test",
            "talkgroup_id": tg,
            "talkgroup_name": f"Talkgroup {tg}",
            "radio_id": "100",
            "transcript": transcript,
            "audio_file": f"{stamp.timestamp()}-{tg}.wav",
            "channel_id": channel,
            "transcription_state": state,
        },
    )


def test_history_workspace_filters_ranges_channel_and_state(tmp_path):
    conn = logstore.connect(str(tmp_path / "calls.db"))
    try:
        _insert(
            conn,
            when=datetime(2026, 8, 25, 9, 30, tzinfo=timezone.utc),
            tg="1", channel="dispatch", state="complete", transcript="morning check",
        )
        wanted = _insert(
            conn,
            when=datetime(2026, 8, 26, 14, 15, tzinfo=timezone.utc),
            tg="2", channel="fire", state="failed", transcript="priority alarm",
        )
        rows, total = logstore.search_calls(
            conn,
            date_from="2026-08-26", date_to="2026-08-26",
            time_from="14:00:00", time_to="15:00:00",
            channel_id="fire", states=["failed"], keyword="alarm",
        )
        assert total == 1
        assert [row["id"] for row in rows] == [wanted]
    finally:
        conn.close()


def test_history_workspace_sort_and_selected_export_scope(tmp_path):
    conn = logstore.connect(str(tmp_path / "calls.db"))
    try:
        first = _insert(
            conn,
            when=datetime(2026, 8, 26, 10, 0, tzinfo=timezone.utc),
            tg="1", channel="dispatch", state="complete", transcript="first",
        )
        second = _insert(
            conn,
            when=datetime(2026, 8, 26, 11, 0, tzinfo=timezone.utc),
            tg="1", channel="dispatch", state="complete", transcript="second",
        )
        rows, _ = logstore.search_calls(conn, sort="oldest")
        assert [row["id"] for row in rows] == [first, second]
        exported = logstore.search_calls_all(conn, call_ids=[second])
        assert [row["id"] for row in exported] == [second]
    finally:
        conn.close()


class HistoryExportSortTests(unittest.TestCase):
    """Regression: export.csv/json/pdf ignored the `sort` query param and
    always returned oldest-first, even though the History UI always sends
    the operator's chosen sort order on every export request."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        cfg = yaml.safe_load((Path(__file__).parents[1] / "config.example.yaml").read_text(encoding="utf-8"))
        cfg["paths"]["recordings_dir"] = str(root / "recordings")
        cfg["paths"]["logs_dir"] = str(root / "logs")
        cfg["paths"]["db_path"] = str(root / "calls.db")
        cfg["paths"]["whisper_model_dir"] = str(root / "models")
        cfg["capture"]["auto_launch"] = False
        config_path = root / "config.yaml"
        config_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        self.app = webapp.create_app(str(config_path))
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = webapp.get_conn()
            self.first = _insert(
                conn,
                when=datetime(2026, 8, 26, 10, 0, tzinfo=timezone.utc),
                tg="1", channel="dispatch", state="complete", transcript="first",
            )
            self.second = _insert(
                conn,
                when=datetime(2026, 8, 26, 11, 0, tzinfo=timezone.utc),
                tg="1", channel="dispatch", state="complete", transcript="second",
            )
            conn.commit()

    def test_csv_export_honors_newest_sort(self):
        response = self.client.get("/api/history/export.csv?sort=newest")
        body = response.data.decode("utf-8")
        self.assertLess(body.index(str(self.second)), body.index(str(self.first)))

    def test_json_export_honors_oldest_sort(self):
        response = self.client.get("/api/history/export.json?sort=oldest")
        rows = json.loads(response.data)
        self.assertEqual([row["id"] for row in rows], [self.first, self.second])
