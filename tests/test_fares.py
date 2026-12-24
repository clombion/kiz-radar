"""When a festival trip's fare is searched again, what each search keeps, and the fares the site shows."""

import datetime as dt
import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

import pytest
from pydantic import BaseModel

from pipeline import ROOT, fare_accuracy, fare_store, fare_trips, fares, google_search, web
from pipeline.calls import Declined
from pipeline.enums import CallCause, FareMode, FareOutcome, FareStanding, FareTicket, FareVendor
from pipeline.fare_trips import Trip
from pipeline.records import Offer, Search, digest, now, today
from tests.fakes import no_wait

FRIDAY = dt.date(2026, 11, 6)  # a festival trip's
PAGES = Path(__file__).parent / 'pages'
HOME = 'BGO'  # the committed airports' home
BACKFILL = 'pipeline/fare_jobs.csv@abc123'  # a search kept before the fare history was, read back from


pytestmark = pytest.mark.usefixtures('home_airports')


def offer(price: float, ticket: FareTicket = FareTicket.ONE_TICKET, stops: int = 1) -> Offer:
    return Offer(price=price, ticket=ticket, stops_out=stops, stops_back=None, airlines=('KLM',))


def trip(airport: str, out: dt.date, nights: int = 3) -> Trip:
    return Trip(airport, out, out + dt.timedelta(days=nights))


def kept(
    airport: str,
    out: dt.date,
    at: dt.datetime,
    outcome: FareOutcome = FareOutcome.OFFERS,
    *,
    offers: tuple[Offer, ...] | None = None,
    mode: FareMode = FareMode.ANY,
    vendor: FareVendor = FareVendor.GOOGLE,
    origin: str = HOME,
    asked_with: str | None = None,
    nights: int = 3,
) -> Search:
    """A search of the history."""
    found = (offer(80),) if offers is None and outcome == FareOutcome.OFFERS else offers or ()
    return Search(
        id=digest(f'{origin} {airport} {out} {nights} {mode} {vendor} {at}'),
        at=at,
        origin=origin,
        airport=airport,
        depart=out,
        back=out + dt.timedelta(days=nights),
        mode=mode,
        vendor=vendor,
        outcome=outcome,
        note='refused' if outcome == FareOutcome.FAILED else None,
        offers=found,
        asked_with=asked_with,
    )


def copied(airport: str, out: dt.date, at: dt.datetime) -> Search:
    """A no price kept before the fare history was."""
    return kept(airport, out, at, FareOutcome.NONE).model_copy(update={'backfill': BACKFILL})


def resold(google: Search, outcome: FareOutcome = FareOutcome.NONE, *offers: Offer) -> Search:
    """The reseller's search asked with this search of Google's, a few seconds on: its offers, or none."""
    return kept(
        google.airport,
        google.depart,
        google.at + dt.timedelta(seconds=fares.KIWI_PAUSE),
        FareOutcome.OFFERS if offers else outcome,
        offers=offers,
        mode=google.mode,
        vendor=FareVendor.KIWI,
        origin=google.origin,
        asked_with=google.id,
        nights=(google.back - google.depart).days,
    )


# ----- when a trip is searched again
AT = dt.datetime(2026, 10, 27, 6, tzinfo=dt.UTC)  # when a fare was found
LYON = trip('LYS', FRIDAY)


def due(history: Sequence[Search], days: int, asked: Trip = LYON) -> bool:
    """Whether a trip is due this many days of the calendar after AT."""
    st = fare_trips.standings(history).get(asked, fare_trips.NOT_ASKED)
    return fares.due(asked, st, AT.date() + dt.timedelta(days=days))


def test_a_trip_is_due_once_what_is_known_of_it_is_no_longer_fresh() -> None:
    assert due([], 0)  # never searched
    for said in (FareOutcome.OFFERS, FareOutcome.LISTED):
        found = [kept('LYS', FRIDAY, AT, said)]
        assert [due(found, d) for d in (0, 1, 14, 15, 30)] == [False, False, False, True, True]
    none = kept('LYS', FRIDAY, AT, FareOutcome.NONE)
    assert [due([none, resold(none)], d) for d in (14, 15)] == [False, True]  # no flight is an answer too


def test_a_trip_is_of_its_days_so_another_stay_s_search_says_nothing_of_it() -> None:
    longer = trip('LYS', FRIDAY, nights=4)
    history = [kept('LYS', FRIDAY, AT, nights=4)]
    assert (due(history, 1, longer), due(history, 1)) == (False, True)
    found = fare_trips.current(history, [longer, LYON])
    assert [found[t].standing.state for t in (longer, LYON)] == [FareStanding.PRICED, FareStanding.NOT_ASKED]


def test_a_trip_google_does_not_sell_yet_is_not_due_whatever_its_searches() -> None:
    """Its flight back is what Google sells last."""
    out = AT.date() + dt.timedelta(days=fares.SELLS_DAYS - 3)
    failed = kept('GLA', out, AT - dt.timedelta(days=7), FareOutcome.FAILED)
    for history in ([], [failed]):
        assert [due(history, 0, trip('GLA', out, nights)) for nights in (3, 4)] == [True, False]


def test_a_trip_whose_latest_searches_taught_nothing_waits_a_doubling_wait_up_to_the_days_a_fare_is_fresh() -> None:
    def waits(n: int) -> int:
        """The days after the last of n searches with no answer, a day apart, that the trip is first due."""
        tried = [kept('LYS', FRIDAY, AT - dt.timedelta(days=i), FareOutcome.FAILED) for i in range(n)]
        return next(d for d in range(1, 30) if due(tried, d))

    assert [waits(n) for n in (1, 2, 3, 4, 5, 9)] == [1, 2, 4, 8, 14, 14]
    # what an earlier search said stands while it is fresh, and then the wait since the latest counts
    priced = kept('LYS', FRIDAY, AT)
    failed = kept('LYS', FRIDAY, AT + dt.timedelta(days=3), FareOutcome.FAILED)
    assert [due([priced, failed], d) for d in (4, 14, 15)] == [False, False, True]
    again = kept('LYS', FRIDAY, AT + dt.timedelta(days=15), FareOutcome.FAILED)
    assert [due([priced, failed, again], d) for d in (16, 17)] == [False, True]
    # the wait is in days of the calendar: a search that failed late in a day's run is due in the next day's, earlier
    late = kept('LYS', FRIDAY, AT.replace(hour=23), FareOutcome.FAILED)
    assert [due([late], d) for d in (0, 1)] == [False, True]


def test_the_nearest_festivals_go_first_each_one_s_first_airport_before_any_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ahead(days: int) -> dt.date:
        return AT.date() + dt.timedelta(days=days)

    monkeypatch.setattr(
        fare_trips,
        'trips',
        only(
            {
                trip('OPO', ahead(92)): True,
                trip('ABZ', ahead(10)): False,
                trip('LIS', ahead(91)): True,
                trip('GLA', ahead(10), nights=5): True,
                trip('BCN', ahead(5)): True,
                trip('PRG', ahead(40)): True,
                trip('FAO', ahead(92)): False,
            }
        ),
    )
    fresh = kept('BCN', ahead(5), AT - dt.timedelta(days=14))
    stale = kept('LIS', ahead(91), AT - dt.timedelta(days=15))
    failed = kept('PRG', ahead(40), AT - dt.timedelta(days=1), FareOutcome.FAILED)
    q = fares.queue(AT, [fresh, stale, failed])
    assert [(w.trip.airport, w.due, w.nearest, w.age, w.tries) for w in q] == [
        ('GLA', True, True, None, 0),
        ('PRG', True, True, None, 1),
        ('LIS', True, True, 15, 0),
        ('ABZ', True, False, None, 0),  # an extra, sooner than two of them
        ('OPO', True, True, None, 0),  # further on than airlines have on sale
        ('FAO', True, False, None, 0),
        ('BCN', False, True, 14, 0),
    ]


# ----- a trip's standing: what its searches from home say of its fare
ONE, SPLIT = offer(300), offer(250, FareTicket.SELF_TRANSFER)


@pytest.mark.parametrize(
    ('google', 'kiwi', 'expected'),
    [
        (FareOutcome.OFFERS, None, FareStanding.PRICED),
        (FareOutcome.OFFERS, FareOutcome.FAILED, FareStanding.PRICED),
        (FareOutcome.LISTED, (ONE,), FareStanding.PRICED),
        (FareOutcome.LISTED, FareOutcome.NONE, FareStanding.LISTED),
        (FareOutcome.LISTED, FareOutcome.FAILED, FareStanding.LISTED),
        (FareOutcome.LISTED, None, FareStanding.LISTED),
        (FareOutcome.NONE, (ONE, SPLIT), FareStanding.PRICED),
        (FareOutcome.NONE, (SPLIT,), FareStanding.LISTED),
        (FareOutcome.NONE, FareOutcome.NONE, FareStanding.NO_FLIGHT),
        (FareOutcome.NONE, FareOutcome.FAILED, FareStanding.UNANSWERED),
        (FareOutcome.NONE, None, FareStanding.UNANSWERED),
        (FareOutcome.FAILED, None, FareStanding.UNANSWERED),
    ],
    ids=[
        'priced by Google',
        'priced by Google, the reseller failing',
        "listed, priced by the reseller's one ticket",
        'listed, the reseller with none',
        'listed, the reseller failing',
        'listed, the reseller not asked',
        "empty, priced by the reseller's one ticket",
        "empty, the reseller's self-transfers alone",
        'empty, and the reseller with none: no flight',
        'empty, the reseller failing',
        'empty, the reseller not asked (a no price kept before the history)',
        'failed',
    ],
)
@pytest.mark.parametrize('vendor', sorted(fare_trips.GOOGLE))
def test_a_search_and_the_reseller_s_asked_with_it_give_their_trip_s_standing(
    google: FareOutcome, kiwi: FareOutcome | tuple[Offer, ...] | None, expected: FareStanding, vendor: FareVendor
) -> None:
    """Alike for each reader of Google's: the outbound page kept from before, and the browser's answer."""
    g = kept('LYS', FRIDAY, AT, google, vendor=vendor)
    history = (
        [g]
        if kiwi is None
        else [g, resold(g, FareOutcome.OFFERS, *kiwi) if isinstance(kiwi, tuple) else resold(g, kiwi)]
    )
    st = fare_trips.standings(history)[trip('LYS', FRIDAY)]
    assert st.state == expected
    assert st.searched == (None if expected == FareStanding.UNANSWERED else g)  # checked by the search that taught
    fare = fare_trips.current(history, {trip('LYS', FRIDAY): True})[trip('LYS', FRIDAY)].fare
    assert (fare is not None) == (expected == FareStanding.PRICED)  # a fare exactly when priced


def test_google_s_searches_are_its_two_readers_and_no_other_vendor_s() -> None:
    assert set(FareVendor) - {FareVendor.KIWI} == fare_trips.GOOGLE


@pytest.mark.parametrize('vendor', sorted(fare_trips.GOOGLE))
def test_either_reader_s_search_is_google_s_wherever_google_s_searches_are_read(vendor: FareVendor) -> None:
    """From home, the reseller's search asked with it (named, or paired by time when kept before it was named), a
    pair's search, and whether a run got an answer: each reads both readers' searches as Google's."""
    g = kept('GLA', FRIDAY, AT, FareOutcome.NONE, vendor=vendor)
    named, timed = resold(g), resold(g).model_copy(update={'asked_with': None})
    assert fare_trips.from_home([named, g]) == [g]
    assert fare_trips.resellers([g, named]) == {g.id: named}
    assert fare_trips.resellers([g, timed]) == {g.id: timed}
    assert fare_accuracy.pairable(kept('GLA', FRIDAY, AT, vendor=vendor))
    assert not fare_accuracy.pairable(kept('GLA', FRIDAY, AT, vendor=FareVendor.KIWI))

    def failed(*searches: Search) -> bool:
        return fares.Run(google_search.Reader(), Path('unused.parquet'), 0, list(searches)).failed

    assert not failed(g, named)  # an answer listing no flight is an answer
    assert failed(kept('GLA', FRIDAY, AT, FareOutcome.FAILED, vendor=vendor), named)


def test_an_empty_page_and_the_reseller_s_none_say_no_flight_only_of_a_trip_airlines_have_on_sale() -> None:
    """Airlines have their flights on sale SCHEDULED_DAYS ahead: a trip further on may lack one that will fly."""

    def taught(days: int) -> FareStanding | None:
        g = kept('NBJ', AT.date() + dt.timedelta(days=days), AT, FareOutcome.NONE)
        return fare_trips.taught(fare_trips.Ask(g, resold(g)))

    on_sale = fare_trips.SCHEDULED_DAYS
    assert [taught(on_sale), taught(on_sale + 1)] == [FareStanding.NO_FLIGHT, None]
    # further on, it teaches nothing: an earlier fare stays the trip's, and a trip with none is unanswered
    far = AT.date() + dt.timedelta(days=178)
    first, none = kept('NBJ', far, AT - dt.timedelta(days=7)), kept('NBJ', far, AT, FareOutcome.NONE)
    st = fare_trips.standings([first, none, resold(none)])[trip('NBJ', far)]
    assert (st.state, st.searched, st.since) == (FareStanding.PRICED, first, (none,))
    alone = fare_trips.standings([none, resold(none)])[trip('NBJ', far)]
    assert (alone.state, alone.since) == (FareStanding.UNANSWERED, (none,))


@pytest.mark.parametrize(
    ('google', 'kiwi', 'expected'),
    [
        (FareOutcome.OFFERS, None, FareStanding.PRICED),
        (FareOutcome.LISTED, FareOutcome.NONE, FareStanding.LISTED),
        (FareOutcome.NONE, (SPLIT,), FareStanding.LISTED),
        (FareOutcome.NONE, FareOutcome.NONE, None),
    ],
    ids=['priced', 'listed', "the reseller's self-transfers alone", 'empty, and the reseller with none: nothing'],
)
def test_a_search_for_direct_flights_alone_teaches_priced_or_listed_and_never_no_flight(
    google: FareOutcome, kiwi: FareOutcome | tuple[Offer, ...] | None, expected: FareStanding | None
) -> None:
    """The history's searches of an extra for direct flights alone: a flight with stops may fly a trip that has no
    direct one."""
    g = kept('ABZ', FRIDAY, AT, google, mode=FareMode.DIRECT)
    k = None if kiwi is None else resold(g, FareOutcome.OFFERS, *kiwi) if isinstance(kiwi, tuple) else resold(g, kiwi)
    assert fare_trips.taught(fare_trips.Ask(g, k)) == expected


def test_a_trip_never_searched_is_not_asked() -> None:
    st = fare_trips.current([], {trip('LYS', FRIDAY): True})[trip('LYS', FRIDAY)].standing
    assert (st.state, st.answer, st.since, st.searched) == (FareStanding.NOT_ASKED, None, (), None)
    assert fare_trips.standing([]) == fare_trips.NOT_ASKED


def test_a_trip_stands_at_its_latest_search_that_taught_one_with_those_since_that_taught_nothing() -> None:
    first = kept('LYS', FRIDAY, AT)
    empty = kept('LYS', FRIDAY, AT + dt.timedelta(days=1), FareOutcome.NONE)
    failed = kept('LYS', FRIDAY, AT + dt.timedelta(days=2), FareOutcome.FAILED)
    history = [first, empty, resold(empty, FareOutcome.FAILED), failed]
    st = fare_trips.standings(history)[trip('LYS', FRIDAY)]
    assert (st.state, st.since, st.searched) == (FareStanding.PRICED, (empty, failed), first)
    # an empty page with the reseller's none says no flight, and so it stands
    none = kept('LYS', FRIDAY, AT + dt.timedelta(days=3), FareOutcome.NONE)
    later = fare_trips.standings([*history, none, resold(none)])[trip('LYS', FRIDAY)]
    assert (later.state, later.since) == (FareStanding.NO_FLIGHT, ())
    fare = fare_trips.current([*history, none, resold(none)], {trip('LYS', FRIDAY): True})[trip('LYS', FRIDAY)].fare
    assert fare is None  # its fare is that of the search it stands at
    # searched from another city, it is no search of this trip; for direct flights alone, one with none teaches
    # nothing, and one with a fare prices it
    oslo = kept('LYS', FRIDAY, AT + dt.timedelta(days=4), origin='OSL')
    assert fare_trips.standings([*history, oslo])[trip('LYS', FRIDAY)] == st
    direct = kept('LYS', FRIDAY, AT + dt.timedelta(days=4), FareOutcome.NONE, mode=FareMode.DIRECT)
    known = fare_trips.standings([*history, direct, resold(direct)])[trip('LYS', FRIDAY)]
    assert (known.state, known.since, known.searched) == (FareStanding.PRICED, (empty, failed, direct), first)
    alone = fare_trips.standings([direct, resold(direct)])[trip('LYS', FRIDAY)]
    assert (alone.state, alone.since, alone.searched) == (FareStanding.UNANSWERED, (direct,), None)
    flown = kept('LYS', FRIDAY, AT + dt.timedelta(days=5), offers=(offer(120, stops=0),), mode=FareMode.DIRECT)
    lyon = fare_trips.current([direct, resold(direct), flown], {trip('LYS', FRIDAY): False})[trip('LYS', FRIDAY)]
    assert (lyon.standing.state, lyon.fare and lyon.fare.offer.price) == (FareStanding.PRICED, 120)


def test_an_empty_page_takes_the_reseller_s_fare_on_one_ticket_asked_with_it() -> None:
    """Bergen to Lyon, 18 to 21 December: Google's page, as read, listed no flight; a browser was shown flights."""
    empty = kept('LYS', FRIDAY, AT, FareOutcome.NONE).model_copy(update={'nearby': 8})
    history = [empty, resold(empty, FareOutcome.OFFERS, offer(333), offer(290, FareTicket.SELF_TRANSFER))]
    lyon = fare_trips.current(history, {trip('LYS', FRIDAY): True})[trip('LYS', FRIDAY)]
    assert lyon.fare is not None
    assert lyon.transfer is not None
    assert (lyon.standing.state, lyon.fare.offer.price, lyon.fare.search.vendor) == (
        FareStanding.PRICED,
        333,
        FareVendor.KIWI,
    )
    assert lyon.transfer.offer.price == 290


SOON = today() + dt.timedelta(days=10)  # due, weekly, never searched
SOON_DAYS = f'{SOON} to {SOON + dt.timedelta(days=3)}'  # as the plan says them
# a search Google gave no answer to, as the run's browser says it (pipeline/google_search.py answered)
NO_ANSWER = Declined(
    CallCause.TRANSIENT, 'no GetShoppingResults answer within 45 s (HTTP 200): https://www.google.com/travel/flights'
)


@pytest.fixture
def trips(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Two festival trips due, no wait between searches, no pairs (test_pairs sets them), and a reseller with no
    trip, which keeps the airports it was asked for."""
    monkeypatch.setattr(fare_trips, 'trips', two_trips)
    monkeypatch.setattr('time.sleep', no_wait)
    monkeypatch.setattr(fares, 'PAIR_SHARE', 0)
    resold: list[str] = []

    def post(address: web.Https, body: bytes, headers: Mapping[str, str]) -> bytes:
        resold.append(str(Sent.model_validate_json(body).params.arguments['flyTo']))
        return resold_answer().encode()

    monkeypatch.setattr(web, 'post', post)
    return resold


def two_trips(_: dt.date) -> dict[Trip, bool]:
    return {trip('GLA', SOON): True, trip('LIS', SOON): True}


type Google = Callable[[google_search.Reader, fares.Asked], Search | Declined]


def answering(found: Mapping[str, tuple[Offer, ...] | Declined | str]) -> Google:
    """fares.google, as it answers for each airport, from wherever: its offers (none: no price; 'listed': flights
    with none), or why there is no page."""

    def google(reader: google_search.Reader, asked: fares.Asked) -> Search | Declined:
        f = found[asked.airport]
        if isinstance(f, Declined):
            return f
        listed = f == 'listed'
        return fares.search(asked, FareVendor.GOOGLE_CHROME, () if isinstance(f, str) else f, listed=listed)

    return google


def kept_now() -> list[Search]:
    return fare_store.read()


def test_a_refresh_keeps_every_search_with_its_offers_in_the_run_s_file(
    trips: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fares, 'google', answering({'GLA': (offer(80), offer(95, stops=0)), 'LIS': ()}))
    monkeypatch.setattr('sys.argv', ['fares', 'refresh'])
    fares.main()
    assert trips == ['GLA', 'LIS']  # the reseller asked of each trip Google answered
    found = {s.airport: s for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME}
    assert len(fare_store.kept()) == 1  # the run's file
    assert [o.price for o in found['GLA'].offers] == [80, 95]
    assert found['LIS'].outcome == FareOutcome.NONE
    live = fare_trips.current(kept_now(), two_trips(today()))
    assert {k: c.fare and c.fare.offer.price for k, c in live.items()} == {
        trip('GLA', SOON): 80,
        trip('LIS', SOON): None,
    }


def test_a_search_with_no_answer_is_kept_as_failed_and_named_and_fails_no_run(
    trips: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broke = NO_ANSWER
    monkeypatch.setattr(fares, 'google', answering({'GLA': (offer(80),), 'LIS': broke}))
    fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert capsys.readouterr().out.splitlines()[-1].startswith('1 searches gave no answer (transient 1): BGO→LIS')
    found = {s.airport: s for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME}
    assert (found['LIS'].outcome, found['LIS'].note) == (FareOutcome.FAILED, broke.why)
    assert trips == ['GLA']  # the reseller is not asked of a search Google gave no answer to
    assert [w.trip.airport for w in fares.queue(now() + dt.timedelta(days=1)) if w.due] == ['LIS']  # tried the next run


@pytest.mark.usefixtures('trips')
def test_a_search_google_gave_no_page_counts_in_no_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    broke = NO_ANSWER
    monkeypatch.setattr(fare_trips, 'trips', five_trips)
    found = {'AMS': broke, 'BCN': (offer(80),), 'GLA': broke, 'LIS': (offer(90),), 'PRG': (offer(95),)}
    monkeypatch.setattr(fares, 'google', answering(found))
    fares.refresh(budget=3, max_seconds=fares.MAX_SECONDS)
    assert [(s.airport, s.outcome) for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME] == [
        ('AMS', FareOutcome.FAILED),
        ('BCN', FareOutcome.OFFERS),
        ('GLA', FareOutcome.FAILED),
        ('LIS', FareOutcome.OFFERS),
        ('PRG', FareOutcome.OFFERS),  # the third page, which ends the budget
    ]


@pytest.mark.usefixtures('trips')
def test_a_run_fails_when_google_gives_no_page_to_any_of_its_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    broke = NO_ANSWER
    monkeypatch.setattr(fares, 'google', answering({'GLA': broke, 'LIS': broke}))
    with pytest.raises(SystemExit, match=r'2 searches gave no answer \(transient 2\)'):
        fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)  # two in a row, fewer than stop a run
    # a run whose every page is empty fails nothing: each is an answer of Google's server
    monkeypatch.setattr(fare_trips, 'trips', only({trip('AMS', SOON): True, trip('BCN', SOON): True}))
    monkeypatch.setattr(fares, 'google', answering({'AMS': (), 'BCN': ()}))
    fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert {(s.vendor, s.outcome) for s in kept_now() if s.airport in {'AMS', 'BCN'}} == {
        (FareVendor.GOOGLE_CHROME, FareOutcome.NONE),
        (FareVendor.KIWI, FareOutcome.NONE),
    }
    monkeypatch.setattr(fare_trips, 'trips', only({}))
    fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)  # nor does a run with nothing due


@pytest.mark.usefixtures('trips')
@pytest.mark.parametrize(
    ('declined', 'tries'),
    [
        (Declined(CallCause.TRANSIENT, google_search.REFUSED), 2),
        (NO_ANSWER, fares.MOST_DECLINED),
        (Declined(CallCause.TRANSIENT, google_search.UNKNOWN), fares.MOST_DECLINED),
        (Declined(CallCause.STRUCTURAL, 'Google gave a price in SEK, not the EUR it was asked'), 1),
        (Declined(CallCause.STRUCTURAL, "no browser would start: Executable doesn't exist"), 1),
    ],
    ids=[
        'refused twice',
        'no answer in a row',
        'answers of a shape not known in a row',
        'never in EUR',
        'no browser',
    ],
)
def test_a_run_google_stopped_fails_though_a_search_answered(
    declined: Declined, tries: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    due = ['AMS', 'GLA', 'LIS', 'OSL', 'PRG', 'ROM']  # searched in this order, all never searched
    monkeypatch.setattr(fare_trips, 'trips', only({trip(a, SOON): True for a in due}))
    asked: list[str] = []

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        asked.append(a.airport)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),)) if a.airport == 'AMS' else declined

    monkeypatch.setattr(fares, 'google', google)
    with pytest.raises(SystemExit, match=re.escape(declined.why)):
        fares.refresh(budget=10, max_seconds=fares.MAX_SECONDS)
    assert len(asked) == 1 + tries
    assert len(set(asked)) < len(due)  # the rest waits


@pytest.mark.usefixtures('trips')
def test_the_reseller_is_asked_a_few_seconds_after_google_and_the_next_search_waits_longer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr('time.sleep', waits.append)
    monkeypatch.setattr(fares, 'google', answering({'GLA': (offer(80),), 'LIS': (offer(90),)}))
    fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert waits == [fares.KIWI_PAUSE, fares.PAUSE] * 2


@pytest.mark.usefixtures('trips')
def test_a_refused_search_is_tried_once_more_then_the_rest_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    tries: list[str] = []

    def refused(reader: google_search.Reader, asked: fares.Asked) -> Declined:
        tries.append(asked.airport)
        return Declined(CallCause.TRANSIENT, google_search.REFUSED)

    monkeypatch.setattr(fares, 'google', refused)
    with pytest.raises(SystemExit, match='Google refused the search'):
        fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert len(tries) == 2  # the first trip, twice; the second waits
    assert [s.outcome for s in kept_now()] == [FareOutcome.FAILED]


@pytest.mark.usefixtures('trips')
def test_a_run_stops_after_google_gives_no_answer_to_a_few_searches_in_a_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """A search Google gives no answer to counts in no budget: the run stops after MOST_DECLINED in a row rather than
    asking for its whole queue."""
    due = ['GLA', 'LIS', 'OSL', 'CDG', 'MAD', 'ROM']

    def trips(_: dt.date) -> fare_trips.Trips:
        return {trip(a, SOON): True for a in due}

    monkeypatch.setattr(fare_trips, 'trips', trips)
    tries: list[str] = []

    def blank(reader: google_search.Reader, asked: fares.Asked) -> Declined:
        tries.append(asked.airport)
        return NO_ANSWER

    monkeypatch.setattr(fares, 'google', blank)
    with pytest.raises(SystemExit, match=re.escape(NO_ANSWER.why)):
        fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert len(tries) == fares.MOST_DECLINED < len(due)


@pytest.mark.usefixtures('trips')
def test_error_13_stops_no_run_and_ends_no_streak_of_searches_with_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Error 13 says Google's server answered: a run whose searches it ends after an answer goes on through its queue,
    and fails nothing."""
    due = ['AMS', 'GLA', 'LIS', 'OSL', 'PRG', 'ROM']
    monkeypatch.setattr(fare_trips, 'trips', only({trip(a, SOON): True for a in due}))
    error_13 = Declined(CallCause.TRANSIENT, google_search.INTERNAL)
    asked: list[str] = []

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        asked.append(a.airport)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),)) if a.airport == 'AMS' else error_13

    monkeypatch.setattr(fares, 'google', google)
    fares.refresh(budget=10, max_seconds=fares.MAX_SECONDS)  # AMS answered: the run fails nothing
    assert asked == ['AMS', *[a for a in due[1:] for _ in range(2)]]  # each of the rest tried twice, none left


@pytest.mark.usefixtures('trips')
def test_searches_with_no_answer_between_error_13_make_a_streak(monkeypatch: pytest.MonkeyPatch) -> None:
    """No answer, error 13, no answer, error 13, no answer: three in a row, and the run stops before ROM."""
    due = ['AMS', 'GLA', 'LIS', 'OSL', 'PRG', 'ROM']
    monkeypatch.setattr(fare_trips, 'trips', only({trip(a, SOON): True for a in due}))
    error_13 = Declined(CallCause.TRANSIENT, google_search.INTERNAL)
    asked: list[str] = []
    answers = answering(
        {
            'AMS': NO_ANSWER,
            'GLA': error_13,
            'LIS': NO_ANSWER,
            'OSL': error_13,
            'PRG': NO_ANSWER,
            'ROM': (offer(80),),
        }
    )

    def tracked(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        asked.append(a.airport)
        return answers(reader, a)

    monkeypatch.setattr(fares, 'google', tracked)
    with pytest.raises(SystemExit, match=re.escape(NO_ANSWER.why)):
        fares.refresh(budget=10, max_seconds=fares.MAX_SECONDS)
    assert asked == ['AMS', 'GLA', 'GLA', 'LIS', 'OSL', 'OSL', 'PRG']


@pytest.mark.parametrize(
    ('in_a_row', 'declined', 'after'),
    [
        (2, None, 0),
        (2, Declined(CallCause.TRANSIENT, google_search.INTERNAL), 2),
        (2, Declined(CallCause.TRANSIENT, google_search.UNKNOWN), 3),
        (0, Declined(CallCause.TRANSIENT, google_search.REFUSED), 1),
    ],
    ids=['an answer ends it', 'error 13 leaves it', 'a shape not known adds one', 'a refusal adds one'],
)
def test_a_streak_of_searches_with_no_answer(in_a_row: int, declined: Declined | None, after: int) -> None:
    assert fares.streaked(in_a_row, declined) == after


@pytest.mark.usefixtures('trips')
def test_google_s_error_13_is_tried_once_more_after_the_pause_and_then_kept_as_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Error 13 comes and goes whatever the search: the second try of GLA is answered; LIS's is not, and is kept as
    failed, once."""
    waits: list[float] = []
    monkeypatch.setattr('time.sleep', waits.append)
    tries: list[str] = []
    error_13 = Declined(CallCause.TRANSIENT, google_search.INTERNAL)

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        tries.append(a.airport)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),)) if tries == ['GLA', 'GLA'] else error_13

    monkeypatch.setattr(fares, 'google', google)
    fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert tries == ['GLA', 'GLA', 'LIS', 'LIS']
    assert waits == [fares.PAUSE, fares.KIWI_PAUSE, fares.PAUSE, fares.PAUSE, fares.PAUSE]
    google_s = [(s.airport, s.outcome, s.note) for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME]
    assert google_s == [('GLA', FareOutcome.OFFERS, None), ('LIS', FareOutcome.FAILED, google_search.INTERNAL)]


@pytest.mark.usefixtures('trips')
@pytest.mark.parametrize(
    ('third', 'stopped'),
    [(Declined(CallCause.TRANSIENT, google_search.REFUSED), True), (None, False)],
    ids=['refused again, which stops the run', 'answered'],
)
def test_a_refusal_after_error_13_has_its_minute_and_its_second_try(
    third: Declined | None, *, stopped: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GLA's first try is error 13, its second refused: it is tried a third time, a minute later, and the run stops only
    when that one is refused too."""
    waits: list[float] = []
    monkeypatch.setattr('time.sleep', waits.append)
    tries: list[str] = []
    answers = [
        Declined(CallCause.TRANSIENT, google_search.INTERNAL),
        Declined(CallCause.TRANSIENT, google_search.REFUSED),
    ]

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        tries.append(a.airport)
        got = answers[len(tries) - 1] if len(tries) <= len(answers) else third
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),)) if got is None else got

    monkeypatch.setattr(fares, 'google', google)
    if stopped:
        with pytest.raises(SystemExit, match='Google refused the search'):
            fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
        assert (tries, waits) == (['GLA'] * 3, [fares.PAUSE, fares.RETRY_AFTER, fares.PAUSE])
    else:
        fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
        assert tries[:4] == ['GLA', 'GLA', 'GLA', 'LIS']
        assert waits[:3] == [fares.PAUSE, fares.RETRY_AFTER, fares.KIWI_PAUSE]


@pytest.mark.parametrize(
    ('declined', 'wait'),
    [
        (Declined(CallCause.TRANSIENT, google_search.REFUSED), fares.RETRY_AFTER),
        (Declined(CallCause.TRANSIENT, google_search.INTERNAL), fares.PAUSE),
        (Declined(CallCause.TRANSIENT, google_search.rejected(3)), None),
        (NO_ANSWER, None),
        (Declined(CallCause.TRANSIENT, google_search.UNKNOWN), None),
        (Declined(CallCause.STRUCTURAL, "no browser would start: Executable doesn't exist"), None),
    ],
    ids=['refused', 'error 13', 'another error', 'no answer', 'a shape not known', 'no browser'],
)
def test_only_a_refusal_and_error_13_are_tried_again(declined: Declined, wait: int | None) -> None:
    assert fares.retry_after(declined) == wait


def test_a_run_s_budget_fits_in_the_time_it_may_take() -> None:
    """The schedule's budget fits in its cap; a budget raised without the cap does not, and the run says so before it
    searches anything."""
    assert fares.budget_fits(fares.BUDGET, fares.MAX_SECONDS)
    assert fares.BUDGET * fares.SEARCH_SECONDS <= fares.MAX_SECONDS
    assert not fares.budget_fits(30, fares.MAX_SECONDS)
    assert fares.budget_fits(30, 30 * fares.SEARCH_SECONDS)
    assert not fares.budget_fits(30, 30 * fares.SEARCH_SECONDS - 1)
    # searches are at least as far apart as those Google refused none of: 20 s, where it refused a plain request after
    # 22 made 10 s apart
    assert fares.PAUSE >= 20
    # a search answered at its first try: its pause, Google's answer (within 20 s on every search measured on the
    # runner) and the browser's context, and the reseller's search
    assert fares.SEARCH_SECONDS >= fares.PAUSE + 20 + 1 + fares.KIWI_PAUSE


def test_the_workflow_s_schedule_runs_the_budget_and_cap_that_fit() -> None:
    workflow = (ROOT / '.github' / 'workflows' / 'fares.yml').read_text()
    cap = re.search(r'refresh --budget "\$BUDGET" --max-seconds (\d+)', workflow)
    budget = re.search(r"BUDGET: \$\{\{ inputs\.budget \|\| vars\.FARE_BUDGET \|\| '(\d+)' \}\}", workflow)
    assert cap is not None
    assert budget is not None
    assert (int(budget.group(1)), int(cap.group(1))) == (fares.BUDGET, fares.MAX_SECONDS)


def test_the_last_search_a_run_starts_ends_within_the_job_s_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A search's longest: Google's error 13, then its refusal, then its answer, each try taking all of its wait and its
    context's second, and the reseller's call all of its timeout; with the pause after it, within WORST_SECONDS. The run
    starts no search after MAX_SECONDS, so with the job's other steps, which took 40 s on the runner (its checkout and
    setup, the browser's install, the report and the push), it ends within the job's timeout."""
    took: list[float] = []
    monkeypatch.setattr('time.sleep', took.append)
    tries = [
        Declined(CallCause.TRANSIENT, google_search.INTERNAL),
        Declined(CallCause.TRANSIENT, google_search.REFUSED),
    ]

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        took.append(google_search.WAIT_SECONDS + 1)
        return tries.pop(0) if tries else fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),))

    def post(*_: object) -> Declined:
        took.append(web.TIMEOUT)
        return Declined(CallCause.TRANSIENT, 'timed out')

    monkeypatch.setattr(fares, 'google', google)
    monkeypatch.setattr(web, 'post', post)
    found = fares.searched(cast('google_search.Reader', None), fares.Asked(HOME, *trip('GLA', SOON)), resold=True)
    assert [s.outcome for s in found.searches] == [FareOutcome.OFFERS, FareOutcome.FAILED]
    assert sum(took) + fares.PAUSE <= fares.WORST_SECONDS
    workflow = (ROOT / '.github' / 'workflows' / 'fares.yml').read_text()
    timeout = re.search(r'refresh:\n    runs-on: [\w-]+\n    timeout-minutes: (\d+)', workflow)
    assert timeout is not None
    other_steps = 180
    assert fares.MAX_SECONDS + fares.WORST_SECONDS + other_steps <= int(timeout.group(1)) * 60


def test_a_budget_that_does_not_fit_searches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[fares.Asked] = []

    def google(reader: google_search.Reader, a: fares.Asked) -> Search:
        asked.append(a)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),))

    monkeypatch.setattr(fares, 'google', google)
    with pytest.raises(SystemExit, match=r'30 searches take about 1500 s, more than the 1200 s the run may take'):
        fares.refresh(budget=30, max_seconds=fares.MAX_SECONDS)
    assert asked == []


class KilledError(Exception):
    """A run stopped where it stood (the runner's timeout, a crash)."""


@pytest.mark.usefixtures('trips')
def test_a_run_stopped_half_way_keeps_the_searches_it_made(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def google(reader: google_search.Reader, a: fares.Asked) -> Search:
        if asked:
            raise KilledError
        asked.append(a.airport)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(80),))

    monkeypatch.setattr(fares, 'google', google)
    with pytest.raises(KilledError):
        fares.refresh(budget=5, max_seconds=fares.MAX_SECONDS)
    assert [(s.airport, s.vendor, s.offers[0].price if s.offers else None) for s in kept_now()] == [
        (asked[0], FareVendor.GOOGLE_CHROME, 80),
        (asked[0], FareVendor.KIWI, None),
    ]


@pytest.mark.usefixtures('trips')
def test_the_plan_lists_the_trips_due(capsys: pytest.CaptureFixture[str]) -> None:
    fares.plan()
    out = capsys.readouterr().out
    assert out.startswith('2 of 2 festival trips due today\n')
    assert f'GLA {SOON_DAYS}: 10 days away, never searched' in out


def test_the_plan_names_an_extra_after_the_nearest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fare_trips, 'trips', only({trip('ABZ', SOON): False, trip('GLA', SOON): True}))
    fares.plan()
    assert capsys.readouterr().out.splitlines()[1:] == [
        f'GLA {SOON_DAYS}: 10 days away, never searched',
        f'ABZ {SOON_DAYS}: 10 days away, an extra, never searched',
    ]


@pytest.mark.usefixtures('trips')
def test_the_plan_says_how_many_of_a_trip_s_latest_searches_taught_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    answered = now() - dt.timedelta(days=20)
    fare_store.write(
        fare_store.run_file(answered),
        [
            kept('LIS', SOON, answered),
            copied('LIS', SOON, answered + dt.timedelta(days=17)),
            kept('LIS', SOON, answered + dt.timedelta(days=18), FareOutcome.FAILED),
            copied('GLA', SOON, answered + dt.timedelta(days=1)),
        ],
    )
    fares.plan()
    out = capsys.readouterr().out.splitlines()
    assert out[1:] == [
        f'GLA {SOON_DAYS}: 10 days away, 1 search that taught nothing, none that taught one',
        f'LIS {SOON_DAYS}: 10 days away, taught 20 days ago, 2 searches that taught nothing since',
    ]


def test_show_lists_the_searches_kept_the_latest_first(capsys: pytest.CaptureFixture[str]) -> None:
    later = AT + dt.timedelta(days=1)
    fare_store.write(fare_store.run_file(AT), [kept('LIS', FRIDAY, AT, offers=(offer(221), offer(300)))])
    fare_store.write(fare_store.run_file(later), [kept('GLA', FRIDAY, later, FareOutcome.NONE)])
    monkeypatch_argv = ['fares', 'show', '--limit', '1']
    with pytest.MonkeyPatch.context() as m:
        m.setattr('sys.argv', monkeypatch_argv)
        fares.main()
    assert capsys.readouterr().out.splitlines() == [
        '2 searches kept, the latest 1',
        f'2026-10-28 06:00 google BGO→GLA {FRIDAY} to {FRIDAY + dt.timedelta(days=3)} any: none',
    ]
    fares.show('LIS', HOME, 5)
    assert capsys.readouterr().out.splitlines()[1:] == [
        f'2026-10-27 06:00 google BGO→LIS {FRIDAY} to {FRIDAY + dt.timedelta(days=3)} any: offers',
        '    221 EUR, one_ticket, stops 1 out: KLM',
        '    300 EUR, one_ticket, stops 1 out: KLM',
    ]


# ----- what a search of Google keeps
type Answer = tuple[google_search.Row, ...] | Declined


def answer(monkeypatch: pytest.MonkeyPatch, rows: Answer) -> google_search.Reader:
    """The run's browser, answering the search for GLA on FRIDAY, back three days later, with these ways out; asked
    anything else, the test fails."""

    def search(_reader: google_search.Reader, origin: str, airport: str, out: dt.date, back: dt.date) -> Answer:
        assert (origin, airport, out, back) == (HOME, *trip('GLA', FRIDAY))
        return rows

    monkeypatch.setattr(google_search.Reader, 'search', search)
    return google_search.Reader()


@pytest.mark.parametrize(
    ('rows', 'expected'),
    [
        (
            (google_search.Row(221.0, 1, ('KLM', 'KLM')), google_search.Row(None, 0, ('Widerøe',))),
            (FareOutcome.OFFERS, [(221.0, 1, None)]),
        ),
        ((google_search.Row(None, 0, ('Widerøe',)),), (FareOutcome.LISTED, list[tuple[float, int, None]]())),
        ((), (FareOutcome.NONE, list[tuple[float, int, None]]())),
    ],
    ids=['priced, the unpriced left out', 'listed with no price', 'no flight'],
)
def test_a_search_keeps_each_way_out_priced_as_an_offer_on_one_ticket(
    rows: tuple[google_search.Row, ...],
    expected: tuple[FareOutcome, list[tuple[float, int, None]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = fares.google(answer(monkeypatch, rows), fares.Asked(HOME, *trip('GLA', FRIDAY)))
    assert isinstance(found, Search)
    assert (found.outcome, [(o.price, o.stops_out, o.stops_back) for o in found.offers]) == expected
    assert {o.ticket for o in found.offers} <= {FareTicket.ONE_TICKET}
    assert (found.vendor, found.nearby, found.note) == (FareVendor.GOOGLE_CHROME, None, None)


def test_a_search_google_gave_no_answer_to_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = Declined(CallCause.TRANSIENT, google_search.REFUSED)
    assert fares.google(answer(monkeypatch, refused), fares.Asked(HOME, *trip('GLA', FRIDAY))) == refused


@pytest.mark.parametrize(
    ('google', 'expected'),
    [
        (kept('GLA', FRIDAY, AT, offers=(offer(95), offer(80))), '80 EUR, 2 offers'),
        (kept('GLA', FRIDAY, AT, FareOutcome.LISTED), 'flights with no price'),
        (kept('GLA', FRIDAY, AT, FareOutcome.NONE, vendor=FareVendor.GOOGLE_CHROME), 'no flight listed'),
        (kept('GLA', FRIDAY, AT, FareOutcome.NONE).model_copy(update={'nearby': 8}), 'no flight listed'),
        (kept('GLA', FRIDAY, AT, FareOutcome.FAILED), 'no answer: refused'),
    ],
    ids=['priced', 'listed', 'none', 'an outbound page with nearby dates', 'failed'],
)
def test_the_run_s_log_says_what_a_search_found(google: Search, expected: str) -> None:
    assert fares.said(fares.Searched((google,))) == expected
    with_kiwi = fares.Searched((google, resold(google, FareOutcome.OFFERS, offer(438)), resold(google)))
    assert fares.said(with_kiwi) == f'{expected}; the reseller: 438 EUR; the reseller: none'


def test_a_failed_search_says_why_in_its_note() -> None:
    with pytest.raises(ValueError, match='outcome is failed says why'):
        _ = Search.model_validate({**kept('GLA', FRIDAY, AT, FareOutcome.FAILED).model_dump(), 'note': None})


def test_a_reseller_s_search_lists_no_flight_without_a_price() -> None:
    with pytest.raises(ValueError, match='lists no flight without a price'):
        _ = kept('GLA', FRIDAY, AT, FareOutcome.LISTED, vendor=FareVendor.KIWI)


@pytest.mark.parametrize(
    ('vendor', 'outcome'),
    [
        (FareVendor.GOOGLE, FareOutcome.OFFERS),
        (FareVendor.GOOGLE, FareOutcome.LISTED),
        (FareVendor.GOOGLE_CHROME, FareOutcome.NONE),
        (FareVendor.KIWI, FareOutcome.NONE),
    ],
)
def test_only_an_empty_outbound_page_of_google_s_prices_nearby_dates(vendor: FareVendor, outcome: FareOutcome) -> None:
    empty = kept('GLA', FRIDAY, AT, FareOutcome.NONE).model_copy(update={'nearby': 3})
    assert Search.model_validate(empty.model_dump()).nearby == 3
    with pytest.raises(ValueError, match='prices no nearby date'):
        _ = Search.model_validate({**kept('GLA', FRIDAY, AT, outcome, vendor=vendor).model_dump(), 'nearby': 3})


def test_empty_pages_count_in_the_budget_and_not_among_the_searches_in_a_row_with_no_page(
    trips: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = pairing(monkeypatch)

    def google(reader: google_search.Reader, a: fares.Asked) -> Search:
        asked.append(a)
        if a.airport == 'LIS':
            return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(100),))
        return fares.search(a, FareVendor.GOOGLE_CHROME, (), listed=a.airport == 'BCN')

    monkeypatch.setattr(fares, 'google', google)
    fares.refresh(budget=6, max_seconds=fares.MAX_SECONDS)  # four from home, two kept for pairs; no search failed
    home = [a.airport for a in asked if a.origin == HOME]
    assert home == ['AMS', 'BCN', 'GLA', 'LIS']  # three with no price in a row, and the run goes on to its budget
    assert trips == home  # the reseller asked of each page Google gave
    assert [a.airport for a in asked if a.origin != HOME] == ['LIS']  # a pair is of a page Google priced alone
    assert capsys.readouterr().out.splitlines()[-1] == (
        '4 searches, 2 of them listing no flight, and 1 pairs; '
        'of 5 festival trips, 1 priced, 1 listed, 2 no_flight, 0 unanswered, 1 not_asked'
    )


# ----- pairs: a trip searched from home searched from another city too
def only(these: fare_trips.Trips) -> Callable[[dt.date], fare_trips.Trips]:
    """fare_trips.trips, giving these festival trips whatever the day."""

    def trips(_: dt.date) -> fare_trips.Trips:
        return these

    return trips


def five_trips(_: dt.date) -> dict[Trip, bool]:
    """Five festival trips due, each to its nearest airport."""
    return {trip(a, SOON): True for a in ('AMS', 'BCN', 'GLA', 'LIS', 'PRG')}


def pairing(monkeypatch: pytest.MonkeyPatch) -> list[fares.Asked]:
    """Five festival trips due, a quarter of the budget for pairs; the searches asked of Google, to be kept."""
    monkeypatch.setattr(fares, 'PAIR_SHARE', 0.25)
    monkeypatch.setattr(fare_trips, 'trips', five_trips)
    return []


def test_pairs_take_a_quarter_of_the_budget_after_the_searches_from_home(
    trips: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = pairing(monkeypatch)
    broke = NO_ANSWER

    def google(reader: google_search.Reader, a: fares.Asked) -> Search | Declined:
        asked.append(a)
        if a.airport == 'AMS' and a.origin == HOME:
            return broke  # a trip Google gave no answer to from home is paired with nothing
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(100),))

    monkeypatch.setattr(fares, 'google', google)
    fares.refresh(budget=8, max_seconds=fares.MAX_SECONDS)  # six answered from home, two pairs
    home = [a for a in asked if a.origin == HOME]
    assert [a.airport for a in home] == ['AMS', 'BCN', 'GLA', 'LIS', 'PRG']  # all there were
    day = now().date()
    assert asked[len(home) :] == [fares.Asked(fares.pair_origin(a, day), a.airport, a.out, a.back) for a in home[1:3]]
    assert trips == ['BCN', 'GLA', 'LIS', 'PRG']  # the reseller asked of home's alone
    kept = [s for s in kept_now() if s.origin != HOME]
    assert [(s.airport, s.outcome) for s in kept] == [('BCN', FareOutcome.OFFERS), ('GLA', FareOutcome.OFFERS)]
    # with fewer searches than trips due, the pairs' share is kept for them: three answered from home, one pair
    asked.clear()
    monkeypatch.setattr(
        fare_trips,
        'trips',
        only({trip(a, SOON + dt.timedelta(days=7)): True for a in ('MAD', 'NCE', 'OPO', 'MUC')}),
    )
    monkeypatch.setattr(fares, 'google', answering(dict.fromkeys(('MAD', 'NCE', 'OPO', 'MUC'), (offer(100),))))
    fares.refresh(budget=4, max_seconds=fares.MAX_SECONDS)
    later = [s for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME and s.depart > SOON]
    assert [(s.origin == HOME, s.airport) for s in later] == [
        (True, 'MAD'),
        (True, 'MUC'),
        (True, 'NCE'),
        (False, 'MAD'),
    ]
    searched = fare_trips.current(kept_now(), five_trips(day))[trip('BCN', SOON)].standing.searched
    assert searched is not None
    assert searched.origin == HOME


def test_a_run_with_no_pairs_makes_its_whole_budget_from_home(
    trips: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = pairing(monkeypatch)
    monkeypatch.setattr(fares, 'google', answering(dict.fromkeys(('AMS', 'BCN', 'GLA', 'LIS', 'PRG'), (offer(100),))))
    monkeypatch.setattr('sys.argv', ['fares', 'refresh', '--budget', '4', '--no-pairs'])
    fares.main()
    found = [s for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME]
    assert [(s.origin, s.airport) for s in found] == [(HOME, a) for a in ('AMS', 'BCN', 'GLA', 'LIS')]


def test_an_extra_airport_and_its_pair_are_searched_for_any_flight(
    trips: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fares, 'PAIR_SHARE', 0.25)
    monkeypatch.setattr(fare_trips, 'trips', only({trip('ABZ', SOON): False}))

    def address(_origin: str, _airport: str, _out: dt.date, _back: dt.date) -> str:
        return 'https://www.google.com/travel/flights'

    def answer(_reader: google_search.Reader, url: str, airports: tuple[str, str]) -> bytes:
        return (PAGES / 'google-bgo-lys-priced.txt').read_bytes()

    monkeypatch.setattr(google_search, 'address', address)
    monkeypatch.setattr(google_search.Reader, 'answer', answer)
    fares.refresh(budget=4, max_seconds=fares.MAX_SECONDS)
    assert [(s.origin != HOME, s.vendor, s.mode, s.outcome) for s in kept_now()] == [
        (False, FareVendor.GOOGLE_CHROME, FareMode.ANY, FareOutcome.OFFERS),
        (False, FareVendor.KIWI, FareMode.ANY, FareOutcome.NONE),
        (True, FareVendor.GOOGLE_CHROME, FareMode.ANY, FareOutcome.OFFERS),
    ]


def test_pairs_are_mostly_from_oslo_and_a_few_from_stavanger_and_trondheim() -> None:
    day = dt.date(2026, 11, 9)
    origins = [
        fares.pair_origin(fares.Asked(HOME, *trip(a, SOON + dt.timedelta(weeks=w))), day)
        for a in ('GLA', 'LIS', 'BCN', 'PRG', 'AMS')
        for w in range(20)
    ]
    assert {o: origins.count(o) > 0 for o in ('OSL', 'SVG', 'TRD')} == {'OSL': True, 'SVG': True, 'TRD': True}
    assert origins.count('OSL') > origins.count('SVG') + origins.count('TRD')


def test_a_trip_to_the_city_a_pair_would_leave_from_is_not_paired(
    trips: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    day = now().date()
    out = next(
        f
        for f in (SOON + dt.timedelta(weeks=w) for w in range(50))
        if fares.pair_origin(fares.Asked(HOME, *trip('OSL', f)), day) == 'OSL'
    )
    monkeypatch.setattr(fares, 'PAIR_SHARE', 0.25)
    monkeypatch.setattr(fare_trips, 'trips', only({trip('OSL', out): True}))
    monkeypatch.setattr(fares, 'google', answering({'OSL': (offer(60),)}))
    fares.refresh(budget=4, max_seconds=fares.MAX_SECONDS)
    assert [s.origin for s in kept_now() if s.vendor == FareVendor.GOOGLE_CHROME] == [HOME]


# ----- a festival's other airports
def three_airports(_: dt.date) -> dict[Trip, bool]:
    """Glasgow's trip: GLA its nearest, PIK and ABZ beside it; and Lisbon's, LIS its nearest."""
    return {trip('GLA', SOON): True, trip('PIK', SOON): False, trip('ABZ', SOON): False, trip('LIS', SOON): True}


@pytest.mark.usefixtures('trips')
def test_the_other_airports_are_searched_after_every_nearest_due(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fare_trips, 'trips', three_airports)
    asked: list[str] = []

    def google(reader: google_search.Reader, a: fares.Asked) -> Search:
        asked.append(a.airport)
        return fares.search(a, FareVendor.GOOGLE_CHROME, (offer(90),))

    monkeypatch.setattr(fares, 'google', google)
    fares.refresh(budget=3, max_seconds=fares.MAX_SECONDS)
    assert asked == ['GLA', 'LIS', 'ABZ']  # the two nearest first, then one extra, within the budget of three
    known = fare_trips.standings(kept_now())
    assert {k: st.state for k, st in known.items()} == dict.fromkeys(
        [trip('GLA', SOON), trip('LIS', SOON), trip('ABZ', SOON)], FareStanding.PRICED
    )


def two_aberdeen_trips(_: dt.date) -> dict[Trip, bool]:
    """Glasgow's trip and the next: GLA their nearest, ABZ beside it."""
    nxt = SOON + dt.timedelta(days=7)
    return {trip('GLA', SOON): True, trip('ABZ', SOON): False, trip('GLA', nxt): True, trip('ABZ', nxt): False}


def test_an_extra_s_search_for_direct_flights_alone_that_found_none_is_a_try_and_its_fare_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A trip the history searched for direct flights alone: one with none taught nothing, so the earlier fare stays the
    card's, and as that is no longer fresh the trip is due after its wait."""
    earlier = kept('ABZ', SOON, now() - dt.timedelta(days=20), offers=(offer(240),))
    direct = kept('ABZ', SOON, now() - dt.timedelta(days=1), FareOutcome.NONE, mode=FareMode.DIRECT)
    history = [earlier, direct, resold(direct)]
    monkeypatch.setattr(fare_trips, 'trips', two_aberdeen_trips)
    abz = fare_trips.current(history, two_aberdeen_trips(today()))[trip('ABZ', SOON)]
    assert (abz.standing.state, abz.standing.since, abz.fare and abz.fare.offer.price) == (
        FareStanding.PRICED,
        (direct,),
        240,
    )
    q = fares.queue(now(), history)
    assert [(w.trip.airport, w.age, w.tries) for w in q if w.due] == [
        ('GLA', None, 0),
        ('GLA', None, 0),
        ('ABZ', 20, 1),
        ('ABZ', None, 0),  # its other trip, never searched
    ]


# ----- the reseller
class Params(BaseModel):
    arguments: dict[str, object]


class Sent(BaseModel):
    """The reseller's call as sent: its tool's arguments under params."""

    params: Params


def resold_answer(*trips: tuple[float, int, tuple[str, ...]]) -> str:
    """The reseller's answer, as it sends it (server-sent events): each trip its price, stops out (none back) and the
    airlines of its flights, out then back, all on one ticket."""

    def leg(stops: int, names: Sequence[str]) -> dict[str, object]:
        return {'stops': stops, 'segments': [{'carrierName': n, 'carrier': 'XX'} for n in names]}

    found = {
        'itineraries': [
            {
                'id': '|'.join(f'aa_{i}' for i in range(len(names))),
                'price': price,
                'outbound': leg(stops, names[:-1]),
                'inbound': leg(0, names[-1:]),
            }
            for price, stops, names in trips
        ]
    }
    rpc = {'jsonrpc': '2.0', 'id': 1, 'result': {'content': [{'type': 'text', 'text': json.dumps(found)}]}}
    return f'event: message\ndata: {json.dumps(rpc)}\n\n'


def test_a_reseller_s_trips_are_its_offers_each_by_the_tickets_it_is_booked_on() -> None:
    """Kiwi.com's answer for Bergen to Aberdeen, 20 to 23 November 2026 (tests/pages/): KLM out and Widerøe back are a
    ticket each way, Norwegian and easyJet out are two tickets one way, a self-transfer."""
    found = fares.kiwi_offers((PAGES / 'kiwi-bgo-abz.txt').read_text())
    assert isinstance(found, tuple)
    by_ticket = [(o.price, o.ticket, o.stops_out, o.stops_back) for o in found]
    assert by_ticket[:2] == [(349.0, FareTicket.SELF_TRANSFER, 1, 1), (359.0, FareTicket.ONE_TICKET, 1, 0)]
    assert [o.ticket for o in found].count(FareTicket.SELF_TRANSFER) == 5
    wideroe = next(o for o in found if o.airlines == ('Widerøe', 'Widerøe'))
    assert (wideroe.price, wideroe.ticket, wideroe.stops_out) == (438.0, FareTicket.ONE_TICKET, 0)
    norwegian = next(o for o in found if o.airlines[0] == 'Norwegian Air Shuttle')
    assert (norwegian.price, norwegian.ticket) == (481.0, FareTicket.SELF_TRANSFER)


@pytest.mark.parametrize(
    ('answer', 'expected'),
    [
        (resold_answer(), ()),
        ('data: {"jsonrpc": "2.0", "id": 1, "result": {"isError": true, "content": []}}', 'no result'),
        ('data: {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"text": "{}x"}]}}', 'cannot be read'),
        (
            resold_answer((359, 1, ('KLM', 'KLM', 'Widerøe'))).replace('aa_0|aa_1|aa_2', 'aa_0|aa_1'),
            'no trip that can be read',
        ),
    ],
    ids=['no trip', 'an error', 'unreadable', 'a trip whose id is not its flights'],
)
def test_a_reseller_s_answer_with_no_trip_or_none_to_read(answer: str, expected: tuple[()] | str) -> None:
    found = fares.kiwi_offers(answer)
    assert found == expected if isinstance(expected, tuple) else expected in str(found)


def test_a_reseller_s_trip_that_cannot_be_read_is_left_out_and_the_others_kept() -> None:
    """Kiwi.com writes some trips with an id of more parts than flights, one mid-way: which flight a part is of cannot
    be told, so that trip is left out, not the answer; parts after the last flight's, of its ticket, are read."""
    answer = resold_answer((120, 1, ('KLM', 'KLM', 'SAS')), (140, 0, ('SAS', 'SAS')), (90, 0, ('Wizz', 'easyJet')))
    answer = answer.replace(r'\"aa_0|aa_1|aa_2\"', r'\"aa_0|aa_1|bb_0|aa_2\"', 1)  # a part mid-way: left out
    answer = answer.replace(r'\"aa_0|aa_1\"', r'\"aa_0|aa_1|aa_2\"', 1)  # a part after the last flight's: read
    found = fares.kiwi_offers(answer)
    assert isinstance(found, tuple)
    assert [(o.price, o.airlines) for o in found] == [(140.0, ('SAS', 'SAS')), (90.0, ('Wizz', 'easyJet'))]


@pytest.mark.usefixtures('trips')
def test_a_reseller_is_asked_each_trip_the_same_and_priced_where_google_lists_no_price(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[dict[str, object]] = []

    def post(address: web.Https, body: bytes, headers: Mapping[str, str]) -> bytes:
        assert (address, headers) == (fares.RESELLER, fares.RESELLER_HEADERS)
        sent.append(Sent.model_validate_json(body).params.arguments)
        return resold_answer((438, 0, ('Widerøe', 'Widerøe'))).encode()

    monkeypatch.setattr(fare_trips, 'trips', three_airports)
    monkeypatch.setattr(fares, 'google', answering({'GLA': (), 'LIS': (), 'PIK': (), 'ABZ': 'listed'}))
    monkeypatch.setattr(web, 'post', post)
    fares.refresh(budget=9, max_seconds=fares.MAX_SECONDS)
    # the reseller asked of each trip searched, the same, an extra's too: any flight, Friday to Monday
    monday = SOON + dt.timedelta(days=3)
    assert sent == [
        {
            'flyFrom': HOME,
            'flyTo': airport,
            'departureDate': SOON.strftime('%d/%m/%Y'),
            'returnDate': monday.strftime('%d/%m/%Y'),
            'currency': 'EUR',
            'sort': 'price',
        }
        for airport in ('GLA', 'LIS', 'ABZ', 'PIK')
    ]
    live = fare_trips.current(kept_now(), three_airports(today()))
    abz = live[trip('ABZ', SOON)]
    assert abz.fare is not None
    assert (abz.fare.offer.price, abz.fare.search.vendor, abz.fare.offer.airlines) == (
        438,
        FareVendor.KIWI,
        ('Widerøe', 'Widerøe'),
    )
    assert abz.standing.state == FareStanding.PRICED


@pytest.mark.usefixtures('trips')
def test_a_reseller_that_fails_is_kept_as_failed_and_the_run_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(address: web.Https, body: bytes, headers: Mapping[str, str]) -> Declined:
        return Declined(CallCause.TRANSIENT, 'mcp.kiwi.com: HTTP 503')

    monkeypatch.setattr(fares, 'google', answering({'GLA': 'listed', 'LIS': (offer(120),)}))
    monkeypatch.setattr(web, 'post', down)
    fares.refresh(budget=9, max_seconds=fares.MAX_SECONDS)  # no exit: the reseller's failure fails no run
    kiwi = sorted((s for s in kept_now() if s.vendor == FareVendor.KIWI), key=lambda s: s.airport)
    assert [(s.airport, s.outcome, s.note) for s in kiwi] == [
        (a, FareOutcome.FAILED, 'mcp.kiwi.com: HTTP 503') for a in ('GLA', 'LIS')
    ]
    assert fare_trips.current(kept_now(), two_trips(today()))[trip('GLA', SOON)].fare is None


# ----- the fares the site shows
def test_the_card_s_fare_is_the_cheapest_on_one_ticket_of_the_trip_s_latest_search() -> None:
    later = AT + dt.timedelta(days=7)
    history = [
        kept('LIS', FRIDAY, AT, offers=(offer(100),)),
        kept('LIS', FRIDAY, later, offers=(offer(150), offer(140, FareTicket.SELF_TRANSFER))),
        kept('GLA', FRIDAY, AT, offers=(offer(90),)),
        gone := kept('GLA', FRIDAY, later, FareOutcome.NONE),  # no flight now: the price is gone
        resold(gone),
        kept('PRG', FRIDAY, AT, offers=(offer(95),)),
        kept('PRG', FRIDAY, later, FareOutcome.NONE),  # an empty page alone: the price stays
        kept('OSL', FRIDAY, later, FareOutcome.FAILED),
        kept('BCN', FRIDAY, AT, offers=(offer(70),)),  # a trip no festival has any more
        kept('LIS', FRIDAY, later + dt.timedelta(hours=1), origin='OSL', offers=(offer(60),)),  # not from home
    ]
    live = fare_trips.current(
        history,
        dict.fromkeys([trip('LIS', FRIDAY), trip('GLA', FRIDAY), trip('PRG', FRIDAY), trip('OSL', FRIDAY)], True),
    )
    assert {k[0]: c.fare and c.fare.offer.price for k, c in live.items()} == {
        'LIS': 150,
        'GLA': None,
        'PRG': 95,
        'OSL': None,
    }


def test_the_flights_add_a_reseller_s_self_transfer_only_when_it_is_cheaper_than_the_fare() -> None:
    def with_resold(google: tuple[Offer, ...], trips: tuple[Offer, ...]) -> float | None:
        g = kept('LIS', FRIDAY, AT, offers=google or None, outcome=FareOutcome.OFFERS if google else FareOutcome.NONE)
        history = [g, resold(g, FareOutcome.OFFERS, *trips)]
        t = fare_trips.current(history, {trip('LIS', FRIDAY): True})[trip('LIS', FRIDAY)].transfer
        return t and t.offer.price

    split = (offer(300, FareTicket.SELF_TRANSFER), offer(180, FareTicket.SELF_TRANSFER), offer(150))
    assert with_resold((offer(200),), split) == 180  # the cheapest self-transfer, a one-ticket one cheaper aside
    assert with_resold((offer(170),), split) is None  # dearer than the fare
    assert with_resold((offer(180),), split) is None  # as dear as the fare
    assert with_resold((), split) is None  # an empty page: the reseller's one ticket the fare, dearer
    assert with_resold((), split[:2]) == 180  # no fare: any


def test_a_reseller_s_fare_is_taken_only_with_the_google_search_it_was_asked_with() -> None:
    later = AT + dt.timedelta(days=7)
    g = kept('ABZ', FRIDAY, AT, FareOutcome.LISTED, mode=FareMode.DIRECT)
    history = [g, resold(g, FareOutcome.OFFERS, offer(438), offer(300, FareTicket.SELF_TRANSFER))]
    found = fare_trips.current(history, {trip('ABZ', FRIDAY): False})[trip('ABZ', FRIDAY)]
    assert found.fare is not None
    assert found.fare.offer.price == 438  # on one ticket
    newer = [*history, kept('ABZ', FRIDAY, later, FareOutcome.LISTED, mode=FareMode.DIRECT)]
    found = fare_trips.current(newer, {trip('ABZ', FRIDAY): False})[trip('ABZ', FRIDAY)]
    assert (found.standing.state, found.fare) == (FareStanding.LISTED, None)  # the reseller's asked with the older


def test_a_reseller_s_search_is_paired_with_the_search_it_names_else_by_time() -> None:
    later = AT + dt.timedelta(minutes=1)
    first, second = kept('ABZ', FRIDAY, AT, FareOutcome.LISTED), kept('ABZ', FRIDAY, later, FareOutcome.LISTED)
    named = kept('ABZ', FRIDAY, later, vendor=FareVendor.KIWI, asked_with=first.id)
    assert fare_trips.resellers([first, second, named]) == {first.id: named}  # not the latest before it
    # one kept before a reseller's search named its: Google's made last before it, from and to the same, alike
    timed = kept('ABZ', FRIDAY, later + dt.timedelta(seconds=3), vendor=FareVendor.KIWI)
    other = kept('ABZ', FRIDAY, later, FareOutcome.LISTED, mode=FareMode.DIRECT)
    elsewhere = kept('ABZ', FRIDAY, later, FareOutcome.LISTED, origin='OSL')
    assert fare_trips.resellers([first, second, other, elsewhere, timed]) == {second.id: timed}
    assert fare_trips.resellers([timed, second.model_copy(update={'at': timed.at + dt.timedelta(seconds=1)})]) == {}


def test_only_a_reseller_s_search_is_asked_with_another(monkeypatch: pytest.MonkeyPatch) -> None:
    google = kept('ABZ', FRIDAY, AT)
    with pytest.raises(ValueError, match='asked with no other search'):
        _ = Search.model_validate({**google.model_dump(), 'asked_with': google.id})

    def post(address: web.Https, body: bytes, headers: Mapping[str, str]) -> bytes:
        return resold_answer().encode()

    monkeypatch.setattr(web, 'post', post)
    resold = fares.kiwi(fares.Asked(HOME, *trip('ABZ', FRIDAY)), google)
    assert (resold.vendor, resold.asked_with) == (FareVendor.KIWI, google.id)
    with pytest.raises(ValueError, match='asked_with'):  # checked as the search is made
        _ = fares.kiwi(fares.Asked(HOME, *trip('ABZ', FRIDAY)), google.model_copy(update={'id': 'no hash'}))
