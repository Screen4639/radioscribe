"""SDRTrunk capture plugin.

Filename parsing verified against 645 real recordings from a live Ohio
MARCS-IP P25 system, e.g.:
  20260713_213027Ohio_MARCS-IP_Statewide_TO_52730_FROM_9257928.mp3

Patched talkgroups get a "P" prefix and may carry a bracketed patched-to id
(TO_P51723_[51730]), the FROM radio id is sometimes absent, and SDRTrunk
appends _V2/_V3 to avoid filename collisions -- all seen in real recordings.
"""

import re
from datetime import datetime

from .base import CapturePlugin, ParsedCall

FILENAME_PREFIX_RE = re.compile(r"^(?P<date>\d{8})_(?P<time>\d{6})")
TALKGROUP_TAIL_RE = re.compile(
    r"^P?(?P<talkgroup>\d+)(?:_\[(?P<patch_target>\d+)\])?"
    r"(?:_FROM_(?P<radio>\d+))?(?:_V\d+)?$",
    re.IGNORECASE,
)


class SDRTrunkPlugin(CapturePlugin):
    name = "sdrtrunk"
    file_glob = "*.mp3"

    def parse_filename(self, name: str) -> ParsedCall | None:
        if not name.lower().endswith(".mp3"):
            return None
        body = name[:-4]

        prefix_match = FILENAME_PREFIX_RE.match(body)
        if not prefix_match:
            return None
        rest = body[prefix_match.end():]

        to_idx = rest.rfind("_TO_")
        if to_idx == -1:
            return None
        system = rest[:to_idx].strip("_") or None
        tail = rest[to_idx + len("_TO_"):]

        tail_match = TALKGROUP_TAIL_RE.match(tail)
        if not tail_match:
            return None

        ts = datetime.strptime(prefix_match.group("date") + prefix_match.group("time"), "%Y%m%d%H%M%S")
        # Prefer the bracketed "patched to" id -- it's the talkgroup a user is
        # likely to have actually named, since patch ids are often ephemeral.
        talkgroup_id = tail_match.group("patch_target") or tail_match.group("talkgroup")

        return ParsedCall(
            ts=ts,
            system_name=system,
            talkgroup_id=talkgroup_id,
            radio_id=tail_match.group("radio"),
        )
