"""The fares the build publishes while the admin lets the site show flight prices (pipeline/site.toml), and none while
not: what the fare history says of each trip the site links to, fresh for 14 days."""

import datetime as dt
from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import BaseModel

import pipeline
from pipeline import build_site_db, fare_store, site_settings
from pipeline import db as sqlite_db
from pipeline.enums import FareMode, FareOutcome, FareStanding, FareTicket, FareVendor
from pipeline.records import Offer, Search, StatusRow, digest, today
from tests import exports

HOME = 'BGO'  # the committed airports' home


class Trip(BaseModel, frozen=True):
    airport: str
    out_day: dt.date
    back_day: dt.date


class Check(Trip, frozen=True):
    standing: str
    price: float | None
    stops_out: int | None
    resold: str | None
    transfer_price: float | None
    transfer_airlines: str | None


class Page(BaseModel, frozen=True):
    prices_until: dt.date | None


def search(
    trip: Trip,
    days_ago: int,
    *offers: Offer,
    outcome: FareOutcome = FareOutcome.OFFERS,
    of: Search | None = None,
) -> Search:
    """A search of this trip from home, this many days ago; of the reseller's when asked with one of Google's."""
    at = dt.datetime.combine(today() - dt.timedelta(days=days_ago), dt.time(9, 1 if of else 0), dt.UTC)
    vendor = FareVendor.KIWI if of else FareVendor.GOOGLE
    return Search(
        id=digest(f'{trip} {vendor} {at}'),
        at=at,
        origin=HOME,
        airport=trip.airport,
        depart=trip.out_day,
        mode=FareMode.ANY,
        vendor=vendor,
        outcome=outcome,
        offers=offers,
        asked_with=of.id if of else None,
    )


def offer(price: float, ticket: FareTicket = FareTicket.ONE_TICKET) -> Offer:
    return Offer(price=price, ticket=ticket, stops_out=1, stops_back=None, airlines=('KLM', 'Finnair', 'KLM'))


def linked(site_db: Path) -> list[Trip]:
    """The trips the site links to, a month ahead or more, so that a fare's age alone ends it."""
    with sqlite_db.opened(site_db, 'ro') as db:
        trips = db.rows(
            Trip,
            'select distinct a.airport, s.out_day, s.back_day from airport_searches a'
            " join event_searches s on s.event_id = a.event_id where s.out_day > (select date(day, '+30 days')"
            ' from today) order by s.out_day, a.airport',
        )
    return list(trips)


def test_what_a_search_said_of_a_trip_the_site_links_to_is_published(
    site_db: Path, data_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weekends = [t for t in linked(site_db) if t.back_day - t.out_day == dt.timedelta(days=3)]
    longer = next(t for t in linked(site_db) if t.back_day - t.out_day > dt.timedelta(days=3))
    priced, listed, resold, old = weekends[:4]
    asked = search(resold, 2, outcome=FareOutcome.NONE)
    elsewhere = priced.model_copy(update={'airport': HOME})  # a trip no festival's
    exports.everything()
    for path in fare_store.kept():
        path.unlink()
    fare_store.write(
        fare_store.run_file(dt.datetime.combine(today(), dt.time(9), dt.UTC)),
        [
            search(priced, 3, offer(208), offer(240)),
            search(listed, 1, outcome=FareOutcome.LISTED),
            asked,
            search(resold, 2, offer(350), offer(290, FareTicket.SELF_TRANSFER), of=asked),
            search(old, 15, offer(90)),
            search(longer, 1, offer(70)),
            search(elsewhere, 1, offer(60)),
        ],
    )
    StatusRow.write([])
    text = pipeline.data(site_settings.FILE).read_text(encoding='utf-8')
    allowed = site_settings.parsed(text).model_copy(update={'flight_prices': 'when_fresh'})
    monkeypatch.setattr(site_settings, 'read', lambda: allowed)
    out = data_folder / 'site.sqlite'
    page = Page.model_validate(build_site_db.build(exports.EXPORT, out).site)

    none = {'stops_out': None, 'resold': None, 'transfer_price': None, 'transfer_airlines': None}
    one = none | {'stops_out': 1}
    by = {'resold': 'KLM and Finnair', 'transfer_price': 290, 'transfer_airlines': 'KLM and Finnair'}

    def check(trip: Trip, standing: FareStanding, price: float | None, more: Mapping[str, object]) -> Check:
        return Check.model_validate({**trip.model_dump(), 'standing': standing.value, 'price': price, **more})

    fresh = {
        check(priced, FareStanding.PRICED, 208, one),
        check(listed, FareStanding.LISTED, None, none),
        check(resold, FareStanding.PRICED, 350, one | by),
    }
    with sqlite_db.opened(out, 'rw') as db:
        # the stay of a longer festival is searched by no search, which is of a Friday to the Monday after it
        assert set(db.rows(Check, 'select * from fare_checks')) == fresh | {check(old, FareStanding.PRICED, 90, one)}
        assert set(db.rows(Check, 'select * from fresh_checks')) == fresh
        # the last day with a price is the reseller's, seen two days ago; the day after it none is left
        assert page.prices_until == today() + dt.timedelta(days=12)
        for days, prices in ((11, 2), (12, 1), (13, 0)):
            with db.transaction() as x:
                x.execute('update today set day = ?', [(today() + dt.timedelta(days=days)).isoformat()])
            assert db.value(int, 'select count(price) from fresh_checks') == prices, days


def test_no_fare_is_published_while_flight_prices_are_off(site_db: Path) -> None:
    """As the committed settings have it, whatever the fare history holds."""
    exports.committed(fare_store.FOLDER, site_settings.FILE)
    assert fare_store.read()
    assert site_settings.read().flight_prices == 'off'
    with sqlite_db.opened(site_db, 'ro') as db:
        assert db.value(int, 'select count(*) from fare_checks') == 0
    page = (site_db.parent / Path(build_site_db.SITE_JSON).name).read_text(encoding='utf-8')
    assert Page.model_validate_json(page).prices_until is None
