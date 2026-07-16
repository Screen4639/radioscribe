"""Parses SDRTrunk's local playlist/alias XML file to look up talkgroup
friendly names -- these are often originally sourced from RadioReference by
the user (or a community-maintained alias set) when they set up SDRTrunk, so
reading them directly avoids needing a RadioReference account of our own.

Confirmed file format (SDRTrunk 0.6.x, playlist version 4):
    <playlist version="4">
      <alias name="31 MONT PD" group="..." color="0" list="...">
        <id type="record"/>
        <id type="talkgroup" value="21298" protocol="APCO25"/>
      </alias>
      ...
    </playlist>
"""

import xml.etree.ElementTree as ET
from pathlib import Path


def parse_playlist(path: str) -> dict:
    """Returns {talkgroup_id: alias_name} for every <alias> with a talkgroup
    id child. If the same talkgroup id appears under more than one alias,
    the first one encountered wins."""
    tree = ET.parse(Path(path))
    root = tree.getroot()

    mapping: dict[str, str] = {}
    for alias in root.iter("alias"):
        name = alias.get("name")
        if not name:
            continue
        for id_el in alias.findall("id"):
            if id_el.get("type") != "talkgroup":
                continue
            value = id_el.get("value")
            if value and value not in mapping:
                mapping[value] = name
            break
    return mapping
