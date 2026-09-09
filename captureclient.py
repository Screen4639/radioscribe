"""Defensive RadioScribe-side consumer for capture protocol v2 events."""

from __future__ import annotations

import hashlib
import os
import queue
import subprocess
import threading
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from captureapi import (
    CaptureCommand,
    CaptureEvent,
    CaptureEventKind,
    CaptureProtocolError,
    decode_wire_message,
    encode_wire_message,
)


@dataclass(frozen=True)
class CompletedNativeCall:
    call_id: str
    audio_path: Path
    started: CaptureEvent
    ended: CaptureEvent


class CaptureProtocolSession:
    """Reject cross-instance, conflicting duplicate, and out-of-order events."""

    def __init__(self) -> None:
        self.instance_id: str | None = None
        self.last_sequence = -1
        self._digests: dict[int, bytes] = {}

    def accept(self, line: str | bytes) -> CaptureEvent | None:
        message = decode_wire_message(line)
        if not isinstance(message, CaptureEvent):
            raise CaptureProtocolError("capture client expected an event")
        if self.instance_id is None:
            self.instance_id = message.instance_id
        elif message.instance_id != self.instance_id:
            raise CaptureProtocolError("capture service instance changed without a new session")
        assert message.sequence is not None
        digest = hashlib.sha256(encode_wire_message(message).encode("utf-8")).digest()
        prior = self._digests.get(message.sequence)
        if prior is not None:
            if prior != digest:
                raise CaptureProtocolError("conflicting duplicate sequence")
            return None
        if message.sequence <= self.last_sequence:
            raise CaptureProtocolError("capture event sequence moved backwards")
        self.last_sequence = message.sequence
        self._digests[message.sequence] = digest
        if len(self._digests) > 4096:
            del self._digests[min(self._digests)]
        return message


class CaptureServiceProcess:
    """Supervise a local JSON-lines capture service with bounded reads."""

    def __init__(self, command: list[str]) -> None:
        if not command:
            raise ValueError("capture service command cannot be empty")
        self.command = command
        self.process: subprocess.Popen[str] | None = None
        self.session = CaptureProtocolSession()
        self.last_event_at: float | None = None
        self._messages: queue.Queue[str | BaseException | None] = queue.Queue(maxsize=1024)
        self._reader: threading.Thread | None = None

    def start(self) -> None:
        if self.process is not None:
            raise RuntimeError("capture service is already started")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=creationflags,
        )
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()

    def _read_stdout(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        try:
            for line in self.process.stdout:
                self._messages.put(line)
        except BaseException as exc:
            self._messages.put(exc)
        finally:
            self._messages.put(None)

    def send(self, command: CaptureCommand) -> None:
        if self.process is None or self.process.poll() is not None or self.process.stdin is None:
            raise CaptureProtocolError("capture service is not running")
        try:
            self.process.stdin.write(encode_wire_message(command) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise CaptureProtocolError("capture service command pipe failed") from exc

    def receive(self, timeout_seconds: float = 5.0) -> CaptureEvent | None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        try:
            item = self._messages.get(timeout=timeout_seconds)
        except queue.Empty as exc:
            raise CaptureProtocolError("capture service heartbeat/event timeout") from exc
        if isinstance(item, BaseException):
            raise CaptureProtocolError("capture service reader failed") from item
        if item is None:
            code = None if self.process is None else self.process.poll()
            raise CaptureProtocolError(f"capture service exited unexpectedly (code {code})")
        event = self.session.accept(item)
        if event is not None:
            self.last_event_at = time.monotonic()
        return event

    def require_recent_event(self, max_age_seconds: float) -> None:
        if max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be positive")
        if self.last_event_at is None or time.monotonic() - self.last_event_at > max_age_seconds:
            raise CaptureProtocolError("capture service heartbeat is stale")

    def close(self, timeout_seconds: float = 3.0) -> None:
        process = self.process
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()
        try:
            process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=timeout_seconds)
        finally:
            self.process = None


class NativeCallAssembler:
    """Assemble bounded event audio into atomic completed-call artifacts."""

    def __init__(self, spool_dir: Path, max_call_bytes: int = 100 * 1024 * 1024) -> None:
        self.spool_dir = spool_dir
        self.max_call_bytes = max_call_bytes
        self._calls: dict[str, tuple[CaptureEvent, bytearray]] = {}

    def consume(self, event: CaptureEvent) -> CompletedNativeCall | None:
        call_id = event.call_id
        if event.kind is CaptureEventKind.CALL_STARTED:
            if not call_id:
                raise CaptureProtocolError("call_started requires call_id")
            if call_id in self._calls:
                raise CaptureProtocolError(f"call {call_id!r} already started")
            self._calls[call_id] = (event, bytearray())
        elif event.kind is CaptureEventKind.AUDIO:
            if not call_id or call_id not in self._calls or event.audio is None:
                raise CaptureProtocolError("audio requires an active call and audio bytes")
            audio = self._calls[call_id][1]
            if len(audio) + len(event.audio) > self.max_call_bytes:
                del self._calls[call_id]
                raise CaptureProtocolError(f"call {call_id!r} exceeds configured audio limit")
            audio.extend(event.audio)
        elif event.kind is CaptureEventKind.CALL_ENDED:
            if not call_id or call_id not in self._calls:
                raise CaptureProtocolError("call_ended requires an active call")
            started, audio = self._calls.pop(call_id)
            self.spool_dir.mkdir(parents=True, exist_ok=True)
            safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in call_id)[:100]
            if not safe_id:
                raise CaptureProtocolError("call_id does not contain a safe filename character")
            destination = self.spool_dir / f"{safe_id}.wav"
            descriptor, temporary_name = tempfile.mkstemp(prefix=f".{safe_id}.", suffix=".tmp", dir=self.spool_dir)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(audio)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary_name, destination)
            except Exception:
                try:
                    os.unlink(temporary_name)
                except FileNotFoundError:
                    pass
                raise
            return CompletedNativeCall(call_id, destination, started, event)
        return None
