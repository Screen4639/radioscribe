"""Offline conformance runner for versioned capture-plugin fixture packs."""

import json
from dataclasses import dataclass
from pathlib import Path

from .base import CapturePlugin


@dataclass(frozen=True)
class ConformanceFailure:
    filename: str
    reason: str


def run_fixture_pack(plugin: CapturePlugin, fixture_path: Path) -> tuple[ConformanceFailure, ...]:
    """Validate a plugin against recordings metadata without live hardware."""
    plugin.validate_contract()
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    if payload.get("plugin") != plugin.name or payload.get("api_version") != plugin.api_version:
        return (ConformanceFailure(str(fixture_path), "fixture plugin/API version does not match"),)

    failures: list[ConformanceFailure] = []
    for case in payload.get("cases", []):
        parsed = plugin.parse_filename(case["filename"])
        expected = case.get("expected")
        if expected is None:
            if parsed is not None:
                failures.append(ConformanceFailure(case["filename"], "expected filename rejection"))
            continue
        actual = None if parsed is None else {
            "ts": parsed.ts.isoformat(),
            "system_name": parsed.system_name,
            "talkgroup_id": parsed.talkgroup_id,
            "radio_id": parsed.radio_id,
        }
        if actual != expected:
            failures.append(ConformanceFailure(case["filename"], f"expected {expected!r}, got {actual!r}"))
    return tuple(failures)
