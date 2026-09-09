import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

import logstore
import plugins
import radioscribe
import rsconfig
from captureapi import (
    CAPTURE_PROTOCOL_VERSION,
    MAX_WIRE_MESSAGE_BYTES,
    CaptureCommand,
    CaptureCommandKind,
    CaptureEvent,
    CaptureEventKind,
    CaptureProtocolError,
    decode_wire_message,
    encode_wire_message,
)
from captureclient import CaptureProtocolSession, CaptureServiceProcess, NativeCallAssembler
from capturesim import DeterministicCaptureSimulator


NOW = datetime(2026, 8, 28, 12, 0, tzinfo=timezone.utc)


def event(sequence: int, kind: CaptureEventKind = CaptureEventKind.HEARTBEAT, **values):
    return CaptureEvent(
        kind,
        NOW,
        protocol_version=CAPTURE_PROTOCOL_VERSION,
        instance_id="instance-one",
        sequence=sequence,
        **values,
    )


def test_command_round_trip():
    command = CaptureCommand(CaptureCommandKind.START, "request-1", {"source": "fixture"})
    assert decode_wire_message(encode_wire_message(command)) == command


def test_event_round_trip_preserves_audio_and_metadata():
    original = event(
        1,
        CaptureEventKind.AUDIO,
        call_id="call-one",
        audio=b"\x00\x01fixture",
        frequency_hz=155_250_000,
        encrypted=False,
        metrics={"ber": 0.01},
        metadata={"vendor": {"field": "value"}},
    )
    assert decode_wire_message(encode_wire_message(original)) == original


@pytest.mark.parametrize(
    "payload, match",
    [
        ({}, "unsupported capture protocol"),
        ({"protocol_version": 2}, "message_type"),
        (
            {"protocol_version": 2, "message_type": "event", "kind": "future"},
            "unknown capture event",
        ),
        (
            {
                "protocol_version": 2,
                "message_type": "command",
                "kind": "start",
                "request_id": "r",
                "payload": [],
            },
            "payload must be an object",
        ),
    ],
)
def test_invalid_messages_fail_closed(payload, match):
    with pytest.raises(CaptureProtocolError, match=match):
        decode_wire_message(json.dumps(payload))


def test_malformed_and_oversized_messages_are_rejected():
    with pytest.raises(CaptureProtocolError, match="valid UTF-8 JSON"):
        decode_wire_message("{")
    with pytest.raises(CaptureProtocolError, match="exceeds"):
        decode_wire_message(b"x" * (MAX_WIRE_MESSAGE_BYTES + 1))


def test_session_suppresses_identical_replay_and_rejects_conflict():
    session = CaptureProtocolSession()
    first = encode_wire_message(event(1))
    assert session.accept(first) is not None
    assert session.accept(first) is None
    with pytest.raises(CaptureProtocolError, match="conflicting duplicate"):
        session.accept(encode_wire_message(event(1, metrics={"changed": True})))


def test_session_rejects_backwards_sequence_and_new_instance():
    session = CaptureProtocolSession()
    session.accept(encode_wire_message(event(2)))
    with pytest.raises(CaptureProtocolError, match="moved backwards"):
        session.accept(encode_wire_message(event(1)))

    changed = CaptureEvent(
        CaptureEventKind.HEARTBEAT,
        NOW,
        protocol_version=2,
        instance_id="replacement",
        sequence=3,
    )
    with pytest.raises(CaptureProtocolError, match="instance changed"):
        session.accept(encode_wire_message(changed))


def test_simulator_to_client_to_atomic_call_artifact(tmp_path):
    simulator = DeterministicCaptureSimulator(audio=b"complete fixture audio")
    simulator.start()
    session = CaptureProtocolSession()
    assembler = NativeCallAssembler(tmp_path / "spool")
    completed = []
    for original in simulator.events():
        accepted = session.accept(encode_wire_message(original))
        if accepted is not None:
            result = assembler.consume(accepted)
            if result is not None:
                completed.append(result)
    assert len(completed) == 1
    assert completed[0].audio_path.read_bytes() == b"complete fixture audio"
    assert list(completed[0].audio_path.parent.glob("*.tmp")) == []


def test_assembler_rejects_orphan_audio_and_bounds_call_size(tmp_path):
    assembler = NativeCallAssembler(tmp_path, max_call_bytes=3)
    with pytest.raises(CaptureProtocolError, match="active call"):
        assembler.consume(event(0, CaptureEventKind.AUDIO, call_id="orphan", audio=b"x"))
    assembler.consume(event(1, CaptureEventKind.CALL_STARTED, call_id="large"))
    with pytest.raises(CaptureProtocolError, match="exceeds"):
        assembler.consume(event(2, CaptureEventKind.AUDIO, call_id="large", audio=b"four"))


def test_v1_capture_event_remains_source_compatible():
    legacy = CaptureEvent(CaptureEventKind.CALL_STARTED, NOW, call_id="legacy")
    assert legacy.protocol_version == 1
    assert legacy.sequence is None


def test_capture_mode_defaults_to_file_and_rejects_unknown(tmp_path):
    source = Path(__file__).parents[1] / "config.example.yaml"
    config_path = tmp_path / "config.yaml"
    data = yaml.safe_load(source.read_text(encoding="utf-8"))
    data["capture"].pop("mode")
    config_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert rsconfig.load_config(str(config_path))["capture"]["mode"] == "file"
    data["capture"]["mode"] = "mystery"
    config_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match="capture.mode"):
        rsconfig.load_config(str(config_path))
    with pytest.raises(ValueError, match="capture.mode"):
        rsconfig.validate_scalars({"capture.mode": []})


def test_opt_in_simulator_routes_call_into_existing_queue(tmp_path):
    recordings = tmp_path / "recordings"
    db_path = tmp_path / "data" / "calls.db"
    cfg = {
        "paths": {"recordings_dir": str(recordings), "db_path": str(db_path)},
        "logging": {"talkgroups": {}, "team_talkgroups": []},
        "monitoring_groups": [],
        "features": {"personnel_enabled": False},
    }
    plugin = plugins.get_plugin("sdrtrunk")({})
    assert radioscribe.run_native_simulator_once(cfg, plugin, app_root=tmp_path) == "queued"
    conn = logstore.connect(str(db_path))
    row = conn.execute("SELECT * FROM calls").fetchone()
    assert row["system_name"] == "RadioScribe Simulator"
    assert row["talkgroup_id"] == "0"
    assert row["transcription_state"] == "queued"
    assert (recordings / row["audio_file"]).read_bytes()[:4] == b"RIFF"


def test_supervised_simulator_process_probe_and_heartbeat():
    service = CaptureServiceProcess([sys.executable, str(Path(__file__).parents[1] / "capturesim.py")])
    service.start()
    try:
        service.send(CaptureCommand(CaptureCommandKind.PROBE, "probe-one"))
        response = service.receive(timeout_seconds=5)
        assert response is not None
        assert response.kind is CaptureEventKind.SOURCE_READY
        assert response.request_id == "probe-one"
        service.require_recent_event(1)
    finally:
        service.close()


def test_service_receive_timeout_is_actionable():
    service = CaptureServiceProcess([sys.executable, str(Path(__file__).parents[1] / "capturesim.py")])
    service.start()
    try:
        with pytest.raises(CaptureProtocolError, match="timeout"):
            service.receive(timeout_seconds=0.05)
    finally:
        service.close()
