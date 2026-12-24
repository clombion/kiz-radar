"""The airports a festival can fly to (records.Airport), and the flight a trip to it takes: from home (the airport
marked home), to an airport within MAX_AIRPORT_KM of its city (pipeline/cities.py; its candidates, the nearest first).
A fare is searched for the Friday of its weekend (weekend_friday); the site's links to a search of its flights are for
its stay (stay). The one rule for the site's events and for the weekends fares searches."""

import argparse
import csv
import datetime as dt
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from pipeline import cities, export
from pipeline.cities import km
from pipeline.countries import NAMES
from pipeline.enums import Listing, TripStart
from pipeline.records import Airport, City, Record, Routed, Way, day_of, today

MAX_AIRPORT_KM = 250
MOST_MINUTES = 240  # the longest trip by public transport into a city an airport is a gateway with
FRIDAY, LATEST_START = 4, 3  # a Friday's weekday; a trip leaves on the Friday after a start this many days before
NOON = dt.time(12)  # a festival that ends before it ends in the night before: its last party, run over
DAY = dt.timedelta(days=1)


def known() -> list[Airport]:
    return Airport.read()


def home() -> str:
    """The airport flights leave from: the one airports.csv marks home."""
    marked = [a.code for a in known() if a.home]
    if len(marked) != 1:
        sys.exit(f'airports.csv: {len(marked)} airports marked home: one is where flights leave from')
    return marked[0]


class Candidate(NamedTuple):
    """An airport a festival can fly to, and how far it is from the festival's city, in whole km."""

    airport: str
    km: int


class Placed(NamedTuple):
    """Where a festival is, the airport it flies to first with how far it is, when one is near enough, and every
    airport near enough (candidates), the nearest first."""

    lat: float
    lon: float
    airport: str | None
    km: int | None
    candidates: tuple[Candidate, ...]


def flown(
    city: City, to: Sequence[Airport], gateways: Sequence[str] | None, near: Sequence[Candidate]
) -> list[Candidate]:
    """The airports a festival in city flies to: its decision's gateways (claims.gateways) when it has one, in its
    order, each with how far it is; else every airport near enough (near), the nearest first. Each is searched for
    any flight, the first as the festival's nearest, the others less often (fare_weekends); the site lists them in
    this order, and its search of them all compares them in it."""
    if gateways is None:
        return list(near)
    by_code = {a.code: a for a in to}
    return [
        Candidate(g, round(km(city.lat, city.lon, by_code[g].lat, by_code[g].lon))) for g in gateways if g in by_code
    ]


def placed(city: City | None, to: Sequence[Airport]) -> Placed | None:
    """The festival's place when its city is known, with every airport of to within MAX_AIRPORT_KM of it, the nearest
    first (by code when two are as far)."""
    if city is None:
        return None
    near = tuple(
        Candidate(code, round(dist))
        for dist, code in sorted((km(city.lat, city.lon, a.lat, a.lon), a.code) for a in to)
        if dist <= MAX_AIRPORT_KM
    )
    first = near[0] if near else None
    return Placed(
        city.lat, city.lon, None if first is None else first.airport, None if first is None else first.km, near
    )


def ground() -> dict[tuple[str, str], Way]:
    """The trips by public transport the site says the time of, by city key and airport: those measured from the
    airport's terminal (pipeline/measure.py) that take MOST_MINUTES at most."""
    return {
        (r.city, r.airport): r.found
        for r in Routed.read()
        if r.start == TripStart.TERMINAL and r.found is not None and r.found.minutes <= MOST_MINUTES
    }


def weekend_friday(start: dt.date) -> dt.date:
    """The Friday a Fri→Mon trip would leave on: the event's own Friday, or the next one for a Wed/Thu start."""
    off = (FRIDAY - start.weekday()) % 7
    return start + dt.timedelta(days=off if off <= LATEST_START else off - 7)


class Stay(NamedTuple):
    """The days a trip to a festival flies out and back on."""

    out: dt.date
    back: dt.date


def stay(start: str, end: str) -> Stay:
    """The stay a festival's flights are searched for, from its start and its end as kizomba-world gives them, in the
    festival's own time: out on the day it starts; back on the day it ends when it ends before noon (its last night,
    run over), else the day after, an end with no time being a whole day; one night at least."""
    out, last = day_of(start), day_of(end)
    time = end[len(last.isoformat()) :].strip()
    over = time != '' and dt.time.fromisoformat(time) < NOON
    return Stay(out, max(last if over else last + DAY, out + DAY))


# an airport OurAirports (ourairports.com/data, public domain) lists that a festival can fly to: a large or medium one,
# with an IATA code and scheduled service, as Google Flights searches
SERVED = {'large_airport', 'medium_airport'}
IATA = re.compile(r'[A-Z]{3}')


class Listed(Record):
    """A festival still to come, listed and not cancelled: its city."""

    city: str | None
    country: str | None


class Offered(NamedTuple):
    """An airport as OurAirports lists it, not yet checked: only those near a festival become Airport records, so an
    airport far away with a country the site does not know never stops the step."""

    code: str
    name: str
    city: str
    country_code: str
    lat: float
    lon: float

    def airport(self) -> Airport:
        """The airport, as airports.csv lists one a festival can fly to."""
        return Airport(
            code=self.code,
            name=self.name,
            city=self.city,
            country_code=self.country_code,
            lat=self.lat,
            lon=self.lon,
            home=False,
        )


def served(rows: Iterable[Mapping[str, str]]) -> list[Offered]:
    """The airports of OurAirports' airports.csv rows that have scheduled service and an IATA code."""
    return [
        Offered(
            code=r['iata_code'],
            name=r['name'],
            city=r['municipality'] or r['name'],
            country_code=r['iso_country'],
            lat=round(float(r['latitude_deg']), 3),
            lon=round(float(r['longitude_deg']), 3),
        )
        for r in rows
        if r['type'] in SERVED and r['scheduled_service'] == 'yes' and IATA.fullmatch(r['iata_code'])
    ]


def wanted(near: Iterable[City], have: Sequence[Airport], offered: Sequence[Offered]) -> list[Airport]:
    """The airports of offered within MAX_AIRPORT_KM of a festival's city that airports.csv has not yet, by code; one in
    a country the site does not name (Jersey, Gibraltar …) is left out, as no festival's own country is that."""
    have_codes = {a.code for a in have}
    out: dict[str, Airport] = {}
    for c in near:
        for a in offered:
            if (
                a.code not in have_codes
                and a.country_code in NAMES
                and km(c.lat, c.lon, a.lat, a.lon) <= MAX_AIRPORT_KM
            ):
                out[a.code] = a.airport()
    return sorted(out.values(), key=lambda a: a.code)


def festival_cities() -> list[City]:
    """The cities of the festivals to come, listed and not cancelled, by key."""
    with export.opened('ro') as db:
        listed = db.rows(
            Listed,
            "select distinct nullif(city, '') as city, nullif(country, '') as country from events"
            ' where cancelled is not 1 and listing = ? and start_date >= ?',
            (Listing.LISTED, today().isoformat()),
        )
    index = cities.index()
    near = {c.key: c for s in listed if (c := index.of(s.city, s.country))}
    return sorted(near.values(), key=lambda c: c.key)


def offers(source: Path) -> list[Offered]:
    """The airports with scheduled service of OurAirports' airports.csv, at source."""
    with source.open(encoding='utf-8', newline='') as f:
        return served(csv.DictReader(f))


def add(source: Path) -> None:
    """Add to airports.csv every airport with scheduled service (OurAirports' airports.csv, at source) within
    MAX_AIRPORT_KM of a festival to come, naming each; the airports there stay as they are."""
    have = known()
    new = wanted(festival_cities(), have, offers(source))
    for a in new:
        print(f'added {a.code} {a.name} ({a.city}, {a.country_code})')
    Airport.write([*have, *new])
    print(f'{len(new)} airports added; {len(have) + len(new)} in airports.csv')


class Args(argparse.Namespace):
    source: Path = Path()


def main() -> None:
    ap = argparse.ArgumentParser(description='Add the airports festivals to come can fly to, from OurAirports.')
    _ = ap.add_argument('source', type=Path, help="OurAirports' airports.csv (ourairports.com/data), downloaded")
    add(ap.parse_args(namespace=Args()).source)


if __name__ == '__main__':
    main()
