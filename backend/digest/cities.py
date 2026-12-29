"""Cities the digest knows about, and the time window a digest run covers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

# A club night that starts at 01:00 belongs to the evening before it, so the
# digest's "day" runs 06:00 → 06:00 local time rather than midnight → midnight.
NIGHT_ROLLOVER_HOUR = 6


@dataclass(frozen=True)
class City:
    key: str        # lookup key, e.g. "barcelona"
    name: str       # display name
    country: str    # ISO-3166 alpha-2
    tz: str         # IANA timezone
    lat: float
    lon: float
    # Where the reader is staying: (label, regex over venue / address / area).
    # Events there get a small "near you" nudge in the pre-sort; None = no nudge.
    home_area: Optional[Tuple[str, str]] = None

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)


CITIES = {
    "barcelona": City("barcelona", "Barcelona", "ES", "Europe/Madrid", 41.3851, 2.1734),
    # Centred on Palermo Soho (Plaza Serrano), where Gavin is staying, not on the
    # Obelisco: radius-based sources then reach the whole city and the northern
    # suburbs' river-side venues without drifting south.
    "buenos-aires": City(
        "buenos-aires", "Buenos Aires", "AR", "America/Argentina/Buenos_Aires", -34.5889, -58.4306,
        home_area=("near you (Palermo)", r"palermo|villa crespo|chacarita|colegiales|plaza serrano|plaza italia|comuna 1[45]"),
    ),
    # Centred on Union Square, Manhattan: radius-based sources then reach all of
    # Manhattan, Brooklyn's and Queens' venue districts (Williamsburg, Bushwick,
    # Ridgewood, Long Island City) and the arenas.  No home_area: we do not know
    # which neighbourhood Gavin is staying in.
    "new-york": City("new-york", "New York", "US", "America/New_York", 40.7359, -73.9911),
}

# Other spellings people type for a city key.
ALIASES = {
    "nyc": "new-york",
    "ny": "new-york",
    "new-york-city": "new-york",
}

# The city a run covers when --city is not given.  Gavin moved from Barcelona
# to Buenos Aires in December 2026, spent three weeks in New York City from
# 15 December and is back in Buenos Aires (Palermo Soho) from 29 December 2026;
# change this one line to move the digest.
DEFAULT_CITY = "buenos-aires"


def get_city(key: str) -> City:
    try:
        norm = key.strip().lower().replace(" ", "-").replace("_", "-")
        return CITIES[ALIASES.get(norm, norm)]
    except KeyError:
        raise ValueError("unknown city %r (known: %s)" % (key, ", ".join(sorted(CITIES))))


def collection_window(city: City, now: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    """Window collectors must cover: [today 00:00, day-after-tomorrow 06:00) local.

    It starts at midnight rather than "now" so that things already under way
    (an all-day market, a festival) are still collected; what has finished is
    dropped later, when events are bucketed into today / tomorrow.
    """
    local_now = (now or datetime.now(city.zone)).astimezone(city.zone)
    start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=2)).replace(hour=NIGHT_ROLLOVER_HOUR)
    return start, end
