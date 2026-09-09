import hashlib
import json
import zipfile
import sys
from pathlib import Path

import pytest

from captureservice import (
    DeterministicDeviceBackend,
    DeviceConfiguration,
    DeviceService,
    DeviceServiceError,
    IQFixtureRecorder,
    create_diagnostics_export,
    measure_ppm,
    stable_device_id,
    verify_artifact,
)
from captureapi import CaptureCommand, CaptureCommandKind, CaptureEventKind
from captureclient import CaptureServiceProcess


def test_probe_stable_selection_and_configuration():
    first = DeviceService(DeterministicDeviceBackend())
    second = DeviceService(DeterministicDeviceBackend())
    device = first.probe()[0]
    assert device.stable_id == second.probe()[0].stable_id
    configured = first.configure(DeviceConfiguration(device.stable_id, 155_250_000, 2_048_000, ppm=1.5))
    assert configured == device
    with pytest.raises(DeviceServiceError, match="sample rate"):
        first.configure(DeviceConfiguration(device.stable_id, 155_250_000, 123))


def test_stable_id_requires_hardware_identity():
    with pytest.raises(DeviceServiceError, match="required"):
        stable_device_id("fixture", "")


def test_sample_loss_and_bounded_reconnect_are_visible():
    service = DeviceService(DeterministicDeviceBackend(), reconnect_limit=2)
    service.account_samples(90, 100)
    attempts = 0

    def flaky():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise OSError("device busy")
        return "connected"

    assert service.reconnect(flaky) == "connected"
    assert service.counters.dropped_samples == 10
    assert service.counters.reconnects == 2
    assert service.counters.consecutive_failures == 0


def test_reconnect_failure_is_actionable():
    service = DeviceService(DeterministicDeviceBackend(), reconnect_limit=1)
    with pytest.raises(DeviceServiceError, match="after 1 reconnect attempts.*in use"):
        service.reconnect(lambda: (_ for _ in ()).throw(OSError("in use")))


def test_ppm_measurement_and_range():
    assert measure_ppm(100_000_100, 100_000_000) == 1.0
    with pytest.raises(DeviceServiceError, match="200 ppm"):
        measure_ppm(100_100_000, 100_000_000)


def test_iq_recording_is_atomic_bounded_and_has_manifest(tmp_path):
    recorder = IQFixtureRecorder(tmp_path, max_bytes=8)
    iq, manifest = recorder.record("test/fixture", [b"1234", b"5678"], {"sample_rate": 2_048_000}, 1.5)
    assert iq.read_bytes() == b"12345678"
    details = json.loads(manifest.read_text(encoding="utf-8"))
    assert details["sha256"] == hashlib.sha256(b"12345678").hexdigest()
    assert list(tmp_path.glob("*.tmp")) == []
    with pytest.raises(DeviceServiceError, match="exceeds"):
        recorder.record("too-large", [b"123456789"], {}, 1)
    assert not (tmp_path / "too-large.iq").exists()


def test_artifact_checksum_verification(tmp_path):
    artifact = tmp_path / "service.exe"
    artifact.write_bytes(b"signed release payload")
    verify_artifact(artifact, hashlib.sha256(artifact.read_bytes()).hexdigest())
    with pytest.raises(DeviceServiceError, match="mismatch"):
        verify_artifact(artifact, "0" * 64)


def test_diagnostics_export_redacts_identifiers(tmp_path):
    archive = create_diagnostics_export(
        tmp_path / "diagnostics.zip",
        {"stable_id": "secret-serial", "nested": {"radio_id": "123", "dropped_samples": 4}},
    )
    with zipfile.ZipFile(archive) as bundle:
        status = json.loads(bundle.read("capture-status.json"))
    assert status["stable_id"] == "[redacted]"
    assert status["nested"] == {"radio_id": "[redacted]", "dropped_samples": 4}


def test_simulated_service_configures_and_records_bounded_iq():
    service = CaptureServiceProcess([sys.executable, str(Path(__file__).parents[1] / "capturesim.py")])
    service.start()
    try:
        service.send(CaptureCommand(CaptureCommandKind.PROBE, "probe"))
        probe = service.receive()
        assert probe is not None and probe.metadata is not None
        stable_id = probe.metadata["devices"][0]["stable_id"]
        service.send(CaptureCommand(CaptureCommandKind.CONFIGURE, "configure", {
            "stable_id": stable_id,
            "frequency_hz": 155_250_000,
            "sample_rate": 2_048_000,
            "observed_hz": 155_250_155.25,
            "reference_hz": 155_250_000,
        }))
        configured = service.receive()
        assert configured is not None and configured.metrics == {"ppm": 1.0}
        service.send(CaptureCommand(CaptureCommandKind.RECORD_IQ_FIXTURE, "record", {
            "name": "protocol-test",
            "max_bytes": 1024,
            "duration_seconds": 1,
        }))
        recorded = service.receive()
        assert recorded is not None and recorded.kind is CaptureEventKind.DECODER_METRIC
        assert recorded.metrics == {"bytes": 256}
    finally:
        service.close()
