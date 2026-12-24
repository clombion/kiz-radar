"""The festival trips, and what the fare history (pipeline/fare_store.py) says of each: the return from home to an
airport a festival can fly to, out and back on the days of the festival's stay (Trip, trips_of); each one's standing,
the one rule of what its searches from home say of its fare, which the searching (pipeline/fares.py) reads (standing);
and the fare it has, which the build publishes when the site may show flight prices (current; pipeline/site.toml). What
a search said is shown while it is fresh (FRESH_DAYS), and the trip is due to be searched again once it is not: one
number for both. Apart from the searching, whose dependency group a build has not.
"""

import datetime as dt
import functools
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from pipeline import airports, cities, claims, export
from pipeline.enums import FareMode, FareOutcome, FareStanding, FareTicket, FareVendor, Listing
from pipeline.records import Offer, Record, Search

# the site shows what a search found through this many days after it (build_site_db's fresh_checks), and its trip is due
# to be searched again from the day after (fresh)
FRESH_DAYS = 14
# airlines have their flights on sale this far ahead: a trip further on may lack a flight that will fly, so a search
# made further ahead that finds none teaches no flight of it (taught)
SCHEDULED_DAYS = 91
# the vendors whose searches are Google's: its outbound page as a plain request got it, kept from before, and its answer
# read in a browser (pipeline/google_search.py); every reader of Google's searches reads them through this
GOOGLE = frozenset({FareVendor.GOOGLE, FareVendor.GOOGLE_CHROME})


class Trip(NamedTuple):
    """A return from home to an airport, out and back on these days: what one search is of, however many festivals
    share it."""

    airport: str
    out: dt.date
    back: dt.date


# each festival trip, and whether its airport is the first of any festival with that stay, its nearest
type Trips = Mapping[Trip, bool]


class Listed(Record):
    """A festival of the export still listed and not cancelled: its city, and its start and end, as listed."""

    city: str | None
    country: str | None
    start_date: str
    end_date: str


# the festivals of an events table (the export's, or the one the build attaches as src) that trips_of reads
LISTED = (
    "select nullif(city, '') as city, nullif(country, '') as country, start_date, end_date"
    ' from {events}'
    ' where cancelled is not 1 and listing = ?'
)


@functools.cache
def trips(today: dt.date) -> Trips:
    """The festival trips of the export's festivals (trips_of)."""
    with export.opened('ro') as db:
        return trips_of(db.rows(Listed, LISTED.format(events='events'), (Listing.LISTED,)), today)


def trips_of(listed: Iterable[Listed], today: dt.date) -> Trips:
    """The trip to every festival still listed and not cancelled that leaves after today, on the days of its stay
    (airports.stay), to each of its airports other than home (airports.flown: its city's decided ones, else every one
    near enough), and whether it is the first of any festival with that stay, its nearest (an extra otherwise, searched
    after the nearest: pipeline/fares.py)."""
    index, to, home, decided = cities.index(), airports.known(), airports.home(), claims.gateways()
    out: dict[Trip, bool] = {}
    for e in listed:
        stay = airports.stay(e.start_date, e.end_date)
        city = index.of(e.city, e.country)
        p = airports.placed(city, to)
        if city is None or p is None or stay.out <= today or p.airport == home:
            continue  # a festival flown to from home needs no flight
        for i, c in enumerate(airports.flown(city, to, decided.get(city.key), p.candidates)):
            if c.airport != home:
                trip = Trip(c.airport, stay.out, stay.back)
                out[trip] = out.get(trip, False) or i == 0
    return out


def fresh(searched: dt.date, today: dt.date) -> bool:
    """Whether what a search of this day said is still shown today, as build_site_db's fresh_checks counts it."""
    return (today - searched).days <= FRESH_DAYS


def of(s: Search) -> Trip:
    """The trip a search is of, from wherever it leaves."""
    return Trip(s.airport, s.depart, s.back)


def paged(s: Search) -> bool:
    """Whether the vendor gave the search a page or an answer it could read: it did not fail. What a page says of its
    trip is its standing's to say (taught)."""
    return s.outcome != FareOutcome.FAILED


def from_home(history: Iterable[Search]) -> list[Search]:
    """Google's searches from home, in the order they were made."""
    home = airports.home()
    return [s for s in sorted(history, key=lambda s: s.at) if s.origin == home and s.vendor in GOOGLE]


def resellers(history: Iterable[Search]) -> dict[str, Search]:
    """The reseller's search each search of Google's was asked with, by that one's id: the reseller's search naming it
    (Search.asked_with). One kept before a reseller's search named it is paired by time, the one place it is: it was
    asked with the search of Google's made last before it from the same origin to the same airport, for the same
    days and flights (asked a few seconds after it, fares.KIWI_PAUSE; each of the history's is, within a minute)."""
    ordered = sorted(history, key=lambda s: s.at)
    out: dict[str, Search] = {}
    last: dict[tuple[str, Trip, FareMode], Search] = {}
    for s in ordered:
        if s.vendor in GOOGLE:
            last[(s.origin, of(s), s.mode)] = s
        elif s.asked_with is not None:
            out[s.asked_with] = s
        elif (g := last.get((s.origin, of(s), s.mode))) is not None:
            out[g.id] = s
    return out


@dataclass(frozen=True)
class Ask:
    """A search of Google from home, and the reseller's asked with it: none when it was not asked (Google gave no page,
    the search was kept before the fare history was, or the reseller's search was lost)."""

    google: Search
    resold: Search | None


def on_one_ticket(s: Search | None) -> bool:
    return s is not None and any(o.ticket == FareTicket.ONE_TICKET for o in s.offers)


def priced_by(ask: Ask) -> Search | None:
    """The search of the two whose cheapest offer on one ticket is the trip's fare: Google's when its page priced a
    way out, else the reseller's when it found a trip on one ticket; none when neither did."""
    if ask.google.outcome == FareOutcome.OFFERS:
        return ask.google
    return ask.resold if on_one_ticket(ask.resold) else None


def taught(ask: Ask) -> FareStanding | None:
    """What one search says of its trip's fare: priced (priced_by), listed or no flight, by those states' criteria
    (pipeline/states.py); None when it says none of them. Google's none alone, of either reader (GOOGLE), says
    nothing: the outbound page a plain request got, kept from before, listed none for most trips a browser found
    priced. With the reseller's none, it says no flight of a trip within SCHEDULED_DAYS of the search alone. A
    search for direct flights alone, which the history keeps from when an extra was searched so, says no flight of no
    trip: a flight with stops may fly it."""
    g, k = ask.google, ask.resold
    if g.outcome == FareOutcome.FAILED:
        return None
    if priced_by(ask) is not None:
        return FareStanding.PRICED
    if g.outcome == FareOutcome.LISTED or (k is not None and k.outcome == FareOutcome.OFFERS):
        return FareStanding.LISTED
    scheduled = (g.depart - g.at.date()).days <= SCHEDULED_DAYS
    none = k is not None and k.outcome == FareOutcome.NONE and g.mode != FareMode.DIRECT and scheduled
    return FareStanding.NO_FLIGHT if none else None


@dataclass(frozen=True)
class Standing:
    """A festival trip's fare as its searches from home say it (standing): its state; the search it is of, its
    latest that taught one (none when none did); and the searches of Google made since that taught nothing, in the
    order made (all of them when none taught one)."""

    state: FareStanding
    answer: Ask | None
    since: tuple[Search, ...]

    @property
    def searched(self) -> Search | None:
        """The search of Google's its state is of, by which the trip was checked; none when no search taught
        one."""
        return self.answer.google if self.answer is not None else None


NOT_ASKED = Standing(FareStanding.NOT_ASKED, None, ())


def standing(asks: Sequence[Ask]) -> Standing:
    """A trip's standing from its searches from home, in the order made: that of the latest that taught one
    (taught); unanswered when it was searched and none did; not asked when it never was."""
    for i in range(len(asks) - 1, -1, -1):
        if (state := taught(asks[i])) is not None:
            return Standing(state, asks[i], tuple(a.google for a in asks[i + 1 :]))
    return Standing(FareStanding.UNANSWERED, None, tuple(a.google for a in asks)) if asks else NOT_ASKED


def standings(history: Iterable[Search]) -> dict[Trip, Standing]:
    """The standing of every trip searched from home (standing), of its searches for any flight and for direct
    flights alone together (taught)."""
    history = list(history)
    resold = resellers(history)
    asks: dict[Trip, list[Ask]] = {}
    for g in from_home(history):
        asks.setdefault(of(g), []).append(Ask(g, resold.get(g.id)))
    return {trip: standing(a) for trip, a in asks.items()}


@dataclass(frozen=True)
class Priced:
    """An offer, and the search that saw it."""

    offer: Offer
    search: Search


@dataclass(frozen=True)
class Current:
    """A festival trip as its searches leave it: where and when, its standing; its fare, the cheapest offer on one
    ticket of the search its standing is of (priced_by); and the reseller's cheapest self-transfer asked with that
    search, when it is cheaper than that fare or there is none."""

    trip: Trip
    standing: Standing
    fare: Priced | None
    transfer: Priced | None


def cheapest(s: Search | None, ticket: FareTicket) -> Priced | None:
    offers = [o for o in s.offers if o.ticket == ticket] if s else []
    return Priced(min(offers, key=lambda o: o.price), s) if s and offers else None


def current(history: Sequence[Search], live: Iterable[Trip]) -> dict[Trip, Current]:
    """Each festival trip still to come, with its standing and its fare (Current)."""
    known = standings(history)
    out: dict[Trip, Current] = {}
    for trip in live:
        st = known.get(trip, NOT_ASKED)
        fare = cheapest(priced_by(st.answer), FareTicket.ONE_TICKET) if st.answer is not None else None
        transfer = cheapest(st.answer.resold, FareTicket.SELF_TRANSFER) if st.answer is not None else None
        cheaper = transfer is not None and (fare is None or transfer.offer.price < fare.offer.price)
        out[trip] = Current(trip, st, fare, transfer if cheaper else None)
    return out
