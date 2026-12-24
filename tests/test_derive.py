"""The measurement of the recipes code can derive (pipeline/derive.py): what it holds a derived recipe to, what a page
that hangs, fails or derives wrongly costs the run that read it, what the admin reads, and the workflow that runs it.
What is derived in a page is tests/site/derive.browser.test.ts's."""

import contextlib
import datetime as dt
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from pipeline import bounded, data, derive
from pipeline.derive import Clock, Left, Match, Own, differs
from pipeline.enums import Derived, LayoutFault, Status
from pipeline.read_page import Archive, Browsers
from pipeline.records import (
    DerivedRow,
    DuplicateKey,
    Failed,
    Fault,
    LogEntry,
    NoRows,
    NotANumber,
    PageRecipe,
    Read,
    Row,
    RowRefused,
    dumped_recipe,
)
from pipeline.tickets_store import Site, append
from tests import exports
from tests.fakes import AT
from tests.test_tickets_handed import EVENTS, job, minutes, steps

PAGE = 'https://my.weezevent.com/x'
SITE = exports.site('weezevent')
API = exports.site('goandance')


def ticket(key: str, name: str, amount: float, *, fee: float | None = None, sold_out: bool = False) -> Row:
    return Row(
        key=key,
        name=name,
        price=f'{amount} €',
        amount=amount,
        currency='EUR',
        fee=fee,
        alt_price=None,
        alt_amount=None,
        alt_currency=None,
        sold_out=sold_out,
    )


FULL, PARTY = ticket('1', 'Full pass', 90), ticket('2', 'Party pass', 42, fee=2)


def read(*rows: Row, at: dt.datetime = AT, site: Site = SITE) -> Read:
    status = Status.READ if rows else Status.EMPTY
    return Read(at=at, page=PAGE, recipe=site.version, url=PAGE, http=200, status=status, rows=rows)


def broken(*faults: Fault) -> Failed:
    return Failed(at=AT, page=PAGE, recipe=SITE.version, status=Status.LAYOUT_BROKEN, why='x', faults=faults)


@pytest.mark.parametrize(
    ('entry', 'fields'),
    [
        (read(FULL, PARTY), ()),
        (read(FULL.model_copy(update={'name': 'FULL  PASS', 'price': '€90'}), PARTY), ()),  # a style's capitals
        (read(FULL, PARTY.model_copy(update={'key': 'x', 'amount': 40.0, 'fee': None})), ('key', 'amount', 'fee')),
        (read(FULL, PARTY.model_copy(update={'sold_out': True})), ('sold_out',)),
        (read(FULL), None),
        (read(), None),
        (broken(NoRows(fault=LayoutFault.NO_ROWS)), None),
        (
            broken(RowRefused(fault=LayoutFault.ROW_REFUSED, row=0, name=None, fields=('price', 'amount'))),
            ('price', 'amount'),
        ),
        (
            broken(
                NotANumber(fault=LayoutFault.NOT_A_NUMBER, row=0, name=None, field='fee', shown='a'),
                DuplicateKey(fault=LayoutFault.DUPLICATE_KEY, key='1'),
                DuplicateKey(fault=LayoutFault.DUPLICATE_KEY, key='2'),
            ),
            ('fee', 'key'),
        ),
    ],
)
def test_a_recipe_is_held_to_the_tickets_logged(entry: LogEntry, fields: derive.Fields | None) -> None:
    assert differs(entry, read(FULL, PARTY)) == fields


def test_a_ticket_is_told_as_a_statement_of_its_page_would() -> None:
    gone = PARTY.model_copy(update={'sold_out': True})
    told = derive.stated(gone, 'Party pass 40 € + 2 € AGOTADO', None)
    assert told == {
        'name': 'Party pass',
        'base': 40.0,
        'fee': 2.0,
        'marks': ['EUR', '€', 'euro', 'euros'],
        'sold_out': 'AGOTADO',
        'second': False,
        'key': None,
    }
    silent = derive.stated(gone, 'Party pass 40 €', '2')  # by a class alone, which no statement can quote
    assert isinstance(silent, dict)
    assert (silent['sold_out'], silent['key']) == (True, '2')


# ---- a page's work, in a page made up: rows.js gives what is said to be shown, derive.js the recipe said


type Raw = dict[str, str | None]
RAW: Raw = dict.fromkeys(Row.model_fields) | {
    'key': '1',
    'name': 'Full pass',
    'price': '90 €',
    'amount': '90',
    'currency': '€',
    '': '',
}
MADE: dict[str, object] = {
    'found': 'row',
    'missing': [],
    'row': 'li',
    'fields': cast('dict[str, object]', SITE.recipe.model_dump(mode='json'))['fields'],
}


@dataclass
class Shown:
    """A page in which the site's own recipe reads own, any other reads other, and code derives got."""

    own: Raw
    got: object
    other: Raw

    def evaluate(self, script: str, given: object) -> object:
        if script == derive.DERIVE_JS:
            return self.got
        assert isinstance(given, list)
        assert isinstance(SITE.recipe, PageRecipe)
        return [self.own if given[0] == SITE.recipe.row else self.other]


@pytest.fixture
def shows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Shown], Left]:
    def opened(page: Shown) -> Left:
        def copied(_left: Left, _browsers: Browsers) -> contextlib.nullcontext[Shown]:
            return contextlib.nullcontext(page)

        monkeypatch.setattr(derive, 'copied', copied)
        return Left(7, tmp_path, read(FULL), {'full pass': '1'}, dumped_recipe(SITE.recipe))

    return opened


@pytest.mark.parametrize(
    ('page', 'own'),
    [
        (Shown(RAW, MADE, RAW), Own(Derived.SAME, (), Derived.SAME)),
        (Shown(RAW, MADE, RAW | {'key': 'x'}), Own(Derived.OTHER_ID, (), Derived.OTHER_ID)),
        (Shown(RAW, MADE, RAW | {'amount': '9'}), Own(Derived.FIELD_MISSING, ('amount',), Derived.FIELD_MISSING)),
        (Shown(RAW, MADE | {'missing': ['fee']}, RAW), Own(Derived.FIELD_MISSING, ('fee',), Derived.FIELD_MISSING)),
        (Shown(RAW, {'found': 'no_rows'}, RAW), Own(Derived.NO_ROWS, (), Derived.NO_ROWS)),
        (Shown(RAW | {'amount': '9'}, MADE, RAW), Own(Derived.COPY_DIFFERS)),
    ],
)
def test_a_recipe_derived_is_right_only_when_it_reads_the_tickets_logged(
    page: Shown, own: Own, shows: Callable[[Shown], Left]
) -> None:
    got = derive.own(shows(page))
    assert got._replace(recipe=None) == own
    assert (got.recipe is not None) == (own.outcome in derive.RIGHT)


def test_no_page_of_an_api_is_opened(tmp_path: Path) -> None:
    left = Left(9, tmp_path, read(FULL, site=API), {}, dumped_recipe(API.recipe))
    assert derive.own(left) == Own(Derived.NO_BROWSER)


@pytest.mark.parametrize(
    ('other', 'same', 'other_id'),
    [
        (RAW, 'right', 'right'),
        (RAW | {'key': 'x'}, 'wrong', 'right'),
        (RAW | {'amount': '9'}, 'wrong', 'wrong'),
        (RAW | {'': 'Sold out'}, 'but_sold_out', 'but_sold_out'),
    ],
)
def test_how_a_recipe_of_another_page_reads_this_one(
    other: Raw, same: Match, other_id: Match, shows: Callable[[Shown], Left]
) -> None:
    left = shows(Shown(RAW, None, other | {'sold_out': other[''] or None}))
    text = dumped_recipe(SITE.recipe.model_copy(update={'row': 'li'}))
    assert derive.matches(left, [(Derived.SAME, text), (Derived.OTHER_ID, text)]) == [same, other_id]


# ---- a run's pages


def leave(folder: Path, event_id: int, *entries: LogEntry, html: bool = True) -> None:
    """A festival's reads, and its page as the last of them left it."""
    for e in entries:
        append(event_id, e)
    kept = Archive(folder / str(event_id))
    kept.folder.mkdir(parents=True)
    if html:
        _ = kept.html.write_text('<p>x</p>')


@pytest.fixture
def pages(tmp_path: Path) -> Path:
    """Four pages a run left: three of one site, which code derives from, and one read through an API."""
    exports.recipes()
    folder = tmp_path / 'pages'
    earlier = AT - dt.timedelta(days=30)
    leave(folder, 7, read(FULL, PARTY, PARTY.model_copy(update={'key': '3'}), at=earlier), read(FULL, PARTY))
    leave(folder, 8, read(FULL))
    leave(folder, 11, read(PARTY))
    leave(folder, 9, read(FULL, site=API), html=False)
    return folder


def test_the_pages_measured_are_those_whose_read_gave_tickets(pages: Path) -> None:
    leave(pages, 20, read(FULL, at=AT - dt.timedelta(days=30)), broken())
    leave(pages, 21, read())
    leave(pages, 22, read(FULL), html=False)  # its browser would not start: the read logged is an earlier run's
    leave(pages, 23, read(FULL).model_copy(update={'recipe': 'weezevent@00000000'}))
    left = derive.left_in(pages)
    assert [p.event_id for p in left] == [7, 8, 9, 11]
    assert left[0].ids == {'full pass': '1'}  # of the earlier read, where one ticket has the name
    assert left[1].ids == {}


def derives(left: Left) -> Own:
    return {
        7: Own(Derived.SAME, (), Derived.OTHER_ID, dumped_recipe(SITE.recipe)),
        8: Own(Derived.FIELD_MISSING, ('fee',), Derived.FIELD_MISSING),
        9: Own(Derived.NO_BROWSER),
        11: Own(Derived.OTHER_ID, (), Derived.OTHER_ID, dumped_recipe(SITE.recipe)),
    }[left.event_id]


def reads(left: Left, recipes: tuple[tuple[Derived, str], ...]) -> list[Match]:
    return ['but_sold_out' if left.event_id == 8 else 'right' for _ in recipes]


def hangs(left: Left) -> Own:
    if left.event_id == 8:
        time.sleep(600)
    return derives(left)


def crashes(left: Left) -> Own:
    if left.event_id == 8:
        sys.exit(3)
    return derives(left)


def fails(left: Left) -> Own:
    if left.event_id == 8:
        raise ValueError('a page of another shape')
    return derives(left)


def started_for(monkeypatch: pytest.MonkeyPatch, apart: Callable[[object, object], bool]) -> None:
    """A page's work in a process of its own only where apart says so, of its function and its page, and in the test's
    elsewhere: starting one takes seconds, more on a busy runner."""
    run = bounded.run

    def bounded_run(fn: Callable[..., object], *args: object, seconds: int) -> object:
        return run(fn, *args, seconds=seconds) if apart(fn, args[0]) else fn(*args)

    monkeypatch.setattr(bounded, 'run', bounded_run)


def test_a_sites_pages_are_each_read_by_the_recipes_of_the_others(pages: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started_for(monkeypatch, lambda fn, _: fn is reads)
    monkeypatch.setattr(derive, 'own', derives)
    monkeypatch.setattr(derive, 'matches', reads)
    rows = {r.event_id: r for r in derive.measure(pages)}
    assert DerivedRow.read() == [*rows.values()]
    assert [*rows] == [9, 7, 8, 11]
    assert [(r.others, r.right, r.but_sold_out) for r in rows.values()] == [(0, 0, 0), (2, 1, 1), (0, 0, 0), (2, 1, 1)]
    assert rows[8].fields == ('fee',)
    assert (rows[7].site, rows[7].tickets, rows[7].no_ids) == ('weezevent', 2, Derived.OTHER_ID)


@pytest.mark.parametrize(
    ('wrong', 'outcome'), [(hangs, Derived.OUT_OF_TIME), (crashes, Derived.FAILED), (fails, Derived.FAILED)]
)
def test_a_page_that_hangs_or_fails_is_an_outcome_and_the_reads_stay_as_logged(
    wrong: object, outcome: Derived, pages: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The measure ends as if nothing had happened: its command passes, the other pages are measured, and no file but
    its own is written."""
    monkeypatch.setattr(derive, 'own', wrong)
    monkeypatch.setattr(derive, 'matches', reads)
    # what crashes or fails has the time to start on a busy runner, which the test's own 30 s bound
    monkeypatch.setattr(derive, 'PAGE_S', 6 if outcome == Derived.OUT_OF_TIME else 25)
    started_for(monkeypatch, lambda _, left: isinstance(left, Left) and left.event_id == 8)
    before = {p: p.read_bytes() for p in data('').rglob('*') if p.is_file()}
    monkeypatch.setattr(sys, 'argv', ['derive', 'measure', str(pages)])
    derive.main()
    got = {r.event_id: r.outcome for r in DerivedRow.read()}
    assert got == {9: Derived.NO_BROWSER, 7: Derived.SAME, 8: outcome, 11: Derived.OTHER_ID}
    after = {p: p.read_bytes() for p in data('').rglob('*') if p.is_file()}
    assert {p for p in after if after[p] != before.get(p)} == {DerivedRow.path()}
    assert '8: ' in capfd.readouterr().err


def test_a_run_out_of_time_starts_no_page_more(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*_: object, **__: object) -> None:
        raise AssertionError('started')

    monkeypatch.setattr(bounded, 'run', never)
    assert Clock(started=time.monotonic() - derive.RUN_S).run(7, never) == Derived.OUT_OF_TIME


# ---- what the admin reads


def row(site: str, event_id: int, outcome: Derived = Derived.SAME, **more: object) -> DerivedRow:
    base = {
        'site': site,
        'event_id': event_id,
        'date': AT.date(),
        'recipe': f'{site}@0123abcd',
        'tickets': 2,
        'outcome': outcome,
        'fields': (),
        'no_ids': Derived.SAME,
        'others': 0,
        'right': 0,
        'but_sold_out': 0,
    }
    return DerivedRow.model_validate(base | more)


def test_the_measures_are_told_by_site() -> None:
    rows = [
        row(
            'weezevent', 1, Derived.FAILED, date=AT.date() - dt.timedelta(days=30), no_ids=None
        ),  # measured again since
        row('weezevent', 1, others=2, right=1, but_sold_out=1),
        row('weezevent', 2, others=2, right=2, no_ids=Derived.OTHER_ID),
        row('weezevent', 3, Derived.FIELD_MISSING, fields=('sold_out',), no_ids=Derived.FIELD_MISSING),
        row('weeztix', 4, others=1, but_sold_out=1),
        row('weeztix', 5, others=1),
        row('tikoria', 6, Derived.NO_ROWS, no_ids=Derived.NO_ROWS),
        row('kizzbee', 7, Derived.NO_BROWSER, no_ids=None),
        row('billetweb', 8, others=2, right=1),
        row('salsero', 9),
    ]
    assert derive.shown(rows).splitlines() == [
        "Could code alone write a ticket site's recipe? Each festival's latest measure, 2026-10-01 to 2026-10-01.",
        '',
        'Yes, a recipe from one page reads every other (1 site): weezevent',
        'Nearly, a recipe from one page reads every other but for which tickets are sold out (1 site): weeztix',
        'In part, no recipe from one page reads every other (1 site): billetweb',
        'Not measured, as the tickets come from an API (1 site): kizzbee',
        'Perhaps, a page gave a recipe, with no other page to try it on (1 site): salsero',
        'No, no page gave a recipe (1 site): tikoria',
        '',
        'weezevent: 3 pages; from 2 code wrote a recipe that reads that page right',
        (
            '    tried on the other pages: right 3 times of 4, and 1 more but for which tickets are sold out; '
            'the best was right on 2 of 2'
        ),
        "    1 page: it finds the tickets' rows, but a field is missing or reads something else (sold_out 1)",
        '    with no id known beforehand: right on 2 of 3, 1 by other ids',
        'weeztix: 2 pages; from 2 code wrote a recipe that reads that page right',
        (
            '    tried on the other pages: right 0 times of 2, and 1 more but for which tickets are sold out; '
            'the best was right on 0 of 1'
        ),
        '    with no id known beforehand: right on 2 of 2, 0 by other ids',
        'billetweb: 1 page; from 1 code wrote a recipe that reads that page right',
        '    tried on the other pages: right 1 times of 2; the best was right on 1 of 2',
        '    with no id known beforehand: right on 1 of 1, 0 by other ids',
        'salsero: 1 page; from 1 code wrote a recipe that reads that page right',
        '    with no id known beforehand: right on 1 of 1, 0 by other ids',
        'tikoria: 1 page; from 0 code wrote a recipe that reads that page right',
        "    1 page: no selector gives the tickets' rows and nothing else",
        '    with no id known beforehand: right on 0 of 1, 0 by other ids',
    ]


def test_the_action_shows_them_in_its_summary_and_a_run_that_left_none_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / 'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    monkeypatch.setattr(sys, 'argv', ['derive', 'show'])
    derive.main()
    assert capsys.readouterr().out == 'no page is measured yet: the monthly run measures those it reads\n'
    assert not summary.exists()
    monkeypatch.setattr(sys, 'argv', ['derive', 'measure', str(tmp_path / 'none')])
    derive.main()
    assert 'no page is measured yet' in summary.read_text()


@pytest.mark.parametrize(
    'more', [{'fields': ('fee',)}, {'outcome': Derived.FIELD_MISSING}, {'others': 1, 'right': 1, 'but_sold_out': 1}]
)
def test_a_row_that_contradicts_itself_is_refused(more: dict[str, object]) -> None:
    base = dict(row('weezevent', 1))
    with pytest.raises(ValueError, match=r'fields exactly when|no more pages'):
        _ = DerivedRow.model_validate(base | more)


# ---- the workflow


def test_the_measure_runs_once_the_pages_are_read_and_ends_before_its_step() -> None:
    """A job past its time hands nothing on, the reads made with it: the job has the time all its steps may take."""
    [reading], [measuring] = ([s for s in steps('read') if said in s] for said in ('--part pages', 'mise run derive'))
    folder = re.compile(r'"(\$RUNNER_TEMP/[\w-]+)"')
    assert folder.findall(reading) == folder.findall(measuring)
    order = steps('read')
    assert order.index(reading) < order.index(measuring)
    assert minutes(measuring) * 60 > derive.RUN_S + derive.PAGE_S
    assert 'continue-on-error: true' in measuring
    assert 'id:' not in measuring  # no step or job asks what came of it
    assert sum(map(minutes, order)) + 10 <= minutes(job('read').partition('steps:')[0])
    assert EVENTS.count(DerivedRow.FILE) == EVENTS.count('mode: take')
