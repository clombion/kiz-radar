"""Where the terminal of an airport is, on OpenStreetMap, by Nominatim (as pipeline/geocode.py asks it, one request a
second at most): where a trip from the airport into a city starts (pipeline/measure.py). An airport's own point is
often on a runway, and the most used stop near it can be outside the airport. Of several terminals, the largest."""

import math
import re

from pydantic import BaseModel, ConfigDict, TypeAdapter

from pipeline import geocode, web
from pipeline.calls import Declined
from pipeline.records import Spot
from pipeline.transitous import Point

DEGREES = 0.03  # how far from an airport's point its terminal may be, in degrees of latitude (about 3 km)
MOST = 40  # the most Nominatim answers
# the names of terminals no traveller on an airline lands at: cargo, private flights, the military
NOT_FOR_TRAVELLERS = re.compile(
    r'cargo|fret|freight|general aviation|aviazione generale|aviation générale|private|executive|\bvip\b|\bfbo\b|heli'
    r'|military|old |former|disused',
    re.IGNORECASE,
)


class Building(BaseModel):
    """A terminal as Nominatim answers it: its middle, its name when it has one, and the box round it (south, north,
    west, east)."""

    model_config = ConfigDict(extra='ignore', frozen=True)

    lat: float
    lon: float
    name: str = ''
    boundingbox: tuple[float, float, float, float]

    @property
    def size(self) -> float:
        south, north, west, east = self.boundingbox
        return (north - south) * (east - west)


BUILDINGS: TypeAdapter[list[Building]] = TypeAdapter(list[Building])


def terminal(airport: Point) -> Spot | Declined | None:
    """The largest passenger terminal within DEGREES of an airport's point; none when the map has none."""
    wide = DEGREES / math.cos(math.radians(airport.lat))
    query = {
        'q': '[aeroway=terminal]',
        'viewbox': f'{airport.lon - wide},{airport.lat - DEGREES},{airport.lon + wide},{airport.lat + DEGREES}',
        'bounded': '1',
        'format': 'jsonv2',
        'limit': str(MOST),
    }
    found = web.answer(geocode.SEARCH, query, BUILDINGS)
    if isinstance(found, Declined):
        return found
    best = max((b for b in found if not NOT_FOR_TRAVELLERS.search(b.name)), key=lambda b: b.size, default=None)
    return None if best is None else Spot(lat=round(best.lat, 5), lon=round(best.lon, 5), name=best.name)
