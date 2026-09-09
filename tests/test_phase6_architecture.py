from datetime import datetime
from pathlib import Path

import pytest

import plugins
from captureapi import CaptureEvent, CaptureEventKind
from domain import Call, JobState
from plugins.base import CaptureConfigurationError, CapturePlugin, CapturePluginError, ParsedCall
from plugins.conformance import run_fixture_pack


def test_sdrtrunk_offline_conformance_pack():
    fixture = Path(__file__).parents[1] / "plugins" / "fixtures" / "sdrtrunk-v1.json"
    failures = run_fixture_pack(plugins.get_plugin("sdrtrunk")({}), fixture)
    assert failures == ()


def test_file_discovery_is_deterministic(tmp_path):
    (tmp_path / "b.mp3").touch()
    (tmp_path / "a.mp3").touch()
    (tmp_path / "ignored.wav").touch()
    plugin = plugins.get_plugin("sdrtrunk")({})
    assert [path.name for path in plugin.discover(tmp_path)] == ["a.mp3", "b.mp3"]


def test_incompatible_plugin_fails_at_registry_boundary(monkeypatch):
    class FuturePlugin(CapturePlugin):
        name = "future"
        api_version = 999

        def parse_filename(self, name: str) -> ParsedCall | None:
            return None

    monkeypatch.setitem(plugins.PLUGINS, "future", FuturePlugin)
    with pytest.raises(CaptureConfigurationError, match="uses API 999"):
        plugins.get_plugin("future")


def test_malformed_plugin_contract_has_actionable_error():
    class NamelessPlugin(CapturePlugin):
        def parse_filename(self, name: str) -> ParsedCall | None:
            return None

    with pytest.raises(CaptureConfigurationError, match="non-empty name"):
        NamelessPlugin.validate_contract()

    class BadCapabilitiesPlugin(CapturePlugin):
        name = "bad-capabilities"
        capabilities = frozenset({"file_ingest"})  # type: ignore[arg-type]

        def parse_filename(self, name: str) -> ParsedCall | None:
            return None

    with pytest.raises(CaptureConfigurationError, match="invalid capabilities"):
        BadCapabilitiesPlugin.validate_contract()


def test_capture_plugin_error_is_reachable_off_the_package():
    # radioscribe.py's startup catches plugins.CapturePluginError alongside
    # ValueError around plugins.get_plugin() -- both the exported name and the
    # exception hierarchy have to hold for that catch to actually work.
    assert plugins.CapturePluginError is CapturePluginError
    assert issubclass(CaptureConfigurationError, plugins.CapturePluginError)


def test_domain_and_native_events_are_immutable_values():
    call = Call(datetime(2026, 1, 1), "system", "1", None, "call.mp3")
    event = CaptureEvent(CaptureEventKind.CALL_STARTED, call.occurred_at, call_id="one")
    assert call.talkgroup_id == "1"
    assert event.kind is CaptureEventKind.CALL_STARTED
    assert JobState("queued") is JobState.QUEUED
    with pytest.raises(AttributeError):
        call.audio_path = "changed.mp3"
