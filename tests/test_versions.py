import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import logstore
import rsconfig


class ConfigVersionTests(unittest.TestCase):
    def test_unversioned_config_upgrades_in_memory(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.yaml"
            cfg = yaml.safe_load(
                (Path(__file__).parents[1] / "config.example.yaml").read_text(encoding="utf-8")
            )
            del cfg["config_version"]
            path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
            self.assertEqual(rsconfig.CONFIG_VERSION, rsconfig.load_config(str(path))["config_version"])

    def test_future_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.yaml"
            path.write_text("config_version: 999\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "newer"):
                rsconfig.load_config(str(path))

    def test_blank_optional_section_does_not_crash_load(self):
        # A hand-edited config.yaml with e.g. "monitoring_groups:" and
        # nothing indented under it parses to None, not a missing key --
        # dict.setdefault() would leave that None in place (the key already
        # exists) and every later dict/list operation on it would raise.
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.yaml"
            cfg = yaml.safe_load(
                (Path(__file__).parents[1] / "config.example.yaml").read_text(encoding="utf-8")
            )
            for key in ("debug", "auth", "monitoring_groups", "transcription", "notifications"):
                cfg[key] = None
            path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
            loaded = rsconfig.load_config(str(path))
            self.assertEqual([], loaded["monitoring_groups"])
            self.assertEqual(60, loaded["transcription"]["max_secondary_wait_seconds"])
            self.assertFalse(loaded["auth"]["enabled"])


class SchemaVersionTests(unittest.TestCase):
    def test_new_database_records_current_schema_version(self):
        with tempfile.TemporaryDirectory() as root:
            conn = logstore.connect(str(Path(root) / "calls.db"))
            self.assertEqual(logstore.SCHEMA_VERSION, conn.execute("PRAGMA user_version").fetchone()[0])
            conn.close()

    def test_future_database_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "calls.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY)")
            conn.execute("PRAGMA user_version = 999")
            conn.commit()
            conn.close()
            with self.assertRaisesRegex(RuntimeError, "newer"):
                logstore.connect(str(path))

    def test_failed_migration_rolls_back_version_and_columns(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY)")

        def fail(_conn):
            raise RuntimeError("fixture failure")

        try:
            with mock.patch.dict(logstore.MIGRATIONS, {2: fail}):
                with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                    logstore._migrate(conn)
            self.assertEqual(0, conn.execute("PRAGMA user_version").fetchone()[0])
            columns = {row[1] for row in conn.execute("PRAGMA table_info(calls)")}
            self.assertNotIn("latitude", columns)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
