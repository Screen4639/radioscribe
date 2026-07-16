"""Extension point for per-call GPS location, kept separate from plugins/
(which is specifically about capture-tool filename parsing -- a different
axis of extensibility).

No implementation ships today: directly checked this user's own SDRTrunk
event/decoded-message logs (1,200 real files) and found zero gps/lat/long
data anywhere. The only "LOCATION" content present is P25 "LOCATION
REGISTRATION" (which site/system a radio is registered on), unrelated to
physical coordinates. This module exists so that if/when a real data source
shows up (a GPS-equipped radio's location bursts, a USB GPS puck on this
PC, etc.), wiring it in is a small change here rather than a rewrite --
NullLocationPlugin (the default) always returns None, so the feature stays
fully inert until then.
"""

from abc import ABC, abstractmethod


class LocationPlugin(ABC):
    @abstractmethod
    def get_location(self, record: dict) -> tuple[float, float] | None:
        """Given the call record about to be logged (same dict passed to
        logstore.insert_call), return (latitude, longitude) if this call has
        known location data, else None."""


class NullLocationPlugin(LocationPlugin):
    def get_location(self, record: dict) -> tuple[float, float] | None:
        return None
