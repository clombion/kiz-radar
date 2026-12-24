"""How long a trip by public transport from each airport near a festival city into it takes, measured with Transitous
(pipeline/transitous.py): the evidence a research session decides the city's gateways from (claims.CityClaim,
docs/guides/city-airports.md), and the time the site says a trip from the airport's terminal takes (airports.ground).

For each city of a festival to come (airports.festival_cities), every airport with scheduled service within SCREEN_KM
of it (OurAirports' airports.csv, as the airports step reads it) is:

1. given its terminal (records.Terminal, pipeline/terminals.csv; pipeline/terminals.py), once, where its trips start;
   when the map has none, its station (records.Station, pipeline/stations.csv): the most used stop near it that is
   not a flight's; when there is none either, its trips start at its own point;
2. screened (records.Screened, pipeline/screened.csv), all of a city's airports in one many-to-one search for each of
   ARRIVALS, on a Friday evening; the quickest of them stands, as the search counts waiting as travel;
3. routed (records.Routed, pipeline/routed.csv): a route search leaving in the afternoon of each of the next FRIDAYS
   Fridays, for the airports screened within MOST_MINUTES and the NEAREST nearest whatever their screen, for the time
   the trip takes and the vehicles it takes; the quickest stands, as a holiday's timetable is thinner, and some
   operators publish theirs only days ahead.

An airport routed within MOST_MINUTES that airports.csv has not yet is added to it. A run asks Transitous at most
--most times, one request every transitous.PAUSE seconds, so a run takes about an hour and the first pass days, as
agreed with the Transitous team; each answer is kept as it comes, so a run stopped keeps what it found and the next goes
on from there, and a city measured is not asked about again. A transient failure is waited out once; a second, or a
structural one, stops the run naming it.

    mise run measure -- <OurAirports' airports.csv> --most N
"""

import argparse
import datetime as dt
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from pipeline import airports, geocode, terminals, transitous
from pipeline.airports import MOST_MINUTES, Offered
from pipeline.calls import Declined
from pipeline.cities import km
from pipeline.countries import NAMES
from pipeline.enums import CallCause, TripStart
from pipeline.records import Airport, City, Routed, Screened, Station, Stop, Terminal, Way, today
from pipeline.transitous import Point

SCREEN_KM = 300  # how far from a city an airport may be to be measured
NEAREST = 6  # the airports routed whatever their screen: a screen can miss a trip a route search finds
STATION_DEGREES = 0.02  # how far from an airport's point its station may be, in degrees (about 2 km)
ARRIVALS = tuple(dt.time(18, m) for m in range(0, 60, 10))  # the Friday evening times a screen arrives by
LEAVING = dt.time(15)  # the Friday afternoon time a route search leaves at
BACKOFF = 30  # seconds waited after a transient failure, before trying once more
MOST_REQUESTS = 600  # a run's requests, by default: one run a day
FRIDAY = 4  # its weekday
LEAD_DAYS = 2  # the first Friday measured is at least this many days ahead: near, as timetables are published late
FRIDAYS = 2  # how many Fridays, one after the other, a route is asked for


class SpentError(Exception):
    """The run has asked Transitous as many times as it may."""


class Asker:
    """Transitous's searches as a run asks them: at most `most` requests, transitous.PAUSE apart, a transient failure
    waited out once; a second failure, or a structural one, stops the run."""

    def __init__(self, most: int) -> None:
        self.left = most

    def can(self, n: int) -> None:
        """SpentError unless n more requests may be asked: the searches that stand only together are asked together."""
        if self.left < n:
            raise SpentError

    def ask[T](self, search: Callable[[], T | Declined]) -> T:
        def counted() -> T | Declined:
            self.can(1)
            self.left -= 1
            time.sleep(transitous.PAUSE)
            return search()

        return answered(counted)


def answered[T](search: Callable[[], T | Declined]) -> T:
    """What a search finds, a transient failure waited out once; a second, or a structural one, stops the run."""
    for attempt in range(2):
        match search():
            case Declined(cause=CallCause.TRANSIENT) as d if attempt == 0:
                print(f'{d.why}: waiting {BACKOFF} s, then once more', file=sys.stderr)
                time.sleep(BACKOFF)
            case Declined() as d:
                sys.exit(f'{d.why}: stopped, keeping what was found')
            case found:
                return found
    raise AssertionError  # unreachable: the second attempt returns or exits


def friday(after: dt.date) -> dt.date:
    """The first Friday at least LEAD_DAYS after a day."""
    first = after + dt.timedelta(days=LEAD_DAYS)
    return first + dt.timedelta(days=(FRIDAY - first.weekday()) % 7)


class Clock:
    """The time of day where a city is, by the time zone of the stops near it, asked of Transitous the first time a
    search needs it; UTC, said, when no stop near it names one (and a search there finds no trip)."""

    def __init__(self, city: City, asker: 'Asker', day: dt.date) -> None:
        self.city, self.asker, self.day = city, asker, day
        self.zone: dt.tzinfo | None = None

    def at(self, time_of_day: dt.time, weeks: int = 0) -> dt.datetime:
        """The time of day on the day measured, or so many weeks after it."""
        if self.zone is None:
            to = Point(self.city.lat, self.city.lon)
            found = transitous.zone(self.asker.ask(lambda: transitous.stops(to, STATION_DEGREES)))
            if found is None:
                print(f'{self.city.key}: no stop near it names its time zone: measured in UTC', file=sys.stderr)
            self.zone = dt.UTC if found is None else found
        return dt.datetime.combine(self.day + dt.timedelta(weeks=weeks), time_of_day, self.zone)


def near(city: City, offered: Sequence[Offered]) -> list[Offered]:
    """The airports of offered within SCREEN_KM of a city, in a country the site names, the nearest first."""
    out = [(km(city.lat, city.lon, a.lat, a.lon), a.code, a) for a in offered if a.country_code in NAMES]
    return [a for d, _, a in sorted(out) if d <= SCREEN_KM]


class Starts:
    """Where the trips from each airport start: its terminal, else its station, else its own point; each looked for the
    first time a trip from the airport is asked for, and kept (terminals.csv, stations.csv)."""

    def __init__(self, asker: Asker) -> None:
        self.asker = asker
        self.terminals = {t.airport: t for t in Terminal.read()}
        self.stations = {s.airport: s for s in Station.read()}

    def of(self, airport: Offered) -> tuple[TripStart, Stop | Point]:
        own = Point(airport.lat, airport.lon)
        if airport.code not in self.terminals:
            time.sleep(geocode.PAUSE)
            spot = answered(lambda: terminals.terminal(own))
            self.terminals[airport.code] = Terminal(airport=airport.code, found=spot)
            self.terminals[airport.code].append()
        terminal = self.terminals[airport.code].found
        if terminal is not None:
            return TripStart.TERMINAL, Point(terminal.lat, terminal.lon)
        if airport.code not in self.stations:
            near_it = self.asker.ask(lambda: transitous.stops(own, STATION_DEGREES))
            self.stations[airport.code] = Station(airport=airport.code, found=transitous.station(near_it))
            self.stations[airport.code].append()
        stop = self.stations[airport.code].found
        return (TripStart.POINT, own) if stop is None else (TripStart.STATION, stop)


def point(of: Stop | Point) -> Point:
    return of if isinstance(of, Point) else Point(of.lat, of.lon)


def routed_way(start: Stop | Point, to: Point, clock: Clock, asker: Asker) -> Way | None:
    """The quickest trip leaving in the afternoon of one of the FRIDAYS; none when there is none on any."""
    asker.can(FRIDAYS)
    ways = [
        asker.ask(lambda week=week: transitous.route(start, to, clock.at(LEAVING, week))) for week in range(FRIDAYS)
    ]
    return min((w for w in ways if w is not None), key=lambda w: (w.minutes, w.changes), default=None)


def measure(city: City, candidates: Sequence[Offered], asker: Asker, day: dt.date) -> list[Airport]:
    """Measure a city's airports, keeping each answer as it comes (terminals.csv, stations.csv, screened.csv,
    routed.csv): what is known already is not asked again. The airports it can be reached from within MOST_MINUTES."""
    starts = Starts(asker)
    to, clock = Point(city.lat, city.lon), Clock(city, asker, day)
    screened = {s.airport: s for s in Screened.read() if s.city == city.key}
    unscreened = [a for a in candidates if a.code not in screened]
    if unscreened:
        points = [point(starts.of(a)[1]) for a in unscreened]
        asker.can(len(ARRIVALS) + 1)  # and the city's time zone, the first time
        times = [asker.ask(lambda at=at: transitous.screen(to, points, clock.at(at))) for at in ARRIVALS]
        for i, a in enumerate(unscreened):
            found = [m for t in times if (m := t[i]) is not None]
            screened[a.code] = Screened(city=city.key, airport=a.code, minutes=min(found, default=None), on=today())
            screened[a.code].append()
    routed = {r.airport: r for r in Routed.read() if r.city == city.key}
    for n, a in enumerate(candidates):
        minutes = screened[a.code].minutes
        if a.code in routed or (n >= NEAREST and (minutes is None or minutes > MOST_MINUTES)):
            continue
        kind, start = starts.of(a)
        way = routed_way(start, to, clock, asker)
        routed[a.code] = Routed(city=city.key, airport=a.code, start=kind, found=way, on=today())
        routed[a.code].append()
    return [
        a.airport()
        for a in candidates
        if (r := routed.get(a.code)) is not None and r.found is not None and r.found.minutes <= MOST_MINUTES
    ]


class Args(argparse.Namespace):
    source: Path = Path()
    most: int = MOST_REQUESTS


def main() -> None:
    ap = argparse.ArgumentParser(
        description='Measure the trips by public transport from airports into festival cities.'
    )
    _ = ap.add_argument('source', type=Path, help="OurAirports' airports.csv (ourairports.com/data), downloaded")
    _ = ap.add_argument('--most', type=int, default=MOST_REQUESTS, help='requests to Transitous at most this run')
    args = ap.parse_args(namespace=Args())
    offered = airports.offers(args.source)
    asker, day = Asker(args.most), friday(today())
    festival = airports.festival_cities()
    done = 0
    try:
        for city in festival:
            reached = measure(city, near(city, offered), asker, day)
            have = airports.known()
            new = [a for a in reached if a.code not in {h.code for h in have}]
            if new:
                Airport.write([*have, *new])
                print(f'{city.key}: added {", ".join(a.code for a in new)} to {Airport.FILE}')
            done += 1
    except SpentError:
        print(f'{args.most} requests asked: {len(festival) - done} cities left for the next run')
        return
    print(f'every one of {len(festival)} festival cities measured; {args.most - asker.left} requests asked')


if __name__ == '__main__':
    main()
