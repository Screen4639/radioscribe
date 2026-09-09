"""Versioned, transport-neutral boundary for native capture providers.

API v1's in-process values remain source compatible. Protocol v2 adds strict
wire messages for an offline simulator and future supervised capture service;
it does not bundle or claim support for radio hardware.
"""

from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Final, Iterator, Mapping


CAPTURE_PROTOCOL_VERSION: Final = 2
MAX_WIRE_MESSAGE_BYTES: Final = 1024 * 1024
MAX_AUDIO_CHUNK_BYTES: Final = 256 * 1024


class CaptureProtocolError(ValueError):
    """A capture-service message is incompatible, invalid, or unsafe."""


class CaptureEventKind(str, Enum):
    SOURCE_READY = "source_ready"
    SOURCE_STOPPED = "source_stopped"
    HEARTBEAT = "heartbeat"
    SIGNAL_ACQUIRED = "signal_acquired"
    SIGNAL_LOST = "signal_lost"
    CONTROL_CHANNEL = "control_channel"
    CALL_GRANT = "call_grant"
    CALL_STARTED = "call_started"
    AUDIO = "audio"
    CALL_ENDED = "call_ended"
    SOURCE_ERROR = "source_error"
    DECODER_METRIC = "decoder_metric"
    DROPPED_SAMPLES = "dropped_samples"
    TUNER_SATURATED = "tuner_saturated"


class CaptureCommandKind(str, Enum):
    PROBE = "probe"
    CONFIGURE = "configure"
    START = "start"
    STOP = "stop"
    STATUS = "status"
    RELOAD_CHANNELS = "reload_channels"
    RECORD_IQ_FIXTURE = "record_iq_fixture"


@dataclass(frozen=True)
class CaptureCommand:
    kind: CaptureCommandKind
    request_id: str
    payload: Mapping[str, Any] | None = None
    protocol_version: int = CAPTURE_PROTOCOL_VERSION


@dataclass(frozen=True)
class CaptureEvent:
    kind: CaptureEventKind
    occurred_at: datetime
    call_id: str | None = None
    audio: bytes | None = None
    system_name: str | None = None
    talkgroup_id: str | None = None
    radio_id: str | None = None
    error: str | None = None
    protocol_version: int = 1
    instance_id: str | None = None
    sequence: int | None = None
    request_id: str | None = None
    source_id: str | None = None
    channel_id: str | None = None
    frequency_hz: int | None = None
    modulation: str | None = None
    radio_protocol: str | None = None
    timeslot: int | None = None
    encrypted: bool | None = None
    end_reason: str | None = None
    metrics: Mapping[str, float | int | str | bool | None] | None = None
    metadata: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class CaptureSourceInfo:
    provider: str
    device: str
    protocols: tuple[str, ...]
    sample_rates: tuple[int, ...]


class NativeCaptureSource(ABC):
    """Lifecycle contract implemented by native or simulated backends."""

    @abstractmethod
    def describe(self) -> CaptureSourceInfo: ...

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def events(self) -> Iterator[CaptureEvent]: ...

    @abstractmethod
    def stop(self) -> None: ...


def _nonempty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaptureProtocolError(f"{field} must be a non-empty string")
    return value


def _utc_datetime(value: Any) -> datetime:
    if not isinstance(value, str):
        raise CaptureProtocolError("occurred_at must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CaptureProtocolError("occurred_at must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise CaptureProtocolError("occurred_at must include a timezone")
    return parsed.astimezone(timezone.utc)


def _optional_int(value: Any, field: str, minimum: int = 0) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise CaptureProtocolError(f"{field} must be an integer >= {minimum}")
    return value


def encode_wire_message(message: CaptureCommand | CaptureEvent) -> str:
    """Serialize one bounded v2 message without a trailing newline."""
    if isinstance(message, CaptureCommand):
        if message.protocol_version != CAPTURE_PROTOCOL_VERSION:
            raise CaptureProtocolError(f"unsupported capture protocol {message.protocol_version}")
        payload: dict[str, Any] = {
            "message_type": "command",
            "protocol_version": message.protocol_version,
            "kind": message.kind.value,
            "request_id": _nonempty_string(message.request_id, "request_id"),
            "payload": dict(message.payload or {}),
        }
    else:
        if message.protocol_version != CAPTURE_PROTOCOL_VERSION:
            raise CaptureProtocolError(f"unsupported capture protocol {message.protocol_version}")
        if message.sequence is None or message.sequence < 0:
            raise CaptureProtocolError("sequence must be a non-negative integer for protocol v2")
        payload = {
            "message_type": "event",
            "protocol_version": message.protocol_version,
            "kind": message.kind.value,
            "occurred_at": message.occurred_at.astimezone(timezone.utc).isoformat(),
            "instance_id": _nonempty_string(message.instance_id, "instance_id"),
            "sequence": message.sequence,
        }
        optional = {
            "request_id": message.request_id,
            "source_id": message.source_id,
            "channel_id": message.channel_id,
            "call_id": message.call_id,
            "system_name": message.system_name,
            "talkgroup_id": message.talkgroup_id,
            "radio_id": message.radio_id,
            "error": message.error,
            "frequency_hz": message.frequency_hz,
            "modulation": message.modulation,
            "radio_protocol": message.radio_protocol,
            "timeslot": message.timeslot,
            "encrypted": message.encrypted,
            "end_reason": message.end_reason,
            "metrics": dict(message.metrics) if message.metrics is not None else None,
            "metadata": dict(message.metadata) if message.metadata is not None else None,
        }
        payload.update({key: value for key, value in optional.items() if value is not None})
        if message.audio is not None:
            if len(message.audio) > MAX_AUDIO_CHUNK_BYTES:
                raise CaptureProtocolError(f"audio chunk exceeds {MAX_AUDIO_CHUNK_BYTES} bytes")
            payload["audio_base64"] = base64.b64encode(message.audio).decode("ascii")

    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    if len(encoded.encode("utf-8")) > MAX_WIRE_MESSAGE_BYTES:
        raise CaptureProtocolError(f"wire message exceeds {MAX_WIRE_MESSAGE_BYTES} bytes")
    return encoded


def decode_wire_message(line: str | bytes) -> CaptureCommand | CaptureEvent:
    """Parse and validate one v2 command or event."""
    raw = line.encode("utf-8") if isinstance(line, str) else line
    if len(raw) > MAX_WIRE_MESSAGE_BYTES:
        raise CaptureProtocolError(f"wire message exceeds {MAX_WIRE_MESSAGE_BYTES} bytes")
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CaptureProtocolError("capture message is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise CaptureProtocolError("capture message must be a JSON object")
    if value.get("protocol_version") != CAPTURE_PROTOCOL_VERSION:
        raise CaptureProtocolError(f"unsupported capture protocol {value.get('protocol_version')!r}")

    message_type = value.get("message_type")
    if message_type == "command":
        try:
            command_kind = CaptureCommandKind(value.get("kind"))
        except ValueError as exc:
            raise CaptureProtocolError(f"unknown capture command {value.get('kind')!r}") from exc
        command_payload = value.get("payload", {})
        if not isinstance(command_payload, dict):
            raise CaptureProtocolError("payload must be an object")
        return CaptureCommand(command_kind, _nonempty_string(value.get("request_id"), "request_id"), command_payload)
    if message_type != "event":
        raise CaptureProtocolError("message_type must be 'command' or 'event'")
    try:
        event_kind = CaptureEventKind(value.get("kind"))
    except ValueError as exc:
        raise CaptureProtocolError(f"unknown capture event {value.get('kind')!r}") from exc
    sequence = _optional_int(value.get("sequence"), "sequence")
    if sequence is None:
        raise CaptureProtocolError("sequence is required")
    metrics = value.get("metrics")
    metadata = value.get("metadata")
    if metrics is not None and not isinstance(metrics, dict):
        raise CaptureProtocolError("metrics must be an object")
    if metadata is not None and not isinstance(metadata, dict):
        raise CaptureProtocolError("metadata must be an object")
    audio = None
    if "audio_base64" in value:
        try:
            audio = base64.b64decode(value["audio_base64"], validate=True)
        except (ValueError, TypeError) as exc:
            raise CaptureProtocolError("audio_base64 is invalid") from exc
        if len(audio) > MAX_AUDIO_CHUNK_BYTES:
            raise CaptureProtocolError(f"audio chunk exceeds {MAX_AUDIO_CHUNK_BYTES} bytes")
    encrypted = value.get("encrypted")
    if encrypted is not None and not isinstance(encrypted, bool):
        raise CaptureProtocolError("encrypted must be true or false")

    def optional_string(field: str) -> str | None:
        item = value.get(field)
        if item is not None and not isinstance(item, str):
            raise CaptureProtocolError(f"{field} must be a string")
        return item

    return CaptureEvent(
        kind=event_kind,
        occurred_at=_utc_datetime(value.get("occurred_at")),
        call_id=optional_string("call_id"),
        audio=audio,
        system_name=optional_string("system_name"),
        talkgroup_id=optional_string("talkgroup_id"),
        radio_id=optional_string("radio_id"),
        error=optional_string("error"),
        protocol_version=CAPTURE_PROTOCOL_VERSION,
        instance_id=_nonempty_string(value.get("instance_id"), "instance_id"),
        sequence=sequence,
        request_id=optional_string("request_id"),
        source_id=optional_string("source_id"),
        channel_id=optional_string("channel_id"),
        frequency_hz=_optional_int(value.get("frequency_hz"), "frequency_hz", 1),
        modulation=optional_string("modulation"),
        radio_protocol=optional_string("radio_protocol"),
        timeslot=_optional_int(value.get("timeslot"), "timeslot", 0),
        encrypted=encrypted,
        end_reason=optional_string("end_reason"),
        metrics=metrics,
        metadata=metadata,
    )
