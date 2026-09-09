"""Typed domain values shared by HTTP, workers, storage, and capture plugins.

These deliberately contain no Flask, SQLite, or subprocess behavior.  They are
the stable vocabulary at those boundaries; legacy dictionaries can migrate to
them incrementally without a flag-day rewrite.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping


class JobState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Call:
    occurred_at: datetime
    system_name: str | None
    talkgroup_id: str | None
    radio_id: str | None
    audio_path: str
    id: int | None = None
    transcript: str | None = None


@dataclass(frozen=True)
class Channel:
    id: str
    name: str
    talkgroup_id: str
    group_id: str
    system_name: str | None = None
    transcribe: bool = True


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    state: JobState
    created_at: datetime
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class User:
    username: str
    role: str
    approved: bool
    personnel_access: bool = False


@dataclass(frozen=True)
class AuditEvent:
    occurred_at: datetime
    actor: str | None
    action: str
    target: str | None
    outcome: str
    session_id: str | None = None
    remote_address: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
