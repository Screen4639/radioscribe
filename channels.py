"""Resolves a parsed call's talkgroup/system against config.yaml's
monitoring_groups, deciding whether -- and how -- RadioScribe should record
and/or transcribe it.

A channel is a logical radio source (a talkgroup, optionally scoped to a
system), not an independently-tuned SDR frequency -- SDRTrunk (or another
capture tool) already owns reception/tuning/trunking upstream; this module
only organizes the files that land in recordings_dir.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChannelDecision:
    matched: bool
    channel_id: str | None
    channel_name: str | None
    group_id: str | None
    group_name: str | None
    recording_enabled: bool
    transcribe_enabled: bool
    priority: str  # primary | secondary | none


# monitoring_groups is empty: legacy behavior -- record and transcribe
# everything, exactly like every RadioScribe release before this feature.
# priority="secondary" (not "none") -- transcribe_enabled=True always needs
# a real queue priority (see rsconfig._validate_monitoring_groups's own
# "secondary if transcribe_enabled else none" rule); "secondary" behaves as
# plain FIFO when there's no configured Primary channel to compete with,
# and next_queued_call() only ever looks for 'primary'/'secondary' rows --
# a queued row stuck at priority="none" would never be picked up at all.
_LEGACY = ChannelDecision(
    matched=True,
    channel_id=None,
    channel_name=None,
    group_id=None,
    group_name=None,
    recording_enabled=True,
    transcribe_enabled=True,
    priority="secondary",
)

# monitoring_groups is non-empty but this talkgroup isn't listed under any
# channel: not wanted, don't keep a copy (see the Monitoring Groups plan's
# confirmed retention decision).
_UNLISTED = ChannelDecision(
    matched=False,
    channel_id=None,
    channel_name=None,
    group_id=None,
    group_name=None,
    recording_enabled=False,
    transcribe_enabled=False,
    priority="none",
)


class ChannelIndex:
    """Built once per config load (talkgroup routing doesn't change without
    a restart today), then queried cheaply per file."""

    def __init__(self, monitoring_groups: list):
        self.configured = bool(monitoring_groups)
        self._exact: dict[tuple[str, str], ChannelDecision] = {}
        self._agnostic: dict[str, ChannelDecision] = {}

        for group in monitoring_groups:
            if not group.get("enabled", True):
                continue
            for channel in group["channels"]:
                decision = ChannelDecision(
                    matched=True,
                    channel_id=channel["id"],
                    channel_name=channel.get("name", channel["id"]),
                    group_id=group["id"],
                    group_name=group.get("name", group["id"]),
                    recording_enabled=channel["recording_enabled"],
                    transcribe_enabled=channel["transcribe_enabled"],
                    priority=channel["priority"],
                )
                talkgroup_id = str(channel["talkgroup_id"])
                system_name = channel.get("system_name") or ""
                if system_name:
                    self._exact[(talkgroup_id, system_name)] = decision
                else:
                    self._agnostic[talkgroup_id] = decision

    def resolve(self, talkgroup_id, system_name: str | None = None) -> ChannelDecision:
        if not self.configured:
            return _LEGACY
        if talkgroup_id is None:
            return _UNLISTED

        talkgroup_id = str(talkgroup_id)
        if system_name:
            exact = self._exact.get((talkgroup_id, system_name))
            if exact is not None:
                return exact
        return self._agnostic.get(talkgroup_id, _UNLISTED)
