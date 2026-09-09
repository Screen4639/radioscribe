import unittest
import tempfile
from pathlib import Path
from unittest import mock

import yaml

import configedit
import rsconfig


VALID_SCALARS = {
    "paths.recordings_dir": "C:/radio/recordings",
    "dashboard.port": 8420,
    "whisper.beam_size": 5,
    "capture.auto_launch": True,
    "logging.hallucination_phrases": ["thank you", "bye"],
}


class ScalarValidationTests(unittest.TestCase):
    def test_valid_scalars_pass(self):
        rsconfig.validate_scalars(VALID_SCALARS)  # must not raise

    def test_unknown_key_is_ignored(self):
        rsconfig.validate_scalars({"some.future.key": object()})  # must not raise

    def test_wrong_type_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            rsconfig.validate_scalars({"dashboard.port": "not-a-number"})
        self.assertIn("dashboard.port", str(ctx.exception))

    def test_out_of_range_port_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_scalars({"dashboard.port": 70000})

    def test_negative_beam_size_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_scalars({"whisper.beam_size": 0})

    def test_bool_is_not_accepted_as_int(self):
        # isinstance(True, int) is True in Python -- _int_range must reject bools explicitly.
        with self.assertRaises(ValueError):
            rsconfig.validate_scalars({"dashboard.port": True})

    def test_empty_required_string_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_scalars({"dashboard.host": ""})

    def test_multiple_errors_are_all_reported(self):
        with self.assertRaises(ValueError) as ctx:
            rsconfig.validate_scalars({"dashboard.port": "bad", "whisper.beam_size": -1})
        message = str(ctx.exception)
        self.assertIn("dashboard.port", message)
        self.assertIn("whisper.beam_size", message)

    def test_security_limits_are_validated(self):
        rsconfig.validate_scalars({"dashboard.trusted_proxy_hops": 1, "dashboard.max_request_bytes": 4096})
        with self.assertRaises(ValueError):
            rsconfig.validate_scalars({"dashboard.trusted_proxy_hops": -1})


class SecretEnvironmentTests(unittest.TestCase):
    def test_environment_secrets_override_yaml(self):
        source = Path(__file__).parents[1] / "config.example.yaml"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.yaml"
            target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            with mock.patch.dict(
                "os.environ",
                {"RADIOSCRIBE_TELEGRAM_BOT_TOKEN": "env-token", "RADIOSCRIBE_SMTP_PASSWORD": "env-password"},
            ):
                cfg = rsconfig.load_config(str(target))
        self.assertEqual("env-token", cfg["notifications"]["telegram"]["bot_token"])
        self.assertEqual("env-password", cfg["notifications"]["email"]["password"])


class TalkgroupValidationTests(unittest.TestCase):
    def test_valid_mapping_passes(self):
        rsconfig.validate_talkgroups({52730: "County Fire", "100": "PD"})

    def test_non_dict_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_talkgroups(["not", "a", "dict"])

    def test_non_numeric_key_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_talkgroups({"abc": "Fire"})

    def test_non_string_value_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_talkgroups({100: 12345})


class TeamTalkgroupValidationTests(unittest.TestCase):
    def test_valid_list_passes(self):
        rsconfig.validate_team_talkgroups([100, "200"])

    def test_non_list_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_team_talkgroups({"100": True})

    def test_non_numeric_entry_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_team_talkgroups(["not-a-number"])


class NotificationRuleValidationTests(unittest.TestCase):
    def test_valid_rules_pass(self):
        rsconfig.validate_notification_rules([
            {"name": "Fires", "enabled": True, "match": "keyword", "keywords": ["fire"]},
            {"name": "PD", "enabled": False, "match": "talkgroup", "talkgroups": [100]},
            {"name": "Everything", "match": "all"},
        ])

    def test_non_list_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_notification_rules({"name": "Fires"})

    def test_invalid_match_type_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_notification_rules([{"match": "bogus"}])

    def test_non_bool_enabled_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_notification_rules([{"enabled": "yes"}])

    def test_non_list_keywords_is_rejected(self):
        with self.assertRaises(ValueError):
            rsconfig.validate_notification_rules([{"match": "keyword", "keywords": "fire"}])


class MonitoringGroupValidationTests(unittest.TestCase):
    def test_duplicate_route_is_rejected(self):
        groups = [
            {"id": "a", "channels": [{"id": "c1", "talkgroup_id": 100}]},
            {"id": "b", "channels": [{"id": "c2", "talkgroup_id": 100}]},
        ]
        with self.assertRaises(ValueError):
            rsconfig.validate_monitoring_groups(groups)

    def test_non_numeric_talkgroup_id_is_rejected(self):
        groups = [{"id": "a", "channels": [{"id": "c1", "talkgroup_id": "52730a"}]}]
        with self.assertRaises(ValueError):
            rsconfig.validate_monitoring_groups(groups)

    def test_two_primary_channels_rejected(self):
        groups = [{
            "id": "a",
            "channels": [
                {"id": "c1", "talkgroup_id": 100, "priority": "primary"},
                {"id": "c2", "talkgroup_id": 200, "priority": "primary"},
            ],
        }]
        with self.assertRaises(ValueError):
            rsconfig.validate_monitoring_groups(groups)


class AtomicWriteTests(unittest.TestCase):
    def _config_path(self, tmp_root: Path) -> Path:
        path = tmp_root / "config.yaml"
        path.write_text(
            "paths:\n  recordings_dir: 'C:/orig'\n"
            "logging:\n  talkgroups: {}\n"
            "notifications:\n  rules: []\n",
            encoding="utf-8",
        )
        return path

    def test_successful_save_updates_file_and_leaves_no_temp_files(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            config_path = self._config_path(tmp_root)

            configedit.update_scalars(str(config_path), {"paths.recordings_dir": "C:/new"})

            with config_path.open(encoding="utf-8") as f:
                data = yaml.safe_load(f)
            self.assertEqual(data["paths"]["recordings_dir"], "C:/new")

            leftover = [p for p in tmp_root.iterdir() if p.name != "config.yaml"]
            self.assertEqual(leftover, [])

    def test_failed_dump_preserves_original_file_and_removes_temp(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            config_path = self._config_path(tmp_root)
            original_bytes = config_path.read_bytes()

            with mock.patch.object(configedit._yaml, "dump", side_effect=RuntimeError("disk full")):
                with self.assertRaises(RuntimeError):
                    configedit.update_scalars(str(config_path), {"paths.recordings_dir": "C:/new"})

            self.assertEqual(config_path.read_bytes(), original_bytes)
            leftover = [p for p in tmp_root.iterdir() if p.name != "config.yaml"]
            self.assertEqual(leftover, [], "a failed save must not leave a stray temp file behind")

    def test_invalid_scalars_reject_before_touching_the_file(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            config_path = self._config_path(tmp_root)
            original_bytes = config_path.read_bytes()

            with self.assertRaises(ValueError):
                configedit.update_scalars(str(config_path), {"dashboard.port": "not-a-port"})

            self.assertEqual(config_path.read_bytes(), original_bytes)

    def test_combined_preferences_request_uses_one_atomic_save(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            config_path = self._config_path(tmp_root)
            with mock.patch.object(configedit, "save", wraps=configedit.save) as save:
                configedit.update_preferences(
                    str(config_path),
                    scalars={"paths.recordings_dir": "C:/new"},
                    talkgroups={100: "Fire"},
                    notification_rules=[{"name": "All", "match": "all"}],
                    team_talkgroups=[100],
                    monitoring_groups=[],
                )
            self.assertEqual(1, save.call_count)
            data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            self.assertEqual("C:/new", data["paths"]["recordings_dir"])
            self.assertEqual("Fire", data["logging"]["talkgroups"][100])

    def test_combined_preferences_dump_failure_preserves_all_original_sections(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            config_path = self._config_path(tmp_root)
            original_bytes = config_path.read_bytes()
            with mock.patch.object(configedit._yaml, "dump", side_effect=RuntimeError("disk full")):
                with self.assertRaises(RuntimeError):
                    configedit.update_preferences(
                        str(config_path),
                        scalars={"paths.recordings_dir": "C:/new"},
                        talkgroups={100: "Fire"},
                    )
            self.assertEqual(original_bytes, config_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
