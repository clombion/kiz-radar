"""Ticket-page prices: rows to passes by key, the first read's checks, recording, changes, re-reads and agreement."""

import collections
import contextlib
import dataclasses
import datetime as dt
import html
import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from pydantic import ValidationError

from pipeline import (
    calls,
    data,
    prompt,
    read_page,
    spend,
    tickets,
    tickets_reading,
    tickets_state,
    tickets_store,
    two_readers,
)
from pipeline.calls import Declined
from pipeline.db import Db, Reader
from pipeline.enums import (
    CallCause,
    LayoutFault,
    Listing,
    Model,
    PassKind,
    Price,
    Recheck,
    Repair,
    RepairRefusal,
    Sales,
    SkipReason,
    Status,
    Style,
    Unreadable,
    Waiting,
)
from pipeline.enums import FirstRead as FirstReadState
from pipeline.extract import answers, load_extract, prices
from pipeline.read_page import Browsers
from pipeline.records import (
    JSON,
    RECIPE,
    AddressElsewhere,
    Api,
    ApiRecipe,
    ByPerson,
    Dispute,
    DuplicateKey,
    Embedded,
    Failed,
    Fault,
    Fetched,
    Find,
    FirstRead,
    FirstReadAnswer,
    FoundRow,
    FromJson,
    FromPage,
    FromText,
    Invalid,
    Json,
    LogEntry,
    ModelReads,
    NoRows,
    NotANumber,
    NoTickets,
    NoWidget,
    PageRecipe,
    Priced,
    PricedPass,
    PricedTier,
    Proposed,
    Provenance,
    Rate,
    Read,
    ReadPass,
    ReadTier,
    RecordError,
    Refused,
    Rejected,
    RepairEntry,
    Row,
    RowRefused,
    Sale,
    SelectorError,
    Skip,
    Snapshot,
    Stamped,
    StatusRow,
    SymbolUnsettled,
    Unread,
    Widget,
    real_day,
)
from pipeline.tickets import KnownPage
from tests import exports, jsons
from tests.exports import committed, shaped
from tests.fakes import AT, SITE_CLAIMS, Client, Cut, Memory, status_error

LATER = dt.datetime(2026, 11, 3, 5, tzinfo=dt.UTC)
DAY = dt.date(2026, 11, 1)  # a day after the reads
PAGE = 'https://my.weezevent.com/x'
SITE = exports.site('weezevent')


def stamp(day: int) -> dt.datetime:
    return dt.datetime(2026, 10, day, tzinfo=dt.UTC)


def row(
    key: str,
    name: str,
    amount: float,
    *,
    sold_out: bool = False,
    alt: float | None = None,
    price: str | None = None,
    fee: float | None = None,
) -> Row:
    return Row(
        key=key,
        name=name,
        price=price or f'€{amount:.2f}',
        amount=amount,
        currency='EUR',
        fee=fee,
        sold_out=sold_out,
        alt_amount=alt,
        alt_currency='CZK' if alt else None,
        alt_price=f'{alt} CZK' if alt else None,
    )


def entry(rows: Sequence[Row], at: dt.datetime = AT, page: str = PAGE) -> Read:
    return Read(at=at, page=page, recipe='weezevent@0123abcd', url=page, http=200, status=Status.READ, rows=tuple(rows))


def refused(at: dt.datetime) -> Failed:
    return Failed(at=at, page=PAGE, recipe='weezevent@0123abcd', status=Status.REFUSED, why='HTTP 429')


def broken(at: dt.datetime) -> Failed:
    return Failed(at=at, page=PAGE, recipe='weezevent@0123abcd', status=Status.LAYOUT_BROKEN, why='no ticket rows')


ROWS = (
    row('1', 'Fullpass Male 100€', 102.56, sold_out=True),
    row('2', 'Fullpass Female 100€', 102.56, sold_out=True),
    row('3', 'Fullpass Male 120€', 123.08),
    row('4', 'Fullpass Female 120€', 123.08),
    row('5', 'Shuttle from the airport', 56.41),
)


def changed(rows: Sequence[Row], i: int, **change: object) -> tuple[Row, ...]:
    """The rows, the i-th changed."""
    return tuple(r.model_copy(update=change) if n == i else r for n, r in enumerate(rows))


def tier(*keys: str, until: str | None = None, quantity: int | None = None, quote: str | None = None) -> ReadTier:
    return ReadTier(
        keys=keys, from_=None, until=None if until is None else real_day(until), quantity=quantity, date_quote=quote
    )


def pass_(
    *tiers: ReadTier,
    kind: PassKind = PassKind.FULL,
    style: Style | None = None,
    label: str | None = 'Fullpass',
    days: int | None = None,
    hotel: bool = False,
) -> ReadPass:
    return ReadPass(
        kind=kind,
        style=style,
        label_quote=label,
        group_size=1,
        days=days,
        includes_hotel=hotel,
        tiers=tiers or (tier('1', '2'), tier('3', '4')),
    )


def read(
    passes: Sequence[ReadPass] = (),
    *,
    skipped: Sequence[tuple[str, SkipReason]] = (('5', SkipReason.EXCURSION),),
    description: str = 'Prices rise on 1 December.',
    rule_quotes: Sequence[str] = (),
    styles: Sequence[Style] = (Style.BACHATA, Style.KIZOMBA),
    prompt_: str | None = None,
    rows_at: dt.datetime = AT,
) -> FirstRead:
    return FirstRead(
        event_id=7,
        title='Fest',
        start_date=dt.date(2027, 2, 5),
        end_date=dt.date(2027, 2, 7),
        country='Germany',
        read_by='agent',
        prompt=prompt_ or prompt.current('first_read').hash,
        styles=tuple(styles),
        rows_at=rows_at,
        description=description,
        passes=tuple(passes) or (pass_(),),
        skipped=tuple(Skip(key=k, reason=r) for k, r in skipped),
        rule_quotes=tuple(rule_quotes),
    )


def with_tier(fr: FirstRead, t: int, new: ReadTier) -> FirstRead:
    """The first read, the t-th tier of its first pass replaced."""
    ps = fr.passes[0]
    tiers = tuple(new if n == t else x for n, x in enumerate(ps.tiers))
    return fr.model_copy(update={'passes': (ps.model_copy(update={'tiers': tiers}), *fr.passes[1:])})


def with_pass(fr: FirstRead, **change: object) -> FirstRead:
    """The first read, its first pass changed."""
    return fr.model_copy(update={'passes': (fr.passes[0].model_copy(update=change), *fr.passes[1:])})


def tiers_of(answer: Priced) -> tuple[PricedTier, ...]:
    return answer.passes[0].tiers


def test_rows_become_passes_by_key() -> None:
    answer, unread, found = tickets_store.build(read(), entry(ROWS))
    assert found == []
    assert unread == []
    assert [(t.amount, t.sold_out) for t in tiers_of(answer)] == [(102.56, True), (123.08, False)]
    assert tiers_of(answer)[1].quote == 'Fullpass Male 120€ €123.08'


def test_a_tier_is_sold_out_only_when_all_its_tickets_are() -> None:
    answer = tickets_store.build(read(), entry(changed(ROWS, 3, sold_out=True)))[0]
    assert tiers_of(answer)[1].sold_out is False


def test_unread_tickets_are_counted_and_kept_out() -> None:
    answer, unread, found = tickets_store.build(read(), entry((*ROWS, row('6', 'Fullpass Male 140€', 143.59))))
    assert unread == ['6']
    assert found == []
    assert all(t.amount != 143.59 for t in tiers_of(answer))


def test_a_tier_whose_tickets_are_gone_is_left_out() -> None:
    assert [t.amount for t in tiers_of(tickets_store.build(read(), entry(ROWS[2:]))[0])] == [123.08]


def test_tickets_of_one_tier_that_now_differ_in_price_need_a_new_first_read() -> None:
    rows = changed(ROWS, 3, amount=128.21, price='€128.21')
    assert 'the first read needs doing again' in tickets_store.build(read(), entry(rows))[2][0]


def test_amounts_are_checked_against_their_quotes() -> None:
    rows = changed(ROWS, 2, price='see below')
    assert any(p.startswith('amounts:') for p in tickets_store.build(read(), entry(rows))[2])


def test_first_read_maps_every_ticket_once() -> None:
    assert tickets_store.read_problems(read(skipped=()), [entry(ROWS)]) == [
        'key 5 (Shuttle from the airport €56.41): neither in a tier nor skipped'
    ]
    fr = read(skipped=(('5', SkipReason.EXCURSION), ('3', SkipReason.CLASS)))
    assert 'key 3: in the read twice' in tickets_store.read_problems(fr, [entry(ROWS)])
    fr = read(skipped=(('5', SkipReason.EXCURSION), ('9', SkipReason.CLASS)))
    assert 'key 9: not on the page' in tickets_store.read_problems(fr, [entry(ROWS)])


def test_first_read_needs_the_logged_read_it_names() -> None:
    assert 'is no read' in tickets_store.read_problems(read(), [entry(ROWS, at=stamp(2))])[0]


@pytest.mark.parametrize(
    ('quote', 'ok'),
    [('Prices rise on 1 December', True), ('Fullpass Male 120€', True), ('Prices rise on 2 December', False)],
)
def test_date_quotes_come_from_the_description_or_the_tiers_tickets(quote: str, ok: bool) -> None:
    fr = with_tier(read(), 1, tier('3', '4', until='11-30', quote=quote))
    assert (tickets_store.read_problems(fr, [entry(ROWS)]) == []) == ok


def read_json(**change: object) -> str:
    """A first read's file, with these fields changed."""
    return json.dumps(read().model_dump(mode='json') | change)


def first_tier_json(**tier_: object) -> str:
    """A first read's file whose second tier is this."""
    fr: dict[str, object] = read().model_dump(mode='json')
    fr['passes'] = [
        {**read().passes[0].model_dump(mode='json'), 'tiers': [tier('1', '2').model_dump(mode='json'), tier_]}
    ]
    return json.dumps(fr)


@pytest.mark.parametrize(('until', 'quote'), [('11-30', None), (None, 'Prices rise on 1 December')])
def test_a_date_quote_goes_with_a_date_and_only_with_one(until: str | None, quote: str | None) -> None:
    text = first_tier_json(keys=['3', '4'], **{'from': None}, until=until, quantity=None, date_quote=quote)
    found = tickets_store.checked_read(text)
    assert isinstance(found, list)
    assert found[0].startswith('schema: passes/0/tiers/1')
    assert 'date_quote' in found[0]


def test_price_notes_come_from_the_description_only() -> None:
    assert tickets_store.read_problems(read(rule_quotes=['Prices rise on 1 December']), [entry(ROWS)]) == []
    assert tickets_store.read_problems(read(rule_quotes=['Fullpass Male 120€']), [entry(ROWS)]) != []


@pytest.fixture(autouse=True)
def recipes_and_rates() -> None:
    """The tests' recipes, which say which sites are ticket shops, and the committed rates, which price the models'
    answers."""
    exports.recipes()
    committed(Rate.FILE)


@pytest.fixture
def files() -> Path:
    """The tickets folder of the test's data folder, with festival 7's first read and one logged read."""
    tickets_store.save_read(read())
    tickets_store.append(7, entry(ROWS))
    return data(tickets_store.TICKETS)


def recorded_7() -> tickets_store.Written:
    found = tickets_store.recorded(tickets_store.stored())
    assert found.problems == []
    return found.written[7]


def test_recording_twice_records_the_same(files: Path) -> None:
    assert tickets_store.record(7) == []
    before = recorded_7()
    assert tickets_store.record(7) == []
    assert recorded_7() == before


def test_an_unchanged_page_changes_only_the_read_date(files: Path) -> None:
    before = recorded_7()
    tickets_store.append(7, entry(ROWS, at=LATER))
    now = recorded_7()
    assert now.answer == before.answer
    assert now.page == before.page.model_copy(update={'read_on': LATER.date()})


def test_a_failed_read_keeps_the_last_prices(files: Path) -> None:
    before = recorded_7()
    tickets_store.append(7, refused(LATER))
    assert recorded_7() == before


def test_changes_between_reads() -> None:
    later = changed(
        changed((*ROWS[1:], row('6', 'Fullpass Male 140€', 143.59)), 2, sold_out=True), 3, amount=60.0, price='€60.00'
    )
    got = [text for _, text in tickets_store.changes([entry(ROWS), entry(later, at=LATER)])]
    assert got == [
        'new: Fullpass Male 140€ €143.59',
        'gone: Fullpass Male 100€ €102.56',
        'sold out: Fullpass Female 120€ €123.08',
        'price: Shuttle from the airport €56.41 → €60.00',
    ]
    assert tickets_store.changes([entry(ROWS), entry(ROWS, at=LATER)]) == []


def recorded_tier(until: str | None = None, quantity: int | None = None, *, sold_out: bool = False) -> PricedTier:
    """A tier a first read records."""
    return PricedTier.model_validate(
        {
            'amount': 90,
            'currency': 'EUR',
            'fee': None,
            'alt': None,
            'sale': {'from': None, 'until': until, 'quantity': quantity, 'current': False},
            'sold_out': sold_out,
            'quote': 'q',
        }
    )


RECHECK_CASES: list[tuple[list[PricedTier], str, tuple[Recheck, bool]]] = [
    (
        [recorded_tier('11-30'), recorded_tier('2026-12-31'), recorded_tier(sold_out=True)],
        '2026-11-15',
        (Recheck.DATED, False),
    ),
    ([recorded_tier('11-30'), recorded_tier('12-31')], '2027-01-01', (Recheck.DATED, True)),
    ([recorded_tier('11-30', quantity=50), recorded_tier('12-31')], '2026-11-15', (Recheck.MONTHLY, True)),
    ([recorded_tier('11-30'), recorded_tier()], '2026-11-15', (Recheck.MONTHLY, True)),
    ([recorded_tier(), recorded_tier(sold_out=True)], '2026-11-15', (Recheck.MONTHLY, True)),
    ([recorded_tier('11-30', sold_out=True)], '2026-11-15', (Recheck.MONTHLY, True)),
    ([recorded_tier('2026-11-15')], '2026-11-15', (Recheck.DATED, False)),  # its last date is today: not yet
    ([recorded_tier('2026-11-14')], '2026-11-15', (Recheck.DATED, True)),
]


@pytest.mark.parametrize(('tiers', 'today', 'expected'), RECHECK_CASES)
def test_recheck_classes(tiers: list[PricedTier], today: str, expected: tuple[Recheck, bool]) -> None:
    assert tickets_store.recheck(tiers, dt.date(2027, 2, 5), dt.date.fromisoformat(today))[:2] == expected


def test_every_recheck_class_is_reached() -> None:
    assert {expected[0] for *_, expected in RECHECK_CASES} == set(Recheck)


def test_a_streak_counts_the_refused_and_unreachable_reads_back_to_the_last_other() -> None:
    gone = refused(stamp(3)).model_copy(update={'status': Status.UNREACHABLE})
    assert tickets_store.streak([entry(ROWS), refused(stamp(2)), gone]) == 2
    assert tickets_store.streak([refused(stamp(1)), entry(ROWS)]) == 0
    assert tickets_store.streak([refused(stamp(1)), broken(stamp(2))]) == 0  # a broken recipe waits for its fix instead


def test_two_reads_agree_on_meaning_not_on_wording() -> None:
    b = with_pass(read(), label_quote='Fullpass Male')
    b = with_tier(b, 0, tier('2', '1'))
    assert tickets.meaning(read()) == tickets.meaning(b)


DISAGREE: list[Callable[[FirstRead], FirstRead]] = [
    lambda r: with_pass(r, kind=PassKind.PARTY),
    lambda r: with_pass(r.model_copy(update={'skipped': ()}), tiers=(*r.passes[0].tiers, tier('5'))),
    lambda r: with_tier(r, 1, tier('3', '4', until='11-30', quote='Prices rise on 1 December')),
    lambda r: with_pass(r, style=Style.KIZOMBA),
]


@pytest.mark.parametrize('change', DISAGREE, ids=['another pass', 'a skip become a tier', 'a date', 'a style'])
def test_two_reads_disagree_on_a_pass_a_skip_a_date_or_a_style(change: Callable[[FirstRead], FirstRead]) -> None:
    assert tickets.meaning(read()) != tickets.meaning(change(read()))


@pytest.mark.parametrize(
    ('text', 'number'),
    [
        ('3,125.00', 3125),
        ('1.800,00', 1800),
        ('81.03', 81.03),
        ('1 800', 1800),
        ('1.800', 1800),
        ('9,5', 9.5),
        ('free', None),
    ],
)
def test_numbers_as_sites_write_them(text: str, number: float | None) -> None:
    assert tickets_reading.number(text) == number


RAW: dict[str, str | None] = {
    'key': '1',
    'name': 'Fullpass',
    'price': '€81.03',
    'amount': '81.03',
    'currency': '€',
    'fee': None,
    'alt_price': None,
    'alt_amount': None,
    'alt_currency': None,
    'sold_out': None,
}


@dataclasses.dataclass
class Pages:
    """A source of pages (tickets_reading.Source): what each address answers a plain request, and the rows a recipe
    finds in a browser, or the error it fails with."""

    fetched: dict[str, tickets_reading.Fetch] = dataclasses.field(default_factory=dict[str, tickets_reading.Fetch])
    raw: Sequence[dict[str, str | None]] = ()
    error: Exception | None = None
    texts: list[str] = dataclasses.field(default_factory=list[str])

    def get(self, url: str) -> tickets_reading.Fetch:
        if url not in self.fetched:
            pytest.fail(f'{url}: this address needs no request')
        return self.fetched[url]

    def rows(self, url: str, recipe: PageRecipe, *, visible: bool | None) -> tickets_reading.Shown:
        if self.error:
            raise self.error
        return 200, 'Tickets', list(self.raw), '' if self.raw else 'No tickets here'


def attempted(raw: Sequence[dict[str, str | None]] = (), error: Exception | None = None) -> LogEntry | Declined:
    """attempt() on a page whose recipe finds these rows, or fails with this error."""
    site = SITE._replace(recipe=SITE.recipe.model_copy(update={'widget': None}))
    return tickets_reading.attempt(PAGE, site, Pages(raw=raw, error=error))


def attempt_with(raw: Sequence[dict[str, str | None]] = (), error: Exception | None = None) -> LogEntry:
    """attempted(), a read that made a log entry."""
    got = attempted(raw, error)
    assert not isinstance(got, Declined)
    return got


def why(entry_: LogEntry) -> str:
    assert isinstance(entry_, Failed)
    return entry_.why


@pytest.mark.parametrize(
    ('change', 'field'),
    [
        ({'amount': None}, 'amount'),
        ({'currency': '¤'}, 'currency'),  # a mark no currency of pipeline/currencies.py has
        ({'alt_amount': '3,125.00', 'alt_currency': 'CZK'}, 'second price'),
    ],
)
def test_a_row_the_recipe_reads_wrong_breaks_the_layout(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str | None], field: str
) -> None:
    got = attempt_with([RAW | change])
    assert got.status == Status.LAYOUT_BROKEN
    assert field in why(got)


def test_two_rows_with_one_key_break_the_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    got = attempt_with([RAW, RAW | {'name': 'Partypass'}])
    assert got.status == Status.LAYOUT_BROKEN
    assert 'two rows with key 1' in why(got)


def test_a_read_that_fails_says_whose_failure_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recipe's (layout_broken), the address's (unreachable), or no read at all for want of a browser, which is no
    entry of the festival's log."""
    from pipeline import read_page

    def status(error: Exception) -> Status | Declined:
        got = attempted(error=error)
        return got if isinstance(got, Declined) else got.status

    assert status(read_page.RecipeError('bad selector')) == Status.LAYOUT_BROKEN
    assert status(read_page.UnreachableError('net::ERR_CONNECTION_RESET')) == Status.UNREACHABLE
    match status(read_page.NoBrowserError("Executable doesn't exist")):
        case Declined() as d:
            assert d.cause == CallCause.STRUCTURAL
        case other:
            pytest.fail(f'a read with no browser is {other}')


def test_a_failure_is_recorded_with_its_type_and_its_first_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """A browser's error carries its call log after its first line; every failure keeps the type and that line."""
    from patchright.sync_api import Error

    from pipeline import read_page

    browser = Error('Timeout 60000ms exceeded.\nCall log:\n  - navigating to "https://my.weezevent.com/x"')
    assert calls.why(browser) == 'Error: Timeout 60000ms exceeded.'
    got = attempt_with(error=read_page.UnreachableError(calls.why(browser)))
    assert why(got) == 'UnreachableError: Error: Timeout 60000ms exceeded.'
    got = attempt_with(error=read_page.RecipeError('no element\nCall log:'))
    assert why(got) == 'the recipe fails on the page: RecipeError: no element'


def test_a_good_row_is_read_with_its_currency_code(monkeypatch: pytest.MonkeyPatch) -> None:
    got = attempt_with([RAW])
    assert isinstance(got, Read)
    assert got.rows[0].currency == 'EUR'


def test_the_log_holds_only_entries_of_its_record(files: Path) -> None:
    _ = (files / 'log' / '7.jsonl').write_text('{"at": "x"}\n')
    with pytest.raises(SystemExit):
        _ = tickets_store.log(7)


def test_a_log_line_edited_in_place_and_merged_back_is_caught(files: Path) -> None:
    with (files / 'log' / '7.jsonl').open('a') as f:
        _ = f.write(entry(ROWS).model_copy(update={'http': 304}).model_dump_json() + '\n')
    with pytest.raises(SystemExit, match='two entries at'):
        _ = tickets_store.log(7)


def test_a_log_line_is_written_as_the_entry_was_made(files: Path) -> None:
    tickets_store.append(7, refused(LATER))
    assert JSON.validate_json((files / 'log' / '7.jsonl').read_text().splitlines()[-1]) == {
        'at': LATER.isoformat(),
        'page': PAGE,
        'recipe': 'weezevent@0123abcd',
        'status': 'refused',
        'why': 'HTTP 429',
    }  # a failure that reached no address has none
    assert tickets_store.log(7)[-1] == refused(LATER)


def test_a_new_ticket_page_needs_a_new_first_read(files: Path) -> None:
    tickets_store.append(7, entry(ROWS, at=LATER, page='https://my.weezevent.com/y'))
    assert 'the ticket page changed' in tickets_store.record(7)[0]


def draft_file(files: Path, fr: FirstRead) -> None:
    (files / 'drafts').mkdir(exist_ok=True)
    _ = (files / 'drafts' / '7.json').write_text(fr.dumped())


def test_a_draft_becomes_the_first_read_once_it_passes(files: Path) -> None:
    draft_file(files, read(skipped=()))
    assert tickets_store.record(7) != []
    assert (files / 'drafts' / '7.json').exists()
    first = tickets_store.first_read(7)
    assert isinstance(first, FirstRead)
    assert first.skipped == read().skipped
    draft_file(files, read())
    assert tickets_store.record(7) == []
    assert not (files / 'drafts' / '7.json').exists()
    assert tickets_store.first_read(7) == read()


def test_a_draft_starts_with_the_festival_and_nothing_read(files: Path) -> None:
    tickets_store.save_draft(tickets.draft_of(FEST, entry(ROWS), 'agent'))
    saved = jsons.read(files / 'drafts' / '7.json')
    assert [jsons.at(saved, k) for k in ('passes', 'skipped', 'rule_quotes', 'rows_at')] == [[], [], [], AT.isoformat()]
    assert any('passes' in p for p in tickets_store.record(7))  # a draft with no pass is not a first read


def test_recipes_are_read_as_their_record() -> None:
    committed(tickets_store.SITES)
    assert tickets_store.sites()
    _ = (data(tickets_store.SITES) / 'x.json').write_text(json.dumps({'site': 'x'}))
    with pytest.raises(SystemExit):
        _ = tickets_store.sites()


def festival(**change: object) -> tickets_state.Festival:
    """A festival as festivals() gives it: by default to come, with no first read and no ticket page."""
    return dataclasses.replace(BASE, **change)


BASE = tickets_state.Festival(
    id=7,
    title='Fest',
    start_date=dt.date(2027, 2, 5),
    end_date=dt.date(2027, 2, 7),
    country='Germany',
    description='Prices rise on 1 December.',
    over=False,
    styles=(Style.BACHATA, Style.KIZOMBA),
    links=(),
    found=None,
    first_read=None,
    log=(),
    tiers=(),
    described=None,
    page=None,
    disputed=False,
    need=FirstReadState.NONE,
)
FEST = festival(page=KnownPage(PAGE, None))
ANSWER = FirstReadAnswer(passes=read().passes, skipped=read().skipped, rule_quotes=read().rule_quotes)


def answer(kind: PassKind = PassKind.FULL, label: str | None = 'Fullpass') -> str:
    ps = ANSWER.passes[0].model_copy(update={'kind': kind, 'label_quote': label})
    return ANSWER.model_copy(update={'passes': (ps,)}).model_dump_json()


def test_two_models_that_agree_give_the_first_ones_read(files: Path) -> None:
    fr = tickets.models_read(Client(answer(), answer(label=None)), FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(fr, FirstRead)
    assert fr.passes == ANSWER.passes
    assert fr.read_by == 'claude-opus-5-5 + claude-sonnet-5-5'
    assert not (files / 'disputed' / '7.json').exists()


def test_when_two_models_disagree_a_third_read_settles_it(files: Path) -> None:
    replies = answer(), answer(PassKind.PARTY), answer(PassKind.PARTY)
    fr = tickets.models_read(Client(*replies), FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(fr, FirstRead)
    assert fr.passes[0].kind == PassKind.PARTY
    assert fr.read_by == 'claude-sonnet-5-5 + claude-fable-5-1'
    assert not (files / 'disputed' / '7.json').exists()


def test_when_no_two_models_agree_all_reads_wait_for_an_agent(files: Path) -> None:
    replies = answer(), answer(PassKind.PARTY), answer(PassKind.OTHER)
    assert isinstance(tickets.models_read(Client(*replies), FEST, entry(ROWS), [entry(ROWS)]), Dispute)
    disputed = Dispute.parse((files / 'disputed' / '7.json').read_bytes())
    assert set(disputed.reads) == {*two_readers.MODELS, two_readers.TIE_BREAK}


def test_a_read_that_failed_makes_no_dispute_and_the_reads_made_are_kept(files: Path) -> None:
    """One model's read and two failed calls: no dispute (a dispute is of reads made), the festival is read again
    next run, and the read made is kept, so that the next run asks only the others."""
    busy = Cut(status_error(529))
    out = tickets.models_read(Client(answer(), busy, busy), FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(out, Declined)
    assert out.cause == CallCause.TRANSIENT
    assert not (files / 'disputed' / '7.json').exists()
    client = Client(answer(label=None))
    found = tickets.models_read(client, FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(found, FirstRead)
    assert len(client.messages.asked) == 1  # Opus's read was kept: only Sonnet was asked
    assert not (files / 'partial' / '7.json').exists()


def test_the_budget_spent_between_two_models_keeps_the_read_paid_for(files: Path) -> None:
    client = Client(answer())
    original = spend.spent
    calls_made: list[None] = []

    def spent() -> str | None:
        calls_made.append(None)
        return 'spent' if len(calls_made) > 1 else original()

    with pytest.MonkeyPatch.context() as m:
        m.setattr(spend, 'spent', spent)
        out = tickets.models_read(client, FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(out, Declined)
    assert out.stops
    kept = ModelReads.parse((files / 'partial' / '7.json').read_bytes())
    assert set(kept.reads) == {two_readers.MODELS[0]}


def test_a_model_that_misreads_answers_again_with_the_checkers_lines(files: Path) -> None:
    wrong = ANSWER.model_copy(update={'skipped': ()}).model_dump_json()
    client = Client(wrong, answer())
    fr = tickets.ask_read(client, Model.CLAUDE_OPUS_5_5, FEST, entry(ROWS), [entry(ROWS)])
    assert isinstance(fr, FirstRead)
    assert fr.read_by == Model.CLAUDE_OPUS_5_5
    assert 'neither in a tier nor skipped' in str(client.messages.asked[1][-1]['content'])


def test_a_festival_that_no_longer_fits_its_first_read_is_left_out(files: Path) -> None:
    assert tickets_store.record(7) == []
    tickets_store.append(7, entry(changed(ROWS, 3, amount=128.21, price='€128.21'), at=LATER))
    found = tickets_store.recorded(tickets_store.stored())
    assert 'the first read needs doing again' in found.problems[0]
    assert found.written == {}


HELD = SITE_CLAIMS[0]  # a site a site claim says no recipe can read


def sold(state: Sales, page: str | None = None) -> FoundRow:
    """How an agent found festival 7 sells: a search that found nothing was of its links (festival()'s)."""
    links = tickets_state.links_hash(()) if state == Sales.NONE_FOUND else None
    return FoundRow(event_id=7, event='Fest', state=state, page=page, links=links, found_by='agent', note='n')


WAITS_CASES: list[tuple[tickets_state.Festival, Waiting]] = [
    (festival(), Waiting.PAGE),
    (festival(page=KnownPage('https://example.org/tickets', None)), Waiting.RECIPE),
    (festival(page=KnownPage(f'https://{HELD.host}/x', None)), HELD.then),  # a site claim
    (festival(page=KnownPage(PAGE, SITE)), Waiting.NOTHING),
    (festival(found=sold(Sales.OFFLINE)), Waiting.NOTHING),
    (festival(found=sold(Sales.NOT_YET)), Waiting.SALES_OPEN),
    (festival(found=sold(Sales.CLOSED)), Waiting.NOTHING),
    (festival(found=sold(Sales.NONE_FOUND)), Waiting.NOTHING),
    (
        festival(found=sold(Sales.SHOP, 'https://example.org/t'), page=KnownPage('https://example.org/t', None)),
        Waiting.RECIPE,
    ),
    (festival(page=KnownPage(PAGE, SITE), need=FirstReadState.DISPUTED), Waiting.AGENT),
    (
        festival(
            need=FirstReadState.CURRENT,
            first_read=read(),
            log=(refused(stamp(1)), refused(stamp(2)), refused(stamp(3))),
        ),
        Waiting.SESSION,
    ),
    (festival(need=FirstReadState.CURRENT, first_read=read(), log=(entry(ROWS),)), Waiting.NOTHING),
    (festival(need=FirstReadState.NOT_NEEDED), Waiting.NOTHING),
    (festival(need=FirstReadState.AWAITS_ANSWER), Waiting.NOTHING),
    (festival(over=True), Waiting.NOTHING),  # it is over: nothing to wait for
    (
        festival(
            need=FirstReadState.CURRENT,
            first_read=read(),  # refusals, then a broken recipe: it waits for the recipe's fix
            log=(refused(stamp(1)), refused(stamp(2)), broken(stamp(3))),
        ),
        Waiting.RECIPE_FIX,
    ),
]


@pytest.mark.parametrize(('f', 'expected'), WAITS_CASES)
def test_what_a_festival_waits_for(f: tickets_state.Festival, expected: Waiting) -> None:
    assert tickets_state.waiting(f) == expected


def repair(
    outcome: Proposed | Refused | Rejected | Unread, broken: str | None = SITE.version, host: str = 'my.weezevent.com'
) -> RepairEntry:
    """A repair of the site on the host, of the recipe as broken."""
    return RepairEntry(
        at=AT,
        site=host.split('.')[-2],
        hosts=(host,),
        broken=broken,
        prompt='0' * 16,
        by='agent',
        stated=(),
        checked=(),
        outcome=outcome,
    )


PROPOSED = Proposed(repair=Repair.PROPOSED, candidate='weezevent@00000000', changes=())
UNREAD = Unread(repair=Repair.UNREADABLE, reason=Unreadable.HUMAN_CHECK, quote='Checking your browser')
BY_PERSON = Rejected(repair=Repair.REJECTED, candidate=None, reasons=(ByPerson(refusal=RepairRefusal.PERSON),))
A_DRAFT = Refused(  # a draft its record refuses
    repair=Repair.REFUSED,
    candidate=None,
    reasons=(Invalid(refusal=RepairRefusal.INVALID, errors=(RecordError(loc=('answer',), type='missing'),)),),
)
NEW_PAGE = 'https://shop.new.example/fest'
REVIEW_CASES = [  # what a festival waits for once its site's repairs are these
    (festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)), (repair(PROPOSED),), Waiting.RECIPE_REVIEW),
    (festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)), (repair(UNREAD),), Waiting.RECIPE_REVIEW),
    (festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)), (repair(BY_PERSON),), Waiting.RECIPE_FIX),
    # a draft the check refused leaves the proposal before it waiting
    (
        festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)),
        (repair(PROPOSED), repair(A_DRAFT)),
        Waiting.RECIPE_REVIEW,
    ),
    (festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)), (repair(A_DRAFT),), Waiting.RECIPE_FIX),
    # a repair of the recipe as it stood before: the recipe changed since, so it no longer waits on that one
    (
        festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),)),
        (repair(PROPOSED, 'weezevent@ffffffff'),),
        Waiting.RECIPE_FIX,
    ),
    # a new site's recipe proposed
    (
        festival(need=FirstReadState.NONE, page=KnownPage(NEW_PAGE, None)),
        (repair(PROPOSED, None, 'shop.new.example'),),
        Waiting.RECIPE_REVIEW,
    ),
    # an unreadable answer for a site a claim settles: the claim says what its festivals wait for
    (
        festival(need=FirstReadState.NONE, page=KnownPage('https://held.example/fest', None)),
        (repair(UNREAD, None, 'held.example'),),
        Waiting.NOTHING,
    ),
    # a repair that waits changes nothing for a festival that waits for no recipe
    (festival(page=KnownPage(PAGE, SITE), log=(entry(ROWS),)), (repair(PROPOSED),), Waiting.NOTHING),
]


@pytest.mark.parametrize(('f', 'entries', 'expected'), REVIEW_CASES)
def test_a_festival_waits_for_a_review_while_its_sites_repair_does(
    f: tickets_state.Festival, entries: tuple[RepairEntry, ...], expected: Waiting
) -> None:
    for e in entries:
        tickets_store.append_repair(e)
    assert tickets_state.waiting(f) == expected


def test_every_waits_for_state_is_reached() -> None:
    """waiting() is total over its states: the cases above reach them all."""
    assert {expected for _, expected in WAITS_CASES} | {expected for *_, expected in REVIEW_CASES} == set(Waiting)


def test_the_status_lists_every_festival_past_ones_too(files: Path) -> None:
    counts = tickets_state.write_status(
        [
            festival(id=9, need=FirstReadState.CURRENT),
            festival(),
            festival(id=8, page=KnownPage('https://example.org/t', None)),
            festival(id=6, over=True, found=sold(Sales.CLOSED)),
        ]
    )
    got = [(r.event_id, r.waits_for, r.first_read, r.sales) for r in StatusRow.read()]
    assert got == [
        (6, Waiting.NOTHING, FirstReadState.NONE, Sales.CLOSED),
        (7, Waiting.PAGE, FirstReadState.NONE, None),
        (8, Waiting.RECIPE, FirstReadState.NONE, None),
        (9, Waiting.NOTHING, FirstReadState.CURRENT, None),
    ]
    assert counts == {Waiting.PAGE: 1, Waiting.RECIPE: 1, Waiting.NOTHING: 2}
    assert StatusRow.path().read_text().splitlines()[0] == ','.join(StatusRow.columns())


@pytest.fixture
def paging(files: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    def one(db: Reader, i: int, page: str | None = None) -> tickets_state.Festival:
        return festival(id=i, links=('https://example.org/a',))

    def festivals(
        db: Reader, today: dt.date, only: int | None = None, *, every: bool = False
    ) -> list[tickets_state.Festival]:
        assert (only, every) == (None, True)  # status(), which reads every festival
        return [festival()]

    monkeypatch.setattr(tickets, 'one', one)
    monkeypatch.setattr(tickets_state, 'festivals', festivals)  # what status() reads
    FoundRow.write([])
    return files


def test_a_found_page_is_recorded_once_and_a_cut_link_refused(memory: Memory, paging: Path) -> None:
    tickets.cmd_page(memory(), 7, tickets.Sold('https://example.org/t', Sales.SHOP, 'its site', 'agent'))
    tickets.cmd_page(memory(), 7, tickets.Sold(None, Sales.OFFLINE, 'by message only', 'agent'))
    assert [(r.state, r.page, r.note) for r in FoundRow.read()] == [(Sales.OFFLINE, None, 'by message only')]
    assert StatusRow.read()[0].waits_for == Waiting.PAGE
    with pytest.raises(SystemExit):
        tickets.cmd_page(memory(), 7, tickets.Sold('https://example.org/t…', Sales.SHOP, 'cut', 'agent'))


def test_a_search_that_found_nothing_holds_until_the_links_change(memory: Memory, paging: Path) -> None:
    tickets.cmd_page(memory(), 7, tickets.Sold(None, Sales.NONE_FOUND, 'a search found no ticket page', 'agent'))
    found = tickets_state.found_pages()[7]
    assert found.links == tickets_state.links_hash(['https://example.org/a'])
    assert found.links != tickets_state.links_hash(['https://example.org/a', 'https://example.org/b'])


@pytest.mark.parametrize(
    ('url', 'state'),
    [(None, Sales.SHOP), ('https://example.org/t', Sales.OFFLINE), ('https://example.org/t', Sales.CLOSED)],
)
def test_only_a_shop_has_a_page(memory: Memory, paging: Path, url: str | None, state: Sales) -> None:
    with pytest.raises(SystemExit):
        tickets.cmd_page(memory(), 7, tickets.Sold(url, state, 'n', 'agent'))


@pytest.mark.parametrize(
    'line',
    [
        '7,Fest,offline,https://x.org,,agent,n',
        '7,Fest,soon,,,agent,n',
        '7,Fest,none_found,,,agent,n',
        '7,Fest,offline,,0123456789abcdef,agent,n',
    ],
)
def test_sales_states_are_checked_when_read(files: Path, line: str) -> None:
    _ = (FoundRow.path()).write_text('event_id,event,state,page,links,found_by,note\n' + line + '\n')
    with pytest.raises((SystemExit, ValueError)):
        _ = tickets_state.found_pages()


def test_a_fee_the_site_adds_is_in_the_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    got = attempt_with([RAW | {'price': '€119.00 + €1.00 fee.', 'amount': '119.00', 'fee': '1.00'}])
    assert isinstance(got, Read)
    assert (got.rows[0].amount, got.rows[0].fee) == (120, 1)


def one_tier(rows: Sequence[Row]) -> FirstRead:
    return read(passes=[pass_(tier(*(r.key for r in rows)), label=None)], skipped=())


def test_a_tier_keeps_its_fee_and_its_quote_shows_it() -> None:
    rows = [row('1', 'Fullpass', 120.0, price='€119.00 + €1.00 fee.', fee=1.0)]
    answer_, _, found = tickets_store.build(one_tier(rows), entry(rows))
    assert found == []
    assert tiers_of(answer_)[0].fee == 1.0


@pytest.mark.parametrize(
    ('until', 'sold_out', 'ok'), [('09-30', False, False), ('09-30', True, True), ('11-30', False, True)]
)
def test_a_ticket_on_sale_cant_have_a_price_that_ended(until: str, sold_out: bool, ok: bool) -> None:
    rows = changed(changed(ROWS, 2, sold_out=sold_out), 3, sold_out=sold_out)
    fr = read(description='Until 30 September or 30 November.')
    fr = with_tier(fr, 1, tier('3', '4', until=until, quote='Until 30 September or 30 November'))
    assert (tickets_store.read_problems(fr, [entry(rows)]) == []) == ok


def test_a_free_ticket_is_skipped_not_priced() -> None:
    rows = [*ROWS, row('6', 'Kids 12 & under : FREE', 0.0, price='Free')]
    fr = read((pass_(), pass_(tier('6'), kind=PassKind.OTHER, label=None)))
    free = 'key 6 (Kids 12 & under : FREE Free) is free: no pass is sold for nothing; skip it with its reason'
    assert tickets_store.read_problems(fr, [entry(rows)]) == [f'passes[1].tiers[0]: {free}']
    fr = read(skipped=(('5', SkipReason.EXCURSION), ('6', SkipReason.DISCOUNT)))
    assert tickets_store.read_problems(fr, [entry(rows)]) == []


def test_recipe_placeholders_name_fields_or_attributes() -> None:
    """The row reader fills {field} and {@attr} in css and match (its own pattern, taken from its script); any other
    name would leave the field empty on every page, and {3} must stay a regex count."""
    from pipeline.read_page import ROWS_JS

    found = re.search(r't\.replace\(/(.+?)/g', ROWS_JS)
    assert found
    pattern = found[1].replace('\\\\', '\\')
    wrong: list[str] = []
    for site, known in tickets_store.sites().items():
        if not isinstance(recipe := known.recipe, PageRecipe):
            continue
        names = {name for name, _ in recipe.fields.named()}
        for name, f in recipe.fields.named():
            for text in (f.css or '', f.match or '') if f else ():
                found_names = ((m[1], m[2]) for m in re.finditer(pattern, text))
                wrong += [f'{site}.{name}: {{{at}{k}}}' for at, k in found_names if not at and k not in names]
    assert wrong == []
    assert not re.search(pattern, '[A-Z]{3}')
    assert [(m[1], m[2]) for m in re.finditer(pattern, '"{@value}" {name}')] == [('@', 'value'), ('', 'name')]


def test_a_recipes_fields_are_named_in_order() -> None:
    recipe = SITE.recipe
    assert [n for n, _ in recipe.fields.named()] == list(type(recipe.fields).model_fields)


TICKET: dict[str, object] = {
    'uuid': 'b4cb',
    'name': {'text': 'Couples Party Pass'},
    'price': {'price': 185.0},
    'distributionFee': 6.75,
    'stockLeft': 0,
    'available': False,
}


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        (FromJson(json_='name.text'), 'Couples Party Pass'),
        (FromJson(json_='available'), 'false'),
        (FromJson(json_='missing.path'), None),
        (FromPage(page='"priceCurrency":"([A-Z]{3})"'), 'EUR'),
        (FromText(text='{price.price} + {distributionFee} fee'), '185.0 + 6.75 fee'),
        (FromJson(json_='stockLeft', match='^0$'), '0'),
        (None, None),
    ],
)
def test_api_fields_read_a_ticket_and_its_page(field: FromJson | FromPage | FromText | None, value: str | None) -> None:
    ticket = JSON.validate_python(TICKET)
    assert tickets_reading.api_value(field, ticket, '<script>{"priceCurrency":"EUR"}</script>') == value


def test_a_ticket_of_embedded_json_is_read_from_its_own_record() -> None:
    """Kizzbee's page embeds its variations as JSON; one in stock listed before one sold out is in stock (a pattern
    over the whole attribute ran on into the next variation)."""
    variations = [
        {'attributes': {'attribute_pa_pass': 'full-men'}, 'variation_id': 1, 'display_price': 95, 'is_in_stock': True},
        {
            'attributes': {'attribute_pa_pass': 'full-women'},
            'variation_id': 2,
            'display_price': 90,
            'is_in_stock': False,
        },
    ]
    page = (
        f'<form class="variations_form" data-product_variations="{html.escape(json.dumps(variations))}">'
        '<option value="full-men">Full Pass Men</option><option value="full-women">Full Pass Women</option></form>'
        '<script>{"priceCurrency":"EUR"}</script>'
    )
    recipe = exports.site('kizzbee').recipe
    assert isinstance(recipe, ApiRecipe)
    assert isinstance(recipe.api, Embedded)
    found = re.search(recipe.api.json_, page)
    assert found is not None
    rows = [
        tickets_reading.parsed(r, {}) for r in tickets_reading.json_rows(html.unescape(found[1]), recipe, page, PAGE)
    ]
    assert [(r['key'], r['name'], r['amount'], r['currency'], r['sold_out']) for r in rows] == [
        ('1', 'Full Pass Men', 95.0, 'EUR', False),
        ('2', 'Full Pass Women', 90.0, 'EUR', True),
    ]


@pytest.mark.parametrize(
    ('host', 'nothing'),
    [
        ('www.booking.com', True),
        ('booking.com', True),
        ('www.trybooking.com', False),  # a ticket shop whose name ends like a hotel site's
        ('www.facebook.com', True),
        ('grandhotel-lisboa.pt', True),
        ('maps.app.goo.gl', True),
        ('www.weezevent.com', False),
    ],
)
def test_a_host_sells_nothing_by_its_domain_or_a_word_of_its_name(host: str, nothing: bool) -> None:
    assert tickets_state.sells_nothing(host) == nothing


def test_a_link_in_a_description_leaves_the_punctuation_after_it(memory: Memory) -> None:
    db = shaped(memory())
    with db.transaction() as tx:
        exports.festival(tx, 7, description_text='Tickets: https://www.trybooking.com/DCHEZ. See you!')
    assert tickets_state.links(db) == {7: ['https://www.trybooking.com/DCHEZ']}


def test_a_recipe_reads_the_page_or_the_api_never_a_mix() -> None:
    api, page = (
        jsons.read(exports.RECIPES / 'goandance.json'),
        jsons.read(exports.RECIPES / 'weeztix.json'),
    )
    assert isinstance(api, dict)
    assert isinstance(page, dict)

    def valid(recipe: Json) -> bool:
        try:
            _ = RECIPE.validate_json(json.dumps(recipe))
        except ValueError:
            return False
        return True

    assert valid(api)
    assert valid(page)
    assert not valid(api | {'row': '.ticket'})  # an API recipe with page rows
    assert not valid(page | {'api': api['api']})  # page rows and an API
    assert not valid(page | {'fields': api['fields'], 'row': page['row']})  # page rows read by api fields


@pytest.mark.parametrize(
    ('find', 'fits'),
    [
        ({'css': '.gone'}, True),  # there or not
        ({'match': 'Sold out'}, True),
        ({'css': '.stock', 'attr': 'data-left'}, False),
        ({}, False),
    ],
)
def test_a_sold_out_field_reads_no_value_that_every_row_has(find: dict[str, str], *, fits: bool) -> None:
    assert isinstance(SITE.recipe, PageRecipe)
    found = Find.model_validate({'css': None, 'attr': None, 'match': None} | find)
    sold_out = SITE.recipe.fields.model_copy(update={'sold_out': found})
    given = SITE.recipe.model_copy(update={'fields': sold_out}).model_dump_json()
    if fits:
        _ = RECIPE.validate_json(given)
    else:
        with pytest.raises(ValidationError, match='would make every ticket sold out'):
            _ = RECIPE.validate_json(given)


def test_no_rows_are_an_empty_page_where_a_site_lists_its_tickets_or_hides_sold_out_ones() -> None:
    """An API's empty list, or a page with no rows on a site that hides sold-out tickets (no sold_out field), lists
    nothing; no rows on a page that shows its sold-out tickets is a broken recipe."""
    started = tickets_reading.Attempt(AT, PAGE, 'goandance@0123abcd', url=PAGE, http=200)
    api = exports.site('goandance').recipe
    page = SITE.recipe
    assert isinstance(page, PageRecipe)
    hides = page.model_copy(update={'fields': page.fields.model_copy(update={'sold_out': None})})
    for recipe, status in ((api, Status.EMPTY), (hides, Status.EMPTY), (page, Status.LAYOUT_BROKEN)):
        got = tickets_reading.judged(started, 'Tickets', [], recipe)
        assert (got.status, got.rows if isinstance(got, Read) else None) == (
            status,
            () if status == Status.EMPTY else None,
        )


def dollar_site(*symbols: dict[str, Json]) -> PageRecipe:
    """Weezevent's recipe on two hosts, settling the dollar sign as these say."""
    recipe = jsons.read(exports.RECIPES / 'weezevent.json')
    assert isinstance(recipe, dict)
    parsed = RECIPE.validate_json(
        json.dumps(recipe | {'hosts': ['my.weezevent.com', 'ca.weezevent.com'], 'symbols': list(symbols)})
    )
    assert isinstance(parsed, PageRecipe)
    return parsed


@pytest.mark.parametrize(
    ('symbols', 'page', 'currency'),
    [
        ((), PAGE, None),  # $ is no one currency: a recipe that doesn't settle it reads no row
        (({'shown': '$', 'means': 'USD'},), PAGE, 'USD'),
        (({'shown': '$', 'means': 'CAD', 'hosts': ['ca.weezevent.com']},), 'https://ca.weezevent.com/x', 'CAD'),
        (({'shown': '$', 'means': 'CAD', 'hosts': ['ca.weezevent.com']},), PAGE, None),  # settled on another host
    ],
)
def test_a_symbol_of_several_currencies_is_the_one_the_recipe_settles_for_the_host(
    symbols: tuple[dict[str, Json], ...], page: str, currency: str | None
) -> None:
    started = tickets_reading.Attempt(AT, page, 'weezevent@0123abcd', url=page, http=200)
    got = tickets_reading.judged(
        started, 'Tickets', [RAW | {'price': '$81.03', 'currency': '$'}], dollar_site(*symbols)
    )
    if currency is None:
        assert got.status == Status.LAYOUT_BROKEN
        assert "currency '$' names USD, CAD" in why(got)
    else:
        assert isinstance(got, Read)
        assert got.rows[0].currency == currency


@pytest.mark.parametrize(
    'symbol',
    [
        {'shown': '€', 'means': 'EUR'},  # € is one currency: nothing to settle
        {'shown': '$', 'means': 'EUR'},  # not one $ names
        {'shown': '$', 'means': 'USD', 'hosts': ['www.weezevent.com']},  # no host of the recipe
    ],
)
def test_a_recipe_settles_only_a_symbol_of_several_currencies_as_one_of_them_on_its_hosts(
    symbol: dict[str, Json],
) -> None:
    with pytest.raises(ValueError, match=r'symbols|names'):
        _ = dollar_site(symbol)
    with pytest.raises(ValueError, match='settled twice'):
        _ = dollar_site({'shown': '$', 'means': 'USD'}, {'shown': '$', 'means': 'CAD', 'hosts': ['ca.weezevent.com']})


@pytest.mark.parametrize(
    ('site', 'sold_out', 'ok'),
    [
        ('kizzbee', {'json': 'is_in_stock', 'match': '^false$'}, True),
        ('kizzbee', {'json': 'is_in_stock'}, False),  # "true" is text too: every ticket sold out
        ('kizzbee', {'json': 'is_in_stock', 'match': 'false'}, False),
        ('goandance', {'json': 'stockLeft', 'match': '0'}, False),  # 10 left would be sold out
        ('tikoria', {'css': None, 'attr': 'aria-disabled', 'match': '^true$'}, True),
        ('tikoria', {'css': None, 'attr': 'aria-disabled', 'match': None}, False),  # aria-disabled="false" too
        ('tikoria', {'css': '.sold-out', 'attr': None, 'match': None}, True),  # a mark found is sold out
    ],
)
def test_a_sold_out_field_reads_sold_out_from_its_value_not_from_any_value(
    site: str, sold_out: dict[str, Json], ok: bool
) -> None:
    recipe = jsons.read(exports.RECIPES / f'{site}.json')
    fields = jsons.at(recipe, 'fields')
    assert isinstance(fields, dict)
    fields['sold_out'] = sold_out
    try:
        _ = RECIPE.validate_json(json.dumps(recipe))
    except ValueError:
        assert not ok
    else:
        assert ok


def test_a_page_that_lists_nothing_now_records_no_pass_and_says_so(files: Path) -> None:
    tickets_store.append(
        7, Read(at=LATER, page=PAGE, recipe='weezevent@0123abcd', url=PAGE, http=200, status=Status.EMPTY, rows=())
    )
    assert recorded_7().answer.passes == ()  # every ticket is gone
    assert tickets_store.page_shows(7, PAGE) == Status.EMPTY
    assert tickets_store.page_shows(7, 'https://another.example/t') is None


SUSPENDED = 'PAGE SUSPENDED Please try again later'


def closed_site() -> PageRecipe:
    """Weezevent's recipe, saying a page is closed by the words of Billetweb's suspended page."""
    recipe = SITE.recipe
    assert isinstance(recipe, PageRecipe)
    return recipe.model_copy(update={'closed': 'PAGE SUSPENDED', 'widget': None})


def closed_read(at: dt.datetime) -> Read:
    return Read(
        at=at,
        page=PAGE,
        recipe='weezevent@0123abcd',
        url=PAGE,
        http=200,
        status=Status.CLOSED,
        rows=(),
        notice='PAGE SUSPENDED',
    )


def test_a_page_with_no_rows_that_says_its_sales_are_closed_is_a_closed_read() -> None:
    """By its recipe's closed pattern, on the page's text with its whitespace collapsed; rows are read whatever the
    page says, and a recipe with no closed pattern breaks on a page with no rows, as before."""
    started = tickets_reading.Attempt(AT, PAGE, 'weezevent@0123abcd', url=PAGE, http=200)
    got = tickets_reading.judged(started, 'Shop', [], closed_site(), 'PAGE\n  SUSPENDED  Please try again later')
    assert isinstance(got, Read)
    assert (got.status, got.rows, got.notice) == (Status.CLOSED, (), 'PAGE SUSPENDED')
    with_rows = tickets_reading.judged(started, 'Shop', [RAW], closed_site(), SUSPENDED)
    assert with_rows.status == Status.READ
    assert tickets_reading.judged(started, 'Shop', [], closed_site(), 'Tickets').status == Status.LAYOUT_BROKEN
    assert tickets_reading.judged(started, 'Shop', [], SITE.recipe, SUSPENDED).status == Status.LAYOUT_BROKEN
    refused = tickets_reading.Attempt(AT, PAGE, 'weezevent@0123abcd', url=PAGE, http=403)
    assert tickets_reading.judged(refused, 'Shop', [], closed_site(), SUSPENDED).status == Status.CLOSED


def test_a_page_whose_ticket_widget_is_gone_and_that_says_its_sales_are_closed_is_a_closed_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page the widget is looked for in, as its HTML's text: no shop and the closed words are a closed read of
    that page; no shop and no such words still break the recipe."""
    suspended = '<div id="message"><div class="title">PAGE SUSPENDED</div><script>var shop;</script></div>'
    widget = Widget.model_validate({'in': 'html', 'pattern': r'https://shop\.example/\d+', 'address': '{0}'})
    recipe = closed_site().model_copy(update={'widget': widget})
    site = SITE._replace(recipe=recipe)
    got = tickets_reading.attempt(PAGE, site, Pages({PAGE: tickets_reading.Fetch(200, suspended)}))
    assert isinstance(got, Read)
    assert (got.status, got.url, got.http, got.notice) == (Status.CLOSED, PAGE, 200, 'PAGE SUSPENDED')
    got = tickets_reading.attempt(PAGE, site, Pages({PAGE: tickets_reading.Fetch(200, '<p>Tickets soon</p>')}))
    assert isinstance(got, Failed)
    assert got.status == Status.LAYOUT_BROKEN


def faults_of(got: LogEntry | Declined) -> tuple[Fault, ...]:
    assert isinstance(got, Failed)
    assert got.status == Status.LAYOUT_BROKEN
    return got.faults


GOANDANCE = exports.site('goandance')
WIDGETED = SITE._replace(
    recipe=SITE.recipe.model_copy(
        update={
            'widget': Widget.model_validate({'in': 'html', 'pattern': r'https://shop\.example/\d+', 'address': '{0}'})
        }
    )
)
TO_WIDGET = '<a href="https://shop.example/12">Tickets</a>'
LOOSE_API = GOANDANCE._replace(
    recipe=GOANDANCE.recipe.model_copy(
        update={'api': Api(id='data-host="([^"]+)"', url='https://{id}/tickets', items='tickets')}
    )
)
FAULT_CASES = [
    (
        lambda: attempted(error=read_page.RecipeError('bad selector')),
        (SelectorError(fault=LayoutFault.SELECTOR_ERROR),),
    ),
    (
        lambda: tickets_reading.attempt(PAGE, WIDGETED, Pages({PAGE: tickets_reading.Fetch(200, '<p>Soon</p>')})),
        (NoWidget(fault=LayoutFault.NO_WIDGET),),
    ),
    (
        lambda: tickets_reading.attempt(PAGE, GOANDANCE, Pages({PAGE: tickets_reading.Fetch(200, '<p>Soon</p>')})),
        (NoTickets(fault=LayoutFault.NO_TICKETS),),
    ),
    (  # the page points its widget at a host that is none of the recipe's
        lambda: tickets_reading.attempt(PAGE, WIDGETED, Pages({PAGE: tickets_reading.Fetch(200, TO_WIDGET)})),
        (AddressElsewhere(fault=LayoutFault.ADDRESS_ELSEWHERE, url='https://shop.example/12'),),
    ),
    (  # its page's id takes the API's address to another host
        lambda: tickets_reading.attempt(
            PAGE, LOOSE_API, Pages({PAGE: tickets_reading.Fetch(200, '<i data-host="b.example">')})
        ),
        (AddressElsewhere(fault=LayoutFault.ADDRESS_ELSEWHERE, url='https://b.example/tickets'),),
    ),
    (lambda: attempted([]), (NoRows(fault=LayoutFault.NO_ROWS),)),
    (
        lambda: attempted([RAW | {'amount': None}]),
        (RowRefused(fault=LayoutFault.ROW_REFUSED, row=0, name='Fullpass', fields=('amount',)),),
    ),
    (  # a second price without its words: the row as a whole
        lambda: attempted([RAW | {'alt_amount': '3,125.00', 'alt_currency': 'CZK'}]),
        (RowRefused(fault=LayoutFault.ROW_REFUSED, row=0, name='Fullpass', fields=()),),
    ),
    (
        lambda: tickets_reading.judged(
            tickets_reading.Attempt(AT, PAGE, SITE.version, url=PAGE, http=200),
            'Tickets',
            [RAW | {'price': '$81.03', 'currency': '$'}],
            dollar_site(),
        ),
        (SymbolUnsettled(fault=LayoutFault.SYMBOL_UNSETTLED, row=0, name='Fullpass', field='currency', shown='$'),),
    ),
    (
        lambda: attempted([RAW | {'fee': '2,80 €'}]),
        (NotANumber(fault=LayoutFault.NOT_A_NUMBER, row=0, name='Fullpass', field='fee', shown='2,80 €'),),
    ),
    (
        lambda: attempted([RAW | {'alt_price': 'or 3 125 Kč', 'alt_amount': '3 125 Kč', 'alt_currency': 'CZK'}]),
        (NotANumber(fault=LayoutFault.NOT_A_NUMBER, row=0, name='Fullpass', field='alt_amount', shown='3 125 Kč'),),
    ),
    (
        lambda: attempted([RAW, RAW | {'name': 'Partypass'}]),
        (DuplicateKey(fault=LayoutFault.DUPLICATE_KEY, key='1'),),
    ),
]


@pytest.mark.parametrize(('read', 'faults'), FAULT_CASES)
def test_a_broken_read_names_its_faults(read: Callable[[], LogEntry | Declined], faults: tuple[Fault, ...]) -> None:
    """The log keeps what broke the recipe as typed faults, which a repair's check and its question read, beside the
    words."""
    assert faults_of(read()) == faults


@pytest.mark.parametrize(('fee', 'read'), [(None, None), ('', None), (' ', None), ('0.0', None), ('2,80', 2.8)])
def test_a_row_with_no_fee_or_a_fee_of_nothing_has_none(fee: str | None, read: float | None) -> None:
    got = attempted([RAW | {'fee': fee}])
    assert isinstance(got, Read)
    assert got.rows[0].fee == read


def test_every_layout_fault_is_reached() -> None:
    assert {f.fault for _, faults in FAULT_CASES for f in faults} == set(LayoutFault)


def test_only_a_broken_read_names_faults() -> None:
    with pytest.raises(ValueError, match='finds no fault'):
        _ = Failed.model_validate(refused(AT).model_dump() | {'faults': (NoRows(fault=LayoutFault.NO_ROWS),)})


def test_a_kept_page_reads_again_as_it_was_fetched_and_nothing_else() -> None:
    """A snapshot answers each address its read fetched, as it answered then, and no other: nothing reaches the web."""
    page, uuid = 'https://www.goandance.com/en/events/1-fest', '0f0f0f0f-0000-4000-8000-000000000001'
    api = f'https://www.goandance.com/api/event/{uuid}/tickets'
    folder = data('') / 'fetched'
    folder.mkdir()
    ticket = {'uuid': 'a', 'name': {'text': 'Full pass'}, 'price': {'price': 50}, 'distributionFee': 2, 'stockLeft': 0}
    _ = (folder / 'fetched-0.html').write_text(f'<i data-event-uuid="{uuid}">{{"priceCurrency":"EUR"}}</i>')
    _ = (folder / 'fetched-1.html').write_text(json.dumps({'allTickets': [ticket]}))
    fetched = (
        Fetched(url=page, status=200, file='fetched-0.html'),
        Fetched(url=api, status=200, file='fetched-1.html'),
    )
    snap = Snapshot(
        event_id=7, at=AT, page=page, recipe=GOANDANCE.version, fetched=fetched, address=None, visible=False
    )
    _ = tickets_store.keep(snap.model_copy(update={'at': AT - dt.timedelta(days=1)}), folder)
    first = data(tickets_store.SNAPSHOTS) / '7'
    _ = tickets_store.keep(snap, folder)
    assert len(list(first.iterdir())) == 1  # a festival keeps its latest snapshot only
    found = tickets_store.snapshot(7)
    assert found is not None
    kept, where = found
    assert kept == snap
    got = tickets_reading.attempt(page, GOANDANCE, tickets_reading.Kept(kept, where, Browsers()), at=AT)
    assert isinstance(got, Read)
    assert (got.at, got.url, [(r.key, r.amount, r.sold_out) for r in got.rows]) == (AT, api, [('a', 52.0, True)])
    elsewhere = page.replace('1-fest', '2-fest')
    with pytest.raises(tickets_reading.NotKeptError, match='2-fest'):  # not a failed read: the snapshot lacks it
        _ = tickets_reading.attempt(elsewhere, GOANDANCE, tickets_reading.Kept(kept, where, Browsers()))


def test_a_page_its_snapshot_did_not_open_is_not_kept() -> None:
    """A recipe that finds a widget where the snapshot's read found none asks for a page the snapshot never opened."""
    page = 'https://www.example.com/fest'
    folder = data('') / 'fetched'
    folder.mkdir()
    _ = (folder / 'fetched-0.html').write_text('<a href="https://shop.example.com/e/1">Tickets</a>')
    fetched = (Fetched(url=page, status=200, file='fetched-0.html'),)
    snap = Snapshot(event_id=7, at=AT, page=page, recipe=SITE.version, fetched=fetched, address=None, visible=False)
    where = tickets_store.keep(snap, folder)
    widget = Widget.model_validate({'in': 'html', 'pattern': r'https://shop\.example\.com/e/\d+', 'address': '{0}'})
    recipe = SITE.recipe.model_copy(update={'widget': widget, 'hosts': ('www.example.com', 'shop.example.com')})
    with pytest.raises(tickets_reading.NotKeptError, match=r'shop\.example\.com'):
        _ = tickets_reading.attempt(
            page, tickets_store.Site(recipe, SITE.version), tickets_reading.Kept(snap, where, Browsers())
        )


def test_a_closed_read_quotes_its_words_and_only_a_closed_read_does() -> None:
    with pytest.raises(ValueError, match='quotes the words'):
        _ = Read.model_validate(closed_read(AT).model_dump() | {'notice': None})
    with pytest.raises(ValueError, match='quotes the words'):
        _ = Read.model_validate(entry(ROWS).model_dump() | {'notice': 'PAGE SUSPENDED'})
    with pytest.raises(ValueError, match='lists its rows'):
        _ = Read.model_validate(closed_read(AT).model_dump() | {'rows': entry(ROWS).rows})


def test_a_recipe_says_a_page_is_closed_by_a_regular_expression() -> None:
    recipe = jsons.read(exports.RECIPES / 'billetweb.json')
    assert isinstance(recipe, dict)
    with pytest.raises(ValueError, match='no regular expression'):
        _ = RECIPE.validate_json(json.dumps(recipe | {'closed': 'Page (suspended'}))


def test_a_page_closed_after_its_first_read_records_no_pass_waits_for_nothing_and_says_its_sales_are_closed(
    files: Path,
) -> None:
    """Its first read stays, so a later read with rows records its passes again."""
    tickets_store.append(7, closed_read(LATER))
    assert recorded_7().answer.passes == ()
    assert tickets_store.page_shows(7, PAGE) == Status.CLOSED
    assert prices.price_state([], Sales.SHOP, PAGE, shows=Status.CLOSED) == Price.CLOSED
    f = tickets_state.assessed(
        festival(first_read=read(), log=tuple(tickets_store.log(7)), page=KnownPage(PAGE, SITE)), DAY
    )
    assert (f.need, tickets_state.waiting(f)) == (FirstReadState.CURRENT, Waiting.NOTHING)
    assert tickets_store.recheck((), f.start_date, DAY)[1]  # read again on every run, to see it reopen
    reopened = dt.datetime(2026, 11, 4, tzinfo=dt.UTC)
    tickets_store.append(7, entry(ROWS, at=reopened))
    assert recorded_7().answer.passes != ()
    assert tickets_store.page_shows(7, PAGE) == Status.READ


def test_a_first_read_with_no_pass_is_refused() -> None:
    found = tickets_store.checked_read(read_json(passes=[], skipped=[{'key': k, 'reason': 'room'} for k in '12345']))
    assert isinstance(found, list)
    assert any('passes' in p for p in found)


def test_a_page_that_broke_its_recipe_waits_for_a_fix_with_or_without_a_first_read() -> None:
    assert tickets_state.waiting(festival(page=KnownPage(PAGE, SITE), log=(broken(stamp(2)),))) == Waiting.RECIPE_FIX
    assert tickets_state.waiting(festival(first_read=read(), log=(entry(ROWS), broken(LATER)))) == Waiting.RECIPE_FIX


def test_a_day_pass_is_one_day_whether_its_days_say_1_or_nothing() -> None:
    a, b = (with_pass(read(), kind=PassKind.DAY, days=days) for days in (None, 1))
    assert tickets.meaning(a) == tickets.meaning(b)


EVENTBRITE = Widget(
    in_='address', pattern='/e/[^?#]*?-?(\\d{10,})(?:[?#]|$)', address='https://{host}/checkout-external?eid={1}'
)
WEEZEVENT = Widget(
    in_='html', pattern='https://widget\\.weezevent\\.com/ticket/[A-Z0-9-]+/', address='{0}?locale=en-GB'
)


def no_request(*args: object, **kwargs: object) -> None:
    pytest.fail('this address needs no request')


@pytest.mark.parametrize(
    ('url', 'address'),
    [
        (
            'https://www.eventbrite.pt/e/tukina-lisboa-tickets-1977918538593',
            'https://www.eventbrite.pt/checkout-external?eid=1977918538593',
        ),
        (
            'https://www.eventbrite.ca/e/1986387397177?aff=oddtdtcreator',
            'https://www.eventbrite.ca/checkout-external?eid=1986387397177',
        ),
        (
            'https://www.eventbrite.pt/checkout-external?eid=1986728317880',
            'https://www.eventbrite.pt/checkout-external?eid=1986728317880',
        ),
    ],
)
def test_a_widget_builds_the_address_from_the_link(url: str, address: str) -> None:
    recipe = SITE.recipe
    assert isinstance(recipe, PageRecipe)
    on = recipe.model_copy(update={'widget': EVENTBRITE, 'hosts': ('www.eventbrite.pt', 'www.eventbrite.ca')})
    assert tickets_reading.widget(url, on, Pages()) == address


@pytest.mark.parametrize(
    'url',
    [
        'http://www.example.com/t',
        'https://example.com.b.example/t',
        'https://www.example.com@b.example/t',
        'https://www.example.com:8443/t',
        'file:///etc/passwd',
        'https://[b/t',
        '/t',
    ],
)
def test_an_address_that_is_not_https_on_a_recipes_host_is_not_built(url: str) -> None:
    on = SITE.recipe.model_copy(update={'hosts': ('www.example.com',)})
    assert tickets_reading.built('https://www.example.com/t', on) == 'https://www.example.com/t'
    with pytest.raises(tickets_reading.ElsewhereError):
        _ = tickets_reading.built(url, on)


def test_a_widget_found_in_the_page_keeps_an_address_that_is_already_its_own() -> None:
    recipe = SITE.recipe
    assert isinstance(recipe, PageRecipe)
    url = 'https://widget.weezevent.com/ticket/E1/'
    assert tickets_reading.widget(url, recipe.model_copy(update={'widget': WEEZEVENT}), Pages()) == url


@pytest.mark.parametrize(('price', 'amount'), [('Free', 0.0), ('Gratuit', 0.0), ('€81.03', None)])
def test_a_free_ticket_costs_0(price: str, amount: float | None) -> None:
    got = tickets_reading.parsed(RAW | {'price': price, 'amount': None}, {})
    assert got['amount'] == amount
    try:
        _ = Row.model_validate(got)
    except ValueError:
        assert amount is None
    else:
        assert amount is not None


def test_first_reads_count_against_the_budget(files: Path) -> None:
    _ = tickets.models_read(
        Client(ANSWER.model_dump_json(), ANSWER.model_dump_json()), FEST, entry(ROWS), [entry(ROWS)]
    )
    assert round(spend.month_usd(), 3) == round(
        spend.usd(Model.CLAUDE_OPUS_5_5, spend.Used(6000, 2000))
        + spend.usd(Model.CLAUDE_SONNET_5_5, spend.Used(6000, 2000)),
        3,
    )


# the festival of read() is one of bachata and kizomba: a pass is of one of them, or of all
@pytest.mark.parametrize(('style', 'ok'), [(Style.KIZOMBA, True), (None, True), (Style.ZOUK, False)])
def test_a_first_read_names_each_pass_style(style: Style | None, ok: bool) -> None:
    assert (tickets_store.read_problems(with_pass(read(), style=style), [entry(ROWS)]) == []) == ok


def test_a_first_read_without_a_pass_style_is_refused() -> None:
    fr: dict[str, object] = read().model_dump(mode='json')
    ps: dict[str, object] = read().passes[0].model_dump(mode='json')
    del ps['style']
    fr['passes'] = [ps]
    found = tickets_store.checked_read(json.dumps(fr))
    assert isinstance(found, list)
    assert any('style' in p for p in found)


def test_a_pass_keeps_its_style(files: Path) -> None:
    tickets_store.save_read(with_pass(read(), style=Style.KIZOMBA))
    assert {p.style for p in recorded_7().answer.passes} == {Style.KIZOMBA}


def old_read(files: Path, **change: object) -> None:
    """A first read made before the prompt changed, in tickets/reads/: to another prompt, perhaps of another shape."""
    _ = (files / 'reads' / '7.json').write_text(read_json(prompt='0' * 16, **change))


def test_a_first_read_to_another_prompt_is_made_again_whatever_its_shape(files: Path) -> None:
    old_read(files, skipped=['5'])
    old = tickets_store.first_read(7)
    assert old is not None
    assert not isinstance(old, FirstRead)
    assert (
        tickets_state.why_first_read(festival(first_read=old, log=tuple(tickets_store.log(7))), DAY)[0]
        == FirstReadState.REDO_PROMPT
    )
    current = festival(first_read=read(), log=tuple(tickets_store.log(7)))
    assert tickets_state.why_first_read(current, DAY)[0] == FirstReadState.CURRENT


def test_a_first_read_to_another_prompt_is_never_written(files: Path) -> None:
    with pytest.raises(ValueError, match='not the current'):
        tickets_store.save_read(read(prompt_='0' * 16))
    old_read(files)
    assert 'make it again' in tickets_store.record(7)[0]
    assert tickets_store.recorded(tickets_store.stored()) == tickets_store.Recorded({}, [], 1)


def described(*passes: PricedPass) -> answers.Answer[Priced]:
    provenance = Provenance(prompt='0' * 16, model=Model.CLAUDE_HAIKU_5_5, answered_at=AT, answered_by='x', inputs=None)
    return answers.Answer(Priced(event_id=7, passes=passes, rule_quotes=()), provenance, Path('prices/event-7.json'))


def card(kind: PassKind = PassKind.FULL, until: str | None = '2027-01-31') -> PricedPass:
    t = PricedTier(
        amount=90,
        currency='EUR',
        fee=None,
        alt=None,
        sale=Sale(from_=None, until=None if until is None else real_day(until), quantity=None, current=False),
        sold_out=False,
        quote='90',
    )
    return PricedPass(
        kind=kind, style=None, label_quote=None, group_size=1, days=None, includes_hotel=False, tiers=(t,)
    )


STAMPED = Stamped(prompt='0' * 16, rows_at=AT)
FIRST_READ_CASES: list[tuple[dict[str, object], FirstReadState]] = [
    ({}, FirstReadState.CURRENT),
    ({'disputed': True}, FirstReadState.CURRENT),  # a dispute settled by a current first read
    ({'description': 'New prices.'}, FirstReadState.REDO_DESCRIPTION),
    ({'end_date': dt.date(2027, 2, 8)}, FirstReadState.REDO_FESTIVAL),  # one more day: its passes may differ
    ({'start_date': dt.date(2027, 2, 4)}, FirstReadState.REDO_FESTIVAL),  # its tiers' dates take their years from it
    ({'title': 'Fest Bachata Edition'}, FirstReadState.REDO_FESTIVAL),
    ({'country': 'Austria'}, FirstReadState.REDO_FESTIVAL),
    ({'styles': (Style.KIZOMBA,)}, FirstReadState.REDO_FESTIVAL),  # a pass's style is one of the festival's
    ({'page': KnownPage('https://my.weezevent.com/y', SITE)}, FirstReadState.REDO_PAGE),  # an agent chose another
    ({'log': (entry((*ROWS, row('6', 'Fullpass Male 140€', 143.59))),)}, FirstReadState.REDO_UNREAD),
    ({'first_read': STAMPED}, FirstReadState.REDO_PROMPT),
    ({'first_read': STAMPED, 'disputed': True}, FirstReadState.DISPUTED),
    ({'first_read': None, 'described': None}, FirstReadState.AWAITS_ANSWER),
    ({'first_read': None, 'described': None, 'description': ''}, FirstReadState.NONE),  # nothing to answer
    ({'first_read': None, 'described': described(card(until=None))}, FirstReadState.NONE),
    ({'first_read': None, 'described': described(card(until=None)), 'over': True}, FirstReadState.PAST),  # unread now
    ({'first_read': STAMPED, 'over': True}, FirstReadState.REDO_PROMPT),  # made again from its logged rows
    ({'first_read': None, 'described': described(card(kind=PassKind.PARTY))}, FirstReadState.NONE),  # not the card's
    ({'first_read': None, 'described': described(card(until='2026-10-31'))}, FirstReadState.NONE),
    ({'first_read': None, 'described': described(card())}, FirstReadState.NOT_NEEDED),
    ({'first_read': None, 'described': described(card(until='2026-11-01'))}, FirstReadState.NOT_NEEDED),  # today
]


@pytest.mark.parametrize(('change', 'state'), FIRST_READ_CASES)
def test_every_first_read_state(change: dict[str, object], state: FirstReadState) -> None:
    f = dataclasses.replace(festival(first_read=read(), log=(entry(ROWS),)), **change)
    assert tickets_state.why_first_read(f, DAY)[0] == state


def test_the_first_read_states_tested_are_all_of_them() -> None:
    assert {s for _, s in FIRST_READ_CASES} == set(FirstReadState)


def events(db: Db, *ids: int) -> Db:
    """The database with the export's tables and these festivals."""
    with shaped(db).transaction() as tx:
        for i in ids:
            exports.festival(tx, i)
    return db


def no_append(event_id: int, entry_: LogEntry) -> None:
    return None


def no_status(db: Reader) -> collections.Counter[Waiting]:
    return collections.Counter()


WITHOUT_REPAIRS: tuple[tickets.Part, ...] = ('pages', 'models')


def test_a_run_for_named_festivals_reads_only_them(
    memory: Memory, files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def festivals(
        db: Reader, today: dt.date, only: int | None = None, *, every: bool = False
    ) -> list[tickets_state.Festival]:
        return (
            [] if only or every else [festival(id=i, page=KnownPage(f'https://shop.example/{i}', SITE)) for i in (7, 8)]
        )

    asked: list[str] = []

    def snapshotted(
        event_id: int, page: str, site: tickets_store.Site, browsers: Browsers, *, visible: bool | None = None
    ) -> tuple[LogEntry, None]:
        asked.append(page)
        return Failed(at=AT, page=page, recipe=site.version, status=Status.REFUSED, why='HTTP 403'), None

    monkeypatch.setattr(tickets, 'festivals', festivals)
    monkeypatch.setattr(tickets, 'status', no_status)
    monkeypatch.setattr(tickets, 'snapshotted', snapshotted)

    monkeypatch.setattr(tickets, 'append', no_append)
    tickets.cmd_run(events(memory(), 6, 7, 8), {8, 6}, None, WITHOUT_REPAIRS)  # 6 is past: nothing to read there
    assert asked == ['https://shop.example/8']
    with pytest.raises(SystemExit, match=r'^no such festival: 9$'):
        tickets.cmd_run(events(memory(), 6, 7, 8), {9})


def test_a_run_for_festivals_it_cannot_read_refuses_naming_each_and_why(memory: Memory) -> None:
    """festivals() leaves out a cancelled festival and one the site no longer lists: a run named only them would do
    nothing and pass."""
    db = shaped(memory())
    with db.transaction() as tx:
        exports.festival(tx, 7)
        exports.festival(tx, 8, cancelled=1)
        exports.festival(tx, 9, listing=Listing.GONE, unlisted_on='2026-10-01')
    with pytest.raises(SystemExit, match=r'^no such festival: 6; cancelled: 8; no longer listed: 9$'):
        tickets.cmd_run(db, {6, 7, 8, 9})


def test_a_run_reads_every_page_in_the_same_browsers(
    memory: Memory, files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Starting Chromium for each page costs seconds a page; a run starts its browsers once."""

    def festivals(
        db: Reader, today: dt.date, only: int | None = None, *, every: bool = False
    ) -> list[tickets_state.Festival]:
        return [] if every else [festival(id=i, page=KnownPage(f'https://shop.example/{i}', SITE)) for i in (7, 8)]

    used: list[Browsers] = []

    def snapshotted(
        event_id: int, page: str, site: tickets_store.Site, browsers: Browsers, *, visible: bool | None = None
    ) -> tuple[LogEntry, None]:
        used.append(browsers)
        return Failed(at=AT, page=page, recipe=site.version, status=Status.REFUSED, why='HTTP 403'), None

    monkeypatch.setattr(tickets, 'festivals', festivals)
    monkeypatch.setattr(tickets, 'status', no_status)
    monkeypatch.setattr(tickets, 'snapshotted', snapshotted)
    monkeypatch.setattr(tickets, 'append', no_append)
    tickets.cmd_run(events(memory(), 7, 8), None, None, WITHOUT_REPAIRS)
    assert len(used) == 2
    assert used[0] is used[1]


def test_a_page_read_stays_where_a_run_says_and_the_read_is_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read writes what it always did, in a folder that stays instead of one that goes; it does nothing more."""
    folders: list[Path] = []

    def attempt(page: str, site: tickets_store.Site, source: tickets_reading.Live, *, visible: bool | None) -> Read:
        assert source.archive is not None
        _ = source.archive.html.write_text('<p>x</p>')
        folders.append(source.archive.folder)
        return entry(ROWS)

    monkeypatch.setattr(tickets_reading, 'attempt', attempt)
    gone = tickets_reading.snapshotted(7, PAGE, SITE, Browsers())
    stays = tickets_reading.snapshotted(7, PAGE, SITE, Browsers(pages_in=tmp_path / 'pages'))
    assert gone == stays == (entry(ROWS), None)
    assert not folders[0].exists()
    assert folders[1] == tmp_path / 'pages' / '7'
    assert (folders[1] / 'page.html').exists()


def overloaded(asked: list[int]) -> Callable[[object, tickets_state.Festival, Read, object], Declined]:
    """tickets.models_read, the models too busy to read: each festival asked about goes in asked."""

    def models_read(client: object, f: tickets_state.Festival, entry: Read, log: object) -> Declined:
        asked.append(f.id)
        return Declined(CallCause.TRANSIENT, 'overloaded')

    return models_read


@pytest.mark.parametrize(('part', 'reads', 'asks'), [('pages', 1, 0), ('models', 0, 1)])
def test_a_runs_page_reads_and_its_first_reads_are_made_apart(
    part: tickets.Part, reads: int, asks: int, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Action reads the pages in a job without the key, and asks the models in one without a browser, from the
    rows read that day."""
    import anthropic

    read_today = entry(ROWS)
    f = festival(page=KnownPage(PAGE, SITE), log=(read_today,) if part == 'models' else ())
    read: list[str] = []
    asked: list[int] = []

    def snapshotted(
        event_id: int, page: str, site: tickets_store.Site, browsers: Browsers, *, visible: bool | None = None
    ) -> tuple[LogEntry, None]:
        read.append(page)
        return read_today, None

    monkeypatch.setattr(tickets, 'snapshotted', snapshotted)
    monkeypatch.setattr(tickets, 'append', no_append)
    monkeypatch.setattr(tickets, 'models_read', overloaded(asked))
    monkeypatch.setattr(anthropic, 'Anthropic', object)
    tickets.Run(memory(), read_today.at.date(), Browsers(), parts=(part,)).first_reads(f)
    assert (len(read), len(asked)) == (reads, asks)


@pytest.mark.parametrize(('limit', 'asks'), [(None, [7, 8, 9]), (2, [7, 8]), (1, [7])])
def test_a_run_has_the_models_read_as_many_festivals_as_its_limit(
    limit: int | None, asks: list[int], memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic

    read_today = entry(ROWS)
    asked: list[int] = []
    monkeypatch.setattr(tickets, 'models_read', overloaded(asked))
    monkeypatch.setattr(anthropic, 'Anthropic', object)
    run = tickets.Run(memory(), read_today.at.date(), Browsers(), limit, parts=('models',))
    for i in (7, 8, 9):
        run.first_reads(festival(id=i, page=KnownPage(PAGE, SITE), log=(read_today,)))
    assert asked == asks


def test_a_past_festivals_first_read_for_an_older_prompt_is_made_again_from_its_logged_rows(
    memory: Memory, files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic

    old_read(files)
    past = dataclasses.replace(
        FEST,
        over=True,
        first_read=tickets_store.first_read(7),
        log=tuple(tickets_store.log(7)),
        need=FirstReadState.REDO_PROMPT,
    )

    def festivals(
        db: Reader, today: dt.date, only: int | None = None, *, every: bool = False
    ) -> list[tickets_state.Festival]:
        return [past] if every else []

    monkeypatch.setattr(tickets, 'festivals', festivals)
    monkeypatch.setattr(tickets, 'status', no_status)
    monkeypatch.setattr(tickets, 'snapshotted', no_request)
    monkeypatch.setattr(anthropic, 'Anthropic', lambda: Client(ANSWER.model_dump_json(), ANSWER.model_dump_json()))
    tickets.cmd_run(events(memory(), 7), None, None, WITHOUT_REPAIRS)
    made = tickets_store.first_read(7)
    assert isinstance(made, FirstRead)
    assert made.prompt == prompt.current('first_read').hash


def test_passes_alike_in_every_field_load_back_as_the_passes_they_are(
    files: Path,
) -> None:
    one = read().passes[0]
    tickets_store.save_read(read(passes=[one.model_copy(update={'tiers': (t,)}) for t in one.tiers]))
    assert tickets_store.record(7) == []
    loaded = load_extract.page_prices({7})[0][7].answer

    def priced(amount: float, name: str, *, sold_out: bool) -> PricedPass:
        sale = Sale(from_=None, until=None, quantity=None, current=False)
        t = PricedTier(
            amount=amount, currency='EUR', fee=None, alt=None, sale=sale, sold_out=sold_out, quote=f'{name} €{amount}'
        )
        return PricedPass(
            kind=PassKind.FULL, style=None, label_quote='Fullpass', group_size=1, days=None, includes_hotel=False,
            tiers=(t,),
        )  # fmt: skip

    assert loaded == Priced(
        event_id=7,
        passes=(
            priced(102.56, 'Fullpass Male 100€', sold_out=True),
            priced(123.08, 'Fullpass Male 120€', sold_out=False),
        ),
        rule_quotes=(),
    )


@pytest.mark.parametrize(
    ('styles', 'style', 'ok'),
    [
        ([Style.BACHATA, Style.KIZOMBA], Style.KIZOMBA, True),
        ([Style.BACHATA, Style.KIZOMBA], None, True),
        ([Style.KIZOMBA], Style.KIZOMBA, False),  # a kizomba-only festival: its passes have no style
        ([Style.BACHATA, Style.KIZOMBA], Style.ZOUK, False),  # not one of the festival's
        ([], Style.KIZOMBA, False),
    ],
)
def test_a_pass_has_a_style_only_at_a_festival_of_several_and_one_of_them(
    styles: list[Style],
    style: Style | None,
    ok: bool,
) -> None:
    fr = with_pass(read(styles=styles), style=style)
    assert (tickets_store.read_problems(fr, [entry(ROWS)]) == []) == ok


@pytest.mark.parametrize(
    ('name', 'reason', 'ok'),
    [
        ('Shuttle from the airport', SkipReason.EXCURSION, True),
        ('Bootcamp GENKIZ - Female', SkipReason.CLASS, False),
        ('BOOTCAMP Kizomba musicality advanced payment', SkipReason.DEPOSIT, True),
        ('BE PRESENT Bootcamp - Standard Ticket', SkipReason.DEPOSIT, False),
        ('Bootcamp deposit - advance payment', SkipReason.DEPOSIT, True),
    ],
)
def test_a_bootcamp_is_skipped_only_as_a_deposit_its_name_calls_one(name: str, reason: SkipReason, ok: bool) -> None:
    rows = changed(ROWS, 4, name=name)
    assert (tickets_store.read_problems(read(skipped=(('5', reason),)), [entry(rows)]) == []) == ok


@pytest.mark.parametrize('skip', [{'key': '5'}, {'key': '5', 'reason': 'other'}, '5'])
def test_a_skip_has_a_reason_of_the_table(skip: object) -> None:
    found = tickets_store.checked_read(read_json(skipped=[skip]))
    assert isinstance(found, list)
    assert any(p.startswith('schema: skipped/0') for p in found)


def test_two_reads_agree_whatever_reason_a_kept_skip_has() -> None:
    assert tickets.meaning(read()) == tickets.meaning(read(skipped=(('5', SkipReason.FOOD_DRINK),)))


def test_a_festivals_styles_are_its_genres_styles(memory: Memory) -> None:
    db = events(memory(), 1, 2)
    with db.transaction() as tx:
        tx.insert(
            'event_genres',
            (
                {'event_id': e, 'genre': g, 'source': 'site_tag'}
                for e, g in [(1, 'urbankiz'), (1, 'semba'), (2, 'kizomba'), (2, 'zouk'), (2, 'kompa')]
            ),
        )
    assert prices.styles(db)[1] == [Style.KIZOMBA]
    assert prices.styles(db)[2] == [Style.KIZOMBA, Style.OTHER, Style.ZOUK]


@pytest.mark.parametrize(
    ('field', 'ok'),
    [
        ({'css': 'td', 'attr': None, 'match': '([Ss]old [Oo]ut)'}, True),
        ({'css': 'td', 'attr': None, 'match': '(?i)(sold out)'}, False),  # JavaScript has no inline flags
        ({'css': 'h3, span', 'attr': None, 'match': None, 'all': True, 'up': 'li'}, True),
        ({'css': 'h3, span', 'attr': None, 'match': '(\\d+)', 'all': True}, False),
        ({'css': 'h3', 'attr': None, 'match': None, 'page': True, 'up': 'li'}, False),
    ],
)
def test_a_recipe_field_is_one_the_page_can_run(field: dict[str, Json], ok: bool) -> None:
    recipe = jsons.read(exports.RECIPES / 'tickera.json')
    fields = jsons.at(recipe, 'fields')
    assert isinstance(fields, dict)
    fields['sold_out'] = field
    try:
        _ = RECIPE.validate_json(json.dumps(recipe))
    except ValueError:
        assert not ok
    else:
        assert ok


def test_a_festival_with_three_problems_is_left_out_like_any_other(files: Path) -> None:
    fr = read(
        skipped=(('5', SkipReason.EXCURSION), ('8', SkipReason.CLASS), ('9', SkipReason.CLASS)),
        rule_quotes=['not in the description'],
    )
    assert len(tickets_store.read_problems(fr, tickets_store.log(7))) == 3
    tickets_store.save_read(fr)
    found = tickets_store.recorded(tickets_store.stored())
    assert len(found.problems) == 3
    assert found.written == {}


@pytest.mark.parametrize(
    ('urls', 'page'),
    [
        (['https://fest.example/', 'https://fest.example/tickets'], None),  # its own site: a guess, not a page
        (['https://fest.example/', PAGE], PAGE),  # a shop a recipe reads
        ([f'https://{HELD.host}/x'], f'https://{HELD.host}/x'),  # a shop no recipe can read
        (['https://my.weezevent.com/x…'], None),  # cut short
    ],
)
def test_a_ticket_page_is_known_only_on_a_ticket_shop(urls: list[str], page: str | None) -> None:
    assert tickets_state.known_page(None, [], None, urls, tickets_state.shop_hosts(tickets_store.sites())) == page


def test_a_page_an_agent_found_or_a_first_read_is_known_whatever_its_site(files: Path) -> None:
    shops = tickets_state.shop_hosts(tickets_store.sites())
    assert (
        tickets_state.known_page(None, [], sold(Sales.SHOP, 'https://fest.example/t'), [], shops)
        == 'https://fest.example/t'
    )
    assert tickets_state.known_page(None, [], sold(Sales.OFFLINE), [PAGE], shops) is None
    assert tickets_state.known_page(read(), tickets_store.log(7), None, [], shops) == PAGE
    chosen = sold(Sales.SHOP, 'https://my.weezevent.com/y')  # with read --url, after the first read
    assert tickets_state.known_page(read(), tickets_store.log(7), chosen, [], shops) == 'https://my.weezevent.com/y'


def test_a_festival_with_links_to_no_shop_waits_for_its_page_and_has_no_page_to_link() -> None:
    f = festival(links=('https://fest.example/',))
    assert tickets_state.waiting(f) == Waiting.PAGE
    assert prices.price_state([], None, None, shows=None) == Price.NOT_LOOKED


def test_a_dispute_to_another_prompt_is_none(files: Path) -> None:
    """A prompt changed since the models disagreed: their reads are made again, as any first read to another prompt
    is."""
    (files / 'disputed').mkdir()
    disputed: dict[str, object] = {'rows_at': AT.isoformat(), 'prompt': prompt.current('first_read').hash, 'reads': {}}
    _ = (files / 'disputed' / '7.json').write_text(json.dumps(disputed))
    assert tickets_state.disputed() == {7}
    _ = (files / 'disputed' / '7.json').write_text(json.dumps(disputed | {'prompt': '0' * 16}))
    assert tickets_state.disputed() == set()


def test_a_dispute_is_settled_by_a_first_read_of_rows_as_new(files: Path) -> None:
    (files / 'disputed').mkdir()
    _ = (files / 'disputed' / '7.json').write_text(json.dumps({'rows_at': AT.isoformat(), 'reads': {}}))
    tickets_store.settle_dispute(7, read(rows_at=dt.datetime(2026, 9, 1, tzinfo=dt.UTC)))
    assert (files / 'disputed' / '7.json').exists()  # older rows settle nothing
    tickets_store.settle_dispute(7, read())
    assert not (files / 'disputed' / '7.json').exists()


def test_a_recorded_draft_archives_its_prompt_and_leaves_no_prompt_file(files: Path) -> None:
    p = prompt.current('first_read')
    (data(prompt.ASKED) / f'{p.hash}.md').unlink(missing_ok=True)
    draft_file(files, read())
    _ = (files / 'drafts' / '7.prompt.md').write_text(p.text)
    assert not (data(prompt.ASKED) / f'{p.hash}.md').exists()  # a draft names no archived prompt yet
    assert tickets_store.record(7) == []
    assert (data(prompt.ASKED) / f'{p.hash}.md').read_text(encoding='utf-8') == p.text
    assert not (files / 'drafts' / '7.prompt.md').exists()


def test_a_url_given_to_read_is_a_full_address(memory: Memory) -> None:
    with pytest.raises(SystemExit, match='not a full address'):
        tickets.cmd_read(memory(), 7, 'https://my.weezevent.com/x…')


def test_a_second_price_is_one_value_in_the_answer(files: Path) -> None:
    rows = changed(
        changed(ROWS, 2, alt_amount=3050.0, alt_currency='CZK', alt_price='3 050 CZK'),
        3,
        alt_amount=3050.0,
        alt_currency='CZK',
        alt_price='3 050 CZK',
    )
    alts = [t.alt for t in tiers_of(tickets_store.build(read(), entry(rows))[0])]
    assert [a and (a.amount, a.currency) for a in alts] == [None, (3050.0, 'CZK')]
    tickets_store.append(7, entry(rows, at=LATER))
    assert [t.alt for t in recorded_7().tiers] == alts


def test_a_first_reads_prompt_is_a_hash_as_long_as_the_prompts() -> None:
    assert isinstance(tickets_store.checked_read(read_json()), FirstRead)
    assert isinstance(tickets_store.checked_read(read_json(prompt='0' * (prompt.records.DIGITS + 1))), list)


def test_a_fee_the_site_shows_apart_is_in_the_quote_its_amount_is_checked_against() -> None:
    rows = [row('1', 'Fullpass', 92.25, price='90,00 €', fee=2.25)]
    answer_, _, found = tickets_store.build(one_tier(rows), entry(rows))
    assert found == []
    assert tiers_of(answer_)[0].quote == 'Fullpass 90,00 € + 2.25 fee'
    shown = row('1', 'Fullpass', 120.0, price='€119.00 + €1.00 fee.', fee=1.0)
    assert tickets_store.line(shown) == 'Fullpass €119.00 + €1.00 fee.'


def one_pass(*names: str, kind: PassKind = PassKind.FULL, days: int | None = None) -> tuple[FirstRead, tuple[Row, ...]]:
    """A first read of one pass over tickets with these names, one tier each, and the rows it was read from."""
    rows = tuple(row(str(n), name, 90.0 + n) for n, name in enumerate(names, 1))
    tiers = [tier(r.key) for r in rows]
    fr = read(passes=[pass_(*tiers, kind=kind, label=None, days=days, hotel=kind == PassKind.PACKAGE)], skipped=())
    return fr, rows


@pytest.mark.parametrize(
    ('names', 'kind', 'days', 'wrong'),
    [
        (['Double room - 3 nights + 2 Full Pass'], PassKind.PACKAGE, None, 'covers 3 days'),
        (['Full Pass con habitación durante 2 noches'], PassKind.PACKAGE, 3, 'covers 2 days'),
        (['Friday Pass', 'Sunday Pass'], PassKind.DAY, 1, 'different weekdays'),
        (['Full pass - Salsa leader', 'Full pass - Bachata leader'], PassKind.FULL, None, 'different dance styles'),
        (['Early Bird Fullpass', 'KIZOMBA Fullpass'], PassKind.FULL, None, 'different dance styles'),
        (['FULL PASS + DÎNER DU 31 DECEMBRE'], PassKind.FULL, None, 'sold with a meal'),
    ],
)
def test_a_first_read_follows_what_its_tickets_names_say(
    names: list[str], kind: PassKind, days: int | None, wrong: str
) -> None:
    fr, rows = one_pass(*names, kind=kind, days=days)
    assert any(wrong in p for p in tickets_store.read_problems(fr, [entry(rows)]))


@pytest.mark.parametrize(
    ('names', 'kind', 'days'),
    [
        (['Double room - 3 nights + 2 Full Pass'], PassKind.PACKAGE, 3),
        (['Friday Pass Lady', 'Friday Pass Man'], PassKind.DAY, 1),
        (['Kizomba Fullpass Lady', 'Kizomba Fullpass Man'], PassKind.FULL, None),
        (['FULL PASS + DÎNER DU 31 DECEMBRE'], PassKind.PACKAGE, None),
    ],
)
def test_a_first_read_that_follows_its_tickets_names_passes(names: list[str], kind: PassKind, days: int | None) -> None:
    fr, rows = one_pass(*names, kind=kind, days=days)
    assert tickets_store.rules_problems(fr, {r.key: r for r in rows}) == []


type Command = Callable[..., str]


@pytest.fixture
def command(
    files: Path, memory: Memory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Command:
    """A ticket command as its command line runs it, on a festival with one read logged; what it prints."""
    fest = festival(page=KnownPage(PAGE, None), log=(entry(ROWS),))

    def festivals(
        db: Reader, today: dt.date, only: int | None = None, *, every: bool = False
    ) -> list[tickets_state.Festival]:
        assert only in {None, fest.id}  # the one festival there is, or all of them
        return [fest]

    monkeypatch.setattr(tickets, 'festivals', festivals)
    monkeypatch.setattr(tickets_state, 'festivals', festivals)  # what status() reads
    monkeypatch.setattr(tickets, 'src_db', lambda: contextlib.nullcontext(memory()))

    def run(*args: object) -> str:
        monkeypatch.setattr('sys.argv', ['tickets', *map(str, args)])
        _ = capsys.readouterr()
        tickets.main()
        return capsys.readouterr().out

    return run


def test_a_first_read_is_drafted_checked_and_recorded_by_its_commands(files: Path, command: Command) -> None:
    assert command('check', 7).startswith('7: passes; ')  # the first read recorded before
    assert 'Fill passes, skipped and rule_quotes' in command('draft', 7)
    assert (files / 'drafts' / '7.prompt.md').read_text().startswith(prompt.current('first_read').text)
    with pytest.raises(SystemExit, match='exists; delete it'):
        _ = command('draft', 7)
    with pytest.raises(SystemExit, match='passes'):
        _ = command('check', 7)  # the draft as made has no pass yet
    draft_file(files, read())
    assert command('check', 7).startswith('7: passes; ')
    assert command('record', 7).startswith('7: 2 prices recorded, read 2026-10-01\nThen: mise run load')
    assert not (files / 'drafts' / '7.json').exists()


def test_a_page_read_with_its_url_is_the_known_page_from_then_on(command: Command, memory: Memory) -> None:
    FoundRow.write([])
    with pytest.raises(SystemExit, match=r'no recipe for fest\.example'):
        tickets.cmd_read(memory(), 7, 'https://fest.example/t')  # as read 7 --url does, without its display
    assert [(r.state, r.page) for r in FoundRow.read()] == [(Sales.SHOP, 'https://fest.example/t')]


def test_a_draft_that_says_another_description_than_the_festivals_is_refused(files: Path, command: Command) -> None:
    """A draft's quotes are checked against the description it carries, so it carries the festival's own."""
    draft_file(files, read(description='Full pass 10€, a price nobody gave.'))
    with pytest.raises(SystemExit, match='description: the draft says'):
        _ = command('record', 7)
    assert (files / 'drafts' / '7.json').exists()


def test_todo_lists_what_a_festival_needs_and_what_all_wait_for(command: Command) -> None:
    out = command('todo')
    assert out.startswith('7  2027-02-05  Fest\n')
    assert 'first read needed, none: ' in out
    assert f'      {PAGE}\n' in out
    assert '\nwaits for: 1 ' in out


def test_changes_name_what_a_read_found_new_or_different(command: Command) -> None:
    assert command('changes', 7) == ''  # one read: nothing to compare yet
    tickets_store.append(7, entry(changed(ROWS, 2, amount=130.0, price='€130.00'), at=stamp(2)))
    assert command('changes', 7) == command('changes')
    assert '7  2026-10-02  ' in command('changes', 7)
    assert command('changes', 0) == ''  # festival 0's, which has no log: not every festival's


@pytest.mark.parametrize(
    ('name', 'styles'),
    [
        ('Kompas night pass', {Style.OTHER}),
        ('Douceur & Kizomba weekend', {Style.KIZOMBA}),
        ('Reggaetón party', {Style.OTHER}),
        ('Urban Kiz full pass', {Style.KIZOMBA}),
        ('Full pass', set[Style]()),
    ],
)
def test_a_tickets_name_names_the_styles_of_the_genres_it_names(name: str, styles: set[Style]) -> None:
    """The words of a dance style are its genres' (pipeline/states.py), every genre a title can name included."""
    assert tickets_store.named(tickets_store.STYLE_WORDS, name) == styles


def test_the_festivals_to_come_are_the_listed_ones_not_over(memory: Memory, files: Path) -> None:
    """A run reads the festivals still to come: neither one over nor one the site no longer lists."""
    FoundRow.write([])
    db = shaped(memory())
    with db.transaction() as tx:
        exports.festival(tx, 1, end_date='2099-01-02')
        exports.festival(tx, 2, start_date='2020-01-01', end_date='2020-01-02')  # over
        exports.festival(tx, 3, end_date='2099-01-02', listing='gone', unlisted_on='2026-01-01')
    assert [f.id for f in tickets_state.festivals(db, dt.date(2026, 10, 1))] == [1]


def test_a_page_is_read_in_the_full_chromium_headless_or_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patchright's full Chromium, which its install puts without the headless shell (the workflows' --no-shell): a
    headless launch without the chromium channel runs the shell, another build. A path given is run as it is."""
    import patchright.sync_api

    launched: list[dict[str, object]] = []
    ended: list[str] = []

    class Launched:
        def close(self) -> None:
            ended.append('browser')

    class Chromium:
        def launch(self, **options: object) -> Launched:
            launched.append(options)
            return Launched()

    class Driver:
        chromium = Chromium()

        def start(self) -> 'Driver':
            ended.clear()
            return self

        def stop(self) -> None:
            ended.append('driver')

    monkeypatch.setattr(patchright.sync_api, 'sync_playwright', Driver)
    monkeypatch.setattr('pipeline.read_page.chromium', lambda: None)
    with Browsers() as browsers:
        _ = browsers.get(visible=False)
        _ = browsers.get(visible=True)
    assert ended == ['browser', 'browser', 'driver']
    with Browsers('/usr/bin/chrome') as browsers:
        _ = browsers.get(visible=False)
        _ = browsers.get(visible=False, offline=True)
    assert launched == [
        {'executable_path': None, 'channel': 'chromium', 'headless': True, 'args': None},
        {'executable_path': None, 'channel': 'chromium', 'headless': False, 'args': None},
        {'executable_path': '/usr/bin/chrome', 'channel': 'chromium', 'headless': True, 'args': None},
        {'executable_path': '/usr/bin/chrome', 'channel': 'chromium', 'headless': True, 'args': [*read_page.OFFLINE]},
    ]
