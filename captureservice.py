"""Hardware-neutral foundations for the Phase 7 native capture service.

The production SoapySDR adapter can implement :class:`DeviceBackend` without
putting driver imports in RadioScribe.  This module deliberately contains no
hardware claim; its deterministic backend makes lifecycle and safety behavior
testable on development and CI machines without an SDR.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Protocol


MAX_IQ_CAPTURE_BYTES = 512 * 1024 * 1024
MAX_IQ_CAPTURE_SECONDS = 120.0


class DeviceServiceError(RuntimeError):
    """A device operation failed with an operator-facing explanation."""


@dataclass(frozen=True)
class DeviceDescriptor:
    stable_id: str
    driver: str
    label: str
    serial: str
    sample_rates: tuple[int, ...]
    frequency_min_hz: int
    frequency_max_hz: int


@dataclass(frozen=True)
class DeviceConfiguration:
    stable_id: str
    frequency_hz: int
    sample_rate: int
    gain_db: float = 0.0
    ppm: float = 0.0
    antenna: str | None = None
    bias_tee: bool = False


@dataclass
class DeviceCounters:
    samples_received: int = 0
    dropped_samples: int = 0
    reconnects: int = 0
    consecutive_failures: int = 0


class DeviceBackend(Protocol):
    def probe(self) -> Iterable[dict]: ...


def stable_device_id(driver: str, serial: str) -> str:
    """Create a stable, non-secret identifier from driver and hardware serial."""
    if not driver.strip() or not serial.strip():
        raise DeviceServiceError("device driver and serial are required for stable selection")
    digest = hashlib.sha256(f"{driver.strip().lower()}\0{serial.strip()}".encode()).hexdigest()[:16]
    return f"{driver.strip().lower()}-{digest}"


class DeviceService:
    def __init__(self, backend: DeviceBackend, reconnect_limit: int = 5) -> None:
        if reconnect_limit < 0:
            raise ValueError("reconnect_limit must be non-negative")
        self.backend = backend
        self.reconnect_limit = reconnect_limit
        self.devices: dict[str, DeviceDescriptor] = {}
        self.configuration: DeviceConfiguration | None = None
        self.counters = DeviceCounters()

    def probe(self) -> tuple[DeviceDescriptor, ...]:
        found: dict[str, DeviceDescriptor] = {}
        for raw in self.backend.probe():
            try:
                driver, serial = str(raw["driver"]), str(raw["serial"])
                descriptor = DeviceDescriptor(
                    stable_id=stable_device_id(driver, serial),
                    driver=driver,
                    label=str(raw.get("label", driver)),
                    serial=serial,
                    sample_rates=tuple(sorted({int(rate) for rate in raw["sample_rates"]})),
                    frequency_min_hz=int(raw["frequency_min_hz"]),
                    frequency_max_hz=int(raw["frequency_max_hz"]),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise DeviceServiceError("device backend returned an invalid descriptor") from exc
            if descriptor.stable_id in found:
                raise DeviceServiceError("device backend returned a duplicate driver/serial identity")
            found[descriptor.stable_id] = descriptor
        self.devices = found
        return tuple(found[key] for key in sorted(found))

    def configure(self, configuration: DeviceConfiguration) -> DeviceDescriptor:
        device = self.devices.get(configuration.stable_id)
        if device is None:
            raise DeviceServiceError("selected device is not present; probe again and verify its connection")
        if configuration.sample_rate not in device.sample_rates:
            raise DeviceServiceError(f"sample rate {configuration.sample_rate} is not supported by the selected device")
        if not device.frequency_min_hz <= configuration.frequency_hz <= device.frequency_max_hz:
            raise DeviceServiceError("frequency is outside the selected device's declared range")
        if not -200.0 <= configuration.ppm <= 200.0:
            raise DeviceServiceError("ppm correction must be between -200 and 200")
        self.configuration = configuration
        return device

    def account_samples(self, received: int, expected: int) -> None:
        if received < 0 or expected < received:
            raise ValueError("sample counts must satisfy 0 <= received <= expected")
        self.counters.samples_received += received
        self.counters.dropped_samples += expected - received

    def reconnect(self, operation, delay_seconds: float = 0.0):
        """Retry a device operation with a strict attempt bound."""
        last_error: Exception | None = None
        for attempt in range(self.reconnect_limit + 1):
            try:
                result = operation()
                self.counters.consecutive_failures = 0
                return result
            except Exception as exc:  # backend exceptions are normalized here
                last_error = exc
                self.counters.consecutive_failures += 1
                if attempt < self.reconnect_limit:
                    self.counters.reconnects += 1
                    if delay_seconds:
                        time.sleep(delay_seconds)
        raise DeviceServiceError(
            f"device did not recover after {self.reconnect_limit} reconnect attempts: {last_error}"
        ) from last_error


def measure_ppm(observed_hz: float, reference_hz: float) -> float:
    if reference_hz <= 0 or observed_hz <= 0:
        raise DeviceServiceError("calibration frequencies must be positive")
    ppm = (observed_hz - reference_hz) / reference_hz * 1_000_000.0
    if abs(ppm) > 200:
        raise DeviceServiceError("measured frequency error exceeds the supported 200 ppm calibration range")
    return round(ppm, 6)


class IQFixtureRecorder:
    """Atomically publish bounded interleaved IQ bytes plus a JSON sidecar."""

    def __init__(self, directory: Path, max_bytes: int = MAX_IQ_CAPTURE_BYTES) -> None:
        if max_bytes <= 0 or max_bytes > MAX_IQ_CAPTURE_BYTES:
            raise ValueError(f"max_bytes must be between 1 and {MAX_IQ_CAPTURE_BYTES}")
        self.directory = directory
        self.max_bytes = max_bytes

    def record(self, name: str, chunks: Iterable[bytes], metadata: dict, duration_seconds: float) -> tuple[Path, Path]:
        if not 0 < duration_seconds <= MAX_IQ_CAPTURE_SECONDS:
            raise DeviceServiceError(f"IQ capture duration must be between 0 and {MAX_IQ_CAPTURE_SECONDS:g} seconds")
        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", name).strip("_")[:80]
        if not safe_name:
            raise DeviceServiceError("IQ fixture name must contain a filename-safe character")
        self.directory.mkdir(parents=True, exist_ok=True)
        destination = self.directory / f"{safe_name}.iq"
        descriptor, temporary = tempfile.mkstemp(prefix=f".{safe_name}.", suffix=".tmp", dir=self.directory)
        size = 0
        digest = hashlib.sha256()
        try:
            with os.fdopen(descriptor, "wb") as handle:
                for chunk in chunks:
                    if not isinstance(chunk, bytes):
                        raise DeviceServiceError("IQ source produced a non-bytes chunk")
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise DeviceServiceError(f"IQ capture exceeds the configured {self.max_bytes}-byte limit")
                    handle.write(chunk)
                    digest.update(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
        sidecar = destination.with_suffix(".json")
        manifest = {**metadata, "duration_seconds": duration_seconds, "bytes": size, "sha256": digest.hexdigest()}
        _atomic_json(sidecar, manifest)
        return destination, sidecar


def verify_artifact(path: Path, expected_sha256: str) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        raise DeviceServiceError("expected artifact checksum is not a SHA-256 digest")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if not hmac.compare_digest(digest.lower(), expected_sha256.lower()):
        raise DeviceServiceError(f"capture service artifact checksum mismatch for {path.name}")


def create_diagnostics_export(destination: Path, status: dict, files: Iterable[Path] = ()) -> Path:
    """Create a bounded archive with common identifiers recursively redacted."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    redacted = _redact(status)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("capture-status.json", json.dumps(redacted, indent=2, sort_keys=True))
        for path in files:
            if path.is_file() and path.stat().st_size <= 5 * 1024 * 1024:
                archive.write(path, f"files/{path.name}")
    return destination


def _redact(value):
    sensitive = {"serial", "device_id", "stable_id", "source_id", "channel_id", "radio_id", "token", "password"}
    if isinstance(value, dict):
        return {key: "[redacted]" if key.lower() in sensitive else _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _atomic_json(path: Path, value: dict) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


class DeterministicDeviceBackend:
    def probe(self) -> Iterable[dict]:
        return ({
            "driver": "fixture",
            "serial": "offline-1",
            "label": "Offline IQ fixture device",
            "sample_rates": [1_024_000, 2_048_000],
            "frequency_min_hz": 24_000_000,
            "frequency_max_hz": 1_766_000_000,
        },)


def descriptor_dict(descriptor: DeviceDescriptor) -> dict:
    return asdict(descriptor)
