"""Deterministic, hardware-free capture protocol v2 simulator."""

from __future__ import annotations

import io
import tempfile
import sys
import uuid
import wave
from datetime import datetime, timezone
from typing import Any, Iterator
from pathlib import Path

from captureapi import (
    CAPTURE_PROTOCOL_VERSION,
    CaptureCommand,
    CaptureCommandKind,
    CaptureEvent,
    CaptureEventKind,
    CaptureProtocolError,
    CaptureSourceInfo,
    NativeCaptureSource,
    decode_wire_message,
    encode_wire_message,
)
from captureservice import (
    DeterministicDeviceBackend,
    DeviceConfiguration,
    DeviceService,
    DeviceServiceError,
    IQFixtureRecorder,
    descriptor_dict,
    measure_ppm,
)


class DeterministicCaptureSimulator(NativeCaptureSource):
    def __init__(self, instance_id: str = "simulator-1", audio: bytes | None = None) -> None:
        self.instance_id = instance_id
        self.audio = audio if audio is not None else _silent_wav()
        self.running = False
        self._sequence = 0
        self.device_service = DeviceService(DeterministicDeviceBackend())
        self.fixture_dir = Path(tempfile.gettempdir()) / "radioscribe-capture-fixtures"

    def describe(self) -> CaptureSourceInfo:
        return CaptureSourceInfo("simulator", "offline-fixture", ("analog-nfm",), (48000,))

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False

    def _event(self, kind: CaptureEventKind, **values: Any) -> CaptureEvent:
        event = CaptureEvent(
            kind=kind,
            occurred_at=datetime.now(timezone.utc),
            protocol_version=CAPTURE_PROTOCOL_VERSION,
            instance_id=self.instance_id,
            sequence=self._sequence,
            source_id="sim-source",
            **values,
        )
        self._sequence += 1
        return event

    def events(self) -> Iterator[CaptureEvent]:
        if not self.running:
            raise CaptureProtocolError("simulator is not running")
        yield self._event(CaptureEventKind.SOURCE_READY)
        yield self._event(
            CaptureEventKind.CALL_STARTED,
            call_id="fixture-call-1",
            channel_id="fixture-nfm",
            frequency_hz=155_250_000,
            modulation="nfm",
            radio_protocol="analog",
        )
        yield self._event(CaptureEventKind.AUDIO, call_id="fixture-call-1", audio=self.audio)
        yield self._event(CaptureEventKind.CALL_ENDED, call_id="fixture-call-1", end_reason="signal_lost")
        yield self._event(CaptureEventKind.HEARTBEAT, metrics={"dropped_samples": 0})

    def handle(self, command: CaptureCommand) -> Iterator[CaptureEvent]:
        if command.kind is CaptureCommandKind.PROBE:
            devices = self.device_service.probe()
            yield self._event(
                CaptureEventKind.SOURCE_READY,
                request_id=command.request_id,
                metadata={"devices": [descriptor_dict(device) for device in devices]},
            )
        elif command.kind is CaptureCommandKind.CONFIGURE:
            payload = command.payload or {}
            try:
                ppm = float(payload.get("ppm", 0))
                if "observed_hz" in payload or "reference_hz" in payload:
                    ppm = measure_ppm(float(payload["observed_hz"]), float(payload["reference_hz"]))
                configuration = DeviceConfiguration(
                    stable_id=str(payload["stable_id"]),
                    frequency_hz=int(payload["frequency_hz"]),
                    sample_rate=int(payload["sample_rate"]),
                    gain_db=float(payload.get("gain_db", 0)),
                    ppm=ppm,
                )
                if not self.device_service.devices:
                    self.device_service.probe()
                device = self.device_service.configure(configuration)
                yield self._event(
                    CaptureEventKind.SOURCE_READY,
                    request_id=command.request_id,
                    frequency_hz=configuration.frequency_hz,
                    metrics={"ppm": configuration.ppm},
                    metadata={"device": descriptor_dict(device)},
                )
            except (KeyError, TypeError, ValueError, DeviceServiceError) as exc:
                yield self._event(CaptureEventKind.SOURCE_ERROR, request_id=command.request_id, error=str(exc))
        elif command.kind is CaptureCommandKind.START:
            self.start()
            yield from self.events()
        elif command.kind is CaptureCommandKind.STOP:
            self.stop()
            yield self._event(CaptureEventKind.SOURCE_STOPPED, request_id=command.request_id)
        elif command.kind is CaptureCommandKind.STATUS:
            yield self._event(
                CaptureEventKind.HEARTBEAT,
                request_id=command.request_id,
                metrics={
                    "running": self.running,
                    "dropped_samples": self.device_service.counters.dropped_samples,
                    "reconnects": self.device_service.counters.reconnects,
                },
            )
        elif command.kind is CaptureCommandKind.RECORD_IQ_FIXTURE:
            payload = command.payload or {}
            try:
                recorder = IQFixtureRecorder(self.fixture_dir, max_bytes=int(payload.get("max_bytes", 1024 * 1024)))
                iq_path, manifest_path = recorder.record(
                    str(payload.get("name", "offline-fixture")),
                    [b"\x00\x00\x00\x00" * 64],
                    {"source": "deterministic-simulator"},
                    float(payload.get("duration_seconds", 1)),
                )
                yield self._event(
                    CaptureEventKind.DECODER_METRIC,
                    request_id=command.request_id,
                    metrics={"bytes": iq_path.stat().st_size},
                    metadata={"iq_path": str(iq_path), "manifest_path": str(manifest_path)},
                )
            except (TypeError, ValueError, OSError, DeviceServiceError) as exc:
                yield self._event(CaptureEventKind.SOURCE_ERROR, request_id=command.request_id, error=str(exc))
        elif command.kind is CaptureCommandKind.RELOAD_CHANNELS:
            yield self._event(CaptureEventKind.HEARTBEAT, request_id=command.request_id, metrics={"reloaded": True})
        else:
            yield self._event(CaptureEventKind.SOURCE_ERROR, request_id=command.request_id, error="unsupported")


def _silent_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 2000)
    return output.getvalue()


def main() -> int:
    simulator = DeterministicCaptureSimulator(instance_id=f"simulator-{uuid.uuid4()}")
    for line in sys.stdin:
        try:
            message = decode_wire_message(line)
            if not isinstance(message, CaptureCommand):
                raise CaptureProtocolError("simulator accepts commands only")
            for event in simulator.handle(message):
                print(encode_wire_message(event), flush=True)
        except CaptureProtocolError as exc:
            print(f"protocol error: {exc}", file=sys.stderr, flush=True)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
