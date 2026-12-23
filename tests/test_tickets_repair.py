"""Repairing a site's recipe (pipeline/tickets_repair.py): a draft checked on the snapshots of the site's pages,
proposed, then accepted on live reads or refused; each repair, refusal and change a state of its own."""

import dataclasses
import datetime as dt
import functools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest
from anthropic.types import Message

from pipeline import audit, claims, data, prompt, spend, tickets, tickets_repair, tickets_state, tickets_store
from pipeline.calls import Declined
from pipeline.claims import SiteClaim
from pipeline.db import Reader
from pipeline.enums import FirstRead as FirstReadState
from pipeline.enums import LayoutFault, Model, Repair, RepairChange, RepairRefusal, Status, Style, Unreadable, Waiting
from pipeline.read_page import Browsers
from pipeline.records import (
    JSON,
    RECIPE,
    Accepted,
    ApiRecipe,
    ByPerson,
    Change,
    Checked,
    Drafted,
    Failed,
    Fetched,
    Json,
    LogEntry,
    Maker,
    NoTickets,
    NotRead,
    Proposed,
    Rate,
    Read,
    Refused,
    RepairAnswer,
    RepairQuestion,
    Row,
    Snapshot,
    Spent,
    StatusRow,
    SymbolUnsettled,
    UnreadableAnswer,
    WaitChanged,
    dumped_recipe,
    recipe_version,
)
from pipeline.tickets_reading import Kept, attempt
from pipeline.tickets_repair import Subject
from pipeline.tickets_state import Festival, KnownPage
from pipeline.tickets_store import Site
from tests import jsons
from tests.exports import committed
from tests.fakes import AT, INPUT_TOKENS, OUTPUT_TOKENS, Client, Cut, Memory, message, status_error

PAGE = 'https://www.goandance.com/en/events/1-fest'
UUID = '0f0f0f0f-0000-4000-8000-000000000001'
API = f'https://www.goandance.com/api/event/{UUID}/tickets'
HTML = f'<div data-event-uuid="{UUID}">Fest</div><script>{{"priceCurrency":"EUR"}}</script><p>Tickets on sale</p>'
TICKET = {'uuid': 'a', 'name': {'text': 'Full pass'}, 'price': {'price': 50}, 'distributionFee': 2, 'stockLeft': 5}
BEFORE = AT - dt.timedelta(days=30)
PROMPT = '0' * 16  # the repair prompt a draft follows, as its question names it


@pytest.fixture(autouse=True)
def recipes() -> None:
    committed(tickets_store.SITES)


def site() -> Site:
    return tickets_store.sites()['goandance']


def recipe() -> ApiRecipe:
    r = site().recipe
    assert isinstance(r, ApiRecipe)
    return r


def moved() -> ApiRecipe:
    """goandance's recipe, reading the tickets where its API now lists them."""
    return recipe().model_copy(update={'api': recipe().api.model_copy(update={'items': 'tickets'})})


def row(key: str = 'a', name: str = 'Full pass', amount: float = 52.0, price: str = '50 + 2 fee') -> Row:
    return Row(
        key=key,
        name=name,
        price=price,
        amount=amount,
        currency='EUR',
        fee=2.0,
        alt_price=None,
        alt_amount=None,
        alt_currency=None,
        sold_out=False,
    )


def read(*rows: Row, at: dt.datetime = BEFORE, version: str | None = None) -> Read:
    return Read(
        at=at,
        page=PAGE,
        recipe=version or site().version,
        url=API,
        http=200,
        status=Status.READ if rows else Status.EMPTY,
        rows=rows,
    )


def broken() -> Failed:
    return Failed(
        at=AT,
        page=PAGE,
        recipe=site().version,
        url=PAGE,
        http=200,
        status=Status.LAYOUT_BROKEN,
        why='no list of tickets',
        faults=(NoTickets(fault=LayoutFault.NO_TICKETS),),
    )


def fest(*log: LogEntry) -> Festival:
    return Festival(
        id=7,
        title='Fest',
        start_date=dt.date(2027, 2, 5),
        end_date=dt.date(2027, 2, 7),
        country='Spain',
        description='',
        over=False,
        styles=(Style.KIZOMBA,),
        links=(),
        found=None,
        first_read=None,
        log=log,
        tiers=(),
        described=None,
        page=KnownPage(PAGE, site()),
        disputed=False,
        need=FirstReadState.CURRENT,
    )


def subject() -> Subject:
    return Subject('goandance', site(), recipe().hosts)


def snapshot(api: object = None, text: str = HTML, *, opened: bool = False, event_id: int = 7) -> Path:
    """A snapshot of a festival's page, 7's by default, as read when its recipe broke: the page, and the API's answer,
    now listing the tickets under 'tickets'; and the page as a browser opened it, when one did."""
    folder = data('') / 'kept'
    folder.mkdir(parents=True, exist_ok=True)
    _ = (folder / 'fetched-0.html').write_text(text, encoding='utf-8')
    _ = (folder / 'fetched-1.html').write_text(json.dumps(api or {'tickets': [TICKET]}), encoding='utf-8')
    kept = Snapshot(
        event_id=event_id,
        at=AT,
        page=PAGE,
        recipe=site().version,
        fetched=(
            Fetched(url=PAGE, status=200, file='fetched-0.html'),
            Fetched(url=API, status=200, file='fetched-1.html'),
        ),
        address=PAGE if opened else None,
        visible=False,
    )
    if opened:
        _ = (folder / 'page.txt').write_text('Tickets on sale', encoding='utf-8')
        _ = (folder / 'page.html').write_text(text, encoding='utf-8')
    return tickets_store.keep(kept, folder)


def draft(answer: object, site: str = 'goandance', hosts: tuple[str, ...] = ()) -> None:
    """The site's draft answer, its question asked of the hosts of its recipe by default."""
    path = tickets_repair.draft_path(site)
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps({'answer': answer}), encoding='utf-8')
    asked = Drafted(site=site, hosts=hosts or recipe().hosts, prompt=PROMPT)
    _ = tickets_repair.asked_path(site).write_text(asked.dumped(), encoding='utf-8')


def propose(db: Reader) -> None:
    """Festival 7's page kept, and goandance's repair, reading its API's tickets where they now are, proposed."""
    _ = snapshot()
    draft(as_json(moved()))
    tickets_repair.cmd_propose(db, 'goandance', 'agent')


def as_json(r: ApiRecipe) -> dict[str, Json]:
    got = JSON.validate_json(dumped_recipe(r))
    assert isinstance(got, dict)
    return got


@pytest.fixture
def on_site(monkeypatch: pytest.MonkeyPatch) -> list[Festival]:
    """Festival 7 on goandance, its latest read broken, as festivals() gives it to the repair's commands and to
    the status they write."""
    fs = [fest(read(row()), broken())]

    def festivals(db: Reader, today: dt.date, only: int | None = None, *, every: bool = False) -> list[Festival]:
        return fs

    monkeypatch.setattr(tickets_repair, 'festivals', festivals)
    monkeypatch.setattr(tickets_state, 'festivals', festivals)
    return fs


def waits(event_id: int = 7) -> Waiting:
    """What the festival waits for, as tickets/status.csv says."""
    return next(r.waits_for for r in StatusRow.read() if r.event_id == event_id)


@pytest.fixture
def proposed(on_site: list[Festival], memory: Memory) -> Reader:
    """goandance's repair proposed (propose), festival 7 on it; the database it was proposed from."""
    db = memory()
    propose(db)
    return db


def replayed_live(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """accept's live reads, made from festival 7's snapshot instead of the web; the festivals read."""
    read_ids: list[int] = []

    def snapshotted(
        event_id: int, page: str, on: Site, browsers: Browsers, *, visible: bool | None = None
    ) -> tuple[LogEntry, None]:
        read_ids.append(event_id)
        found = tickets_store.snapshot(event_id)
        assert found is not None
        got = attempt(page, on, Kept(*found, browsers))
        assert not isinstance(got, Declined)
        return got, None

    monkeypatch.setattr(tickets_repair, 'snapshotted', snapshotted)
    return read_ids


def test_a_snapshot_reads_again_as_its_page_was_fetched() -> None:
    """The recipe that broke reads the snapshot as it read the page; the candidate reads the tickets, with no
    network (Kept answers only what was fetched)."""
    folder = snapshot()
    found = tickets_store.snapshot(7)
    assert found is not None
    source = Kept(found[0], folder, Browsers())
    again = attempt(PAGE, site(), source, at=AT)
    assert isinstance(again, Failed)
    assert (again.at, again.faults) == (AT, broken().faults)
    got = attempt(PAGE, Site(moved(), recipe_version(moved())), source, at=AT)
    assert isinstance(got, Read)
    assert got.rows == (row(),)


def test_a_repair_is_drafted_checked_proposed_and_accepted(
    on_site: list[Festival], memory: Memory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = snapshot()
    db = memory()
    tickets_repair.cmd_draft(db, 'goandance', ())
    drafted = RepairAnswer.model_validate_json(tickets_repair.draft_path('goandance').read_bytes())
    assert drafted.answer == recipe()  # prefilled with the recipe that broke
    asked = (data(tickets_store.DRAFTS) / 'recipe-goandance.prompt.md').read_text(encoding='utf-8')
    assert '"fault": "no_tickets"' in asked
    draft(as_json(moved()))
    tickets_repair.cmd_check(db, 'goandance')
    assert 'goandance: passes, changing nothing' in capsys.readouterr().out
    assert tickets_store.repairs('goandance') == []  # check writes nothing
    tickets_repair.cmd_propose(db, 'goandance', 'agent')
    proposed = tickets_store.repairs('goandance')[-1]
    assert proposed.outcome.repair == Repair.PROPOSED
    assert proposed.broken == site().version
    assert not tickets_repair.draft_path('goandance').exists()
    assert tickets_state.waiting(on_site[0]) == Waiting.RECIPE_REVIEW
    read_ids = replayed_live(monkeypatch)
    broken_version = site().version
    tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert read_ids == [7]
    accepted = tickets_store.repairs('goandance')[-1]
    assert accepted.outcome.repair == Repair.ACCEPTED
    assert (accepted.broken, accepted.by, accepted.prompt) == (broken_version, 'admin', proposed.prompt)
    assert site().version == recipe_version(moved()) == accepted.outcome.recipe  # the reads name the recipe written
    assert site().recipe == moved()
    logged = tickets_store.log(7)[-1]
    assert isinstance(logged, Read)
    assert (logged.recipe, logged.rows) == (site().version, (row(),))
    assert not tickets_repair.proposal_path('goandance').exists()
    assert tickets_store.pending() == {}


def test_live_reads_that_fail_the_check_refuse_the_proposal_and_write_nothing_else(
    proposed: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = proposed
    folder = data(tickets_store.SNAPSHOTS) / '7' / tickets_store.stamped(AT)
    _ = (folder / 'fetched-1.html').write_text(json.dumps({'items': [TICKET]}))  # the API moved its tickets again
    _ = replayed_live(monkeypatch)
    before = site()
    with pytest.raises(SystemExit, match='reject the proposal'):
        tickets_repair.cmd_accept(db, 'goandance', 'admin')
    rejected = tickets_store.repairs('goandance')[-1].outcome
    assert rejected.repair == Repair.REJECTED
    assert [r.refusal for r in rejected.reasons] == [RepairRefusal.NOT_READ]
    assert site() == before
    assert tickets_store.log(7) == []
    assert not tickets_repair.proposal_path('goandance').exists()
    assert waits() == Waiting.RECIPE_FIX


def test_a_person_refuses_a_proposal(on_site: list[Festival], memory: Memory) -> None:
    db = memory()
    propose(db)
    assert waits() == Waiting.RECIPE_REVIEW
    tickets_repair.cmd_refuse(db, 'goandance', 'admin')
    rejected = tickets_store.repairs('goandance')[-1].outcome
    assert rejected.repair == Repair.REJECTED
    assert rejected.candidate == recipe_version(moved())
    assert not tickets_repair.proposal_path('goandance').exists()
    assert tickets_state.waiting(on_site[0]) == Waiting.RECIPE_FIX
    assert waits() == Waiting.RECIPE_FIX  # the status written again
    with pytest.raises(SystemExit, match='no repair waits for a person'):
        tickets_repair.cmd_refuse(db, 'goandance', 'admin')


def test_an_unreadable_answer_waits_until_a_site_claim_settles_it(on_site: list[Festival], memory: Memory) -> None:
    _ = snapshot(text=HTML + '<p>Prices in your currency</p>')
    draft({'reason': 'visitor_currency', 'quote': 'Prices in   your currency'})
    tickets_repair.cmd_propose(memory(), 'goandance', 'agent')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.UNREADABLE
    assert tickets_state.waiting(on_site[0]) == Waiting.RECIPE_REVIEW
    with pytest.raises(SystemExit, match='site claim'):
        tickets_repair.cmd_accept(memory(), 'goandance', 'admin')
    claims.write(
        [
            SiteClaim(
                field='site',
                host=h,
                instead_of=Waiting.RECIPE_FIX,
                then=Waiting.NOTHING,
                made_at=AT,
                note='prices in the visitor currency',
            )
            for h in recipe().hosts
        ]
    )
    assert tickets_store.pending() == {}


def test_a_proposal_goes_with_its_repair_and_only_with_a_proposed_one(memory: Memory) -> None:
    entry = tickets_repair.entry_of(
        subject(), Proposed(repair=Repair.PROPOSED, candidate=recipe_version(moved()), changes=()), (), 'agent', PROMPT
    )
    with pytest.raises(ValueError, match='needs its proposal'):
        tickets_repair.write(memory(), entry)
    refused = entry.model_copy(
        update={
            'outcome': Refused(repair=Repair.REFUSED, candidate=None, reasons=(ByPerson(refusal=RepairRefusal.PERSON),))
        }
    )
    with pytest.raises(ValueError, match='has no proposal'):
        tickets_repair.write(memory(), refused, moved())
    assert tickets_store.repairs('goandance') == []


def verdict(
    candidate: ApiRecipe, live: LogEntry | None = None, log: tuple[LogEntry, ...] = (read(row()), broken())
) -> tickets_repair.Verdict:
    """The check of a candidate on festival 7's read by it (by default, the tickets of its latest read with rows),
    its log as given."""
    return tickets_repair.check(candidate, subject(), [fest(*log)], {7: live or read(row(), at=AT)})


def dollars() -> ApiRecipe:
    """The candidate, settling the dollar sign as the recipe it repairs does not."""
    got = RECIPE.validate_json(json.dumps(as_json(moved()) | {'symbols': [{'shown': '$', 'means': 'USD'}]}))
    assert isinstance(got, ApiRecipe)
    return got


def fields(**change: object) -> ApiRecipe:
    return moved().model_copy(update={'fields': moved().fields.model_copy(update=change)})


REFUSAL_CASES: list[tuple[Callable[[], set[RepairRefusal]], set[RepairRefusal]]] = [
    (
        lambda: {r.refusal for r in verdict(moved().model_copy(update={'site': 'other'})).refusals},
        {RepairRefusal.OTHER_SITE},
    ),
    (
        lambda: {r.refusal for r in verdict(moved().model_copy(update={'hosts': ('www.goandance.com',)})).refusals},
        {RepairRefusal.HOSTS_DROPPED},
    ),
    (lambda: {r.refusal for r in verdict(moved(), broken()).refusals}, {RepairRefusal.NOT_READ}),
    (
        lambda: {r.refusal for r in verdict(moved(), read(row(amount=99.0), at=AT)).refusals},
        {RepairRefusal.PRICE_UNQUOTED},
    ),
    (lambda: {r.refusal for r in verdict(fields(sold_out=None)).refusals}, {RepairRefusal.SOLD_OUT_DROPPED}),
    (
        lambda: {r.refusal for r in verdict(dollars()).refusals},
        {RepairRefusal.SYMBOLS_CHANGED},
    ),
]


@pytest.mark.parametrize(('refusals', 'expected'), REFUSAL_CASES)
def test_the_check_refuses_a_candidate_for_each_of_its_reasons(
    refusals: Callable[[], set[RepairRefusal]], expected: set[RepairRefusal]
) -> None:
    assert refusals() == expected


def test_the_check_refuses_a_draft_its_record_refuses() -> None:
    draft({'site': 'goandance'})
    got = tickets_repair.drafted('goandance')
    assert isinstance(got, Refused)
    assert [r.refusal for r in got.reasons] == [RepairRefusal.INVALID]


def test_the_check_refuses_an_unreadable_answer_whose_words_are_on_no_page() -> None:
    _ = snapshot()
    got = tickets_repair.unreadable_verdict(
        UnreadableAnswer(reason=Unreadable.PRICE_IMAGES, quote='Prices as pictures'), [fest()]
    )
    assert [r.refusal for r in got.refusals] == [RepairRefusal.QUOTE_ABSENT]
    assert got.checked == (Checked(event_id=7, at=AT),)


def test_every_repair_refusal_is_reached() -> None:
    """The cases above, the record's, the quote's and a person's."""
    reached = {r for _, expected in REFUSAL_CASES for r in expected}
    assert reached | {RepairRefusal.INVALID, RepairRefusal.QUOTE_ABSENT, RepairRefusal.PERSON} == set(RepairRefusal)


def test_symbols_may_change_where_a_read_failed_on_one() -> None:
    unsettled = broken().model_copy(
        update={
            'faults': (
                SymbolUnsettled(fault=LayoutFault.SYMBOL_UNSETTLED, row=0, name='x', field='currency', shown='$'),
            )
        }
    )
    candidate = dollars()
    assert verdict(candidate, log=(read(row()), unsettled)).refusals == ()


CHANGE_CASES: list[tuple[Callable[[], tickets_repair.Verdict], set[RepairChange]]] = [
    (lambda: verdict(moved(), read(row(amount=62.0, price='60 + 2 fee'), at=AT)), {RepairChange.PRICES_CHANGED}),
    (lambda: verdict(moved(), read(row(name='Fullpass'), at=AT)), {RepairChange.NAMES_CHANGED}),
    (lambda: verdict(moved(), read(row(), at=AT), log=(read(row(), row('b')), broken())), {RepairChange.TICKETS_GONE}),
    (lambda: verdict(moved(), read(row(), row('b'), at=AT)), {RepairChange.NEW_TICKETS}),
    (lambda: verdict(moved(), read(row('z'), at=AT)), {RepairChange.KEYS_ALL_NEW}),
    (
        lambda: verdict(
            moved(),
            Read.model_validate(read(at=AT).model_dump() | {'status': Status.CLOSED, 'notice': 'Sales closed'}),
        ),
        {RepairChange.CLOSED_PAGE},
    ),
    (lambda: verdict(moved().model_copy(update={'visible': True})), {RepairChange.VISIBLE_CHANGED}),
    (lambda: verdict(moved().model_copy(update={'wait': 5})), {RepairChange.WAIT_CHANGED}),
    (lambda: verdict(moved().model_copy(update={'reseller': 'go&dance'})), {RepairChange.RESELLER_CHANGED}),
    (
        lambda: tickets_repair.check(
            moved(), Subject('goandance', None, recipe().hosts), [fest(broken())], {7: read(row(), at=AT)}
        ),
        {RepairChange.NEW_SITE},
    ),
]


@pytest.mark.parametrize(('checked', 'expected'), CHANGE_CASES)
def test_the_check_lists_what_a_candidate_changes(
    checked: Callable[[], tickets_repair.Verdict], expected: set[RepairChange]
) -> None:
    got = checked()
    assert got.refusals == ()
    assert {c.change for c in got.changes} == expected


def test_every_repair_change_is_reached() -> None:
    assert {c for _, expected in CHANGE_CASES for c in expected} == set(RepairChange)


def test_a_new_site_is_drafted_with_the_hosts_named(on_site: list[Festival], memory: Memory) -> None:
    on_site[0] = dataclasses.replace(on_site[0], page=KnownPage('https://tickets.new.example/fest', None))
    with pytest.raises(SystemExit, match='name the hosts'):
        tickets_repair.cmd_draft(memory(), 'newsite', ())
    tickets_repair.cmd_draft(memory(), 'newsite', ('tickets.new.example',))
    got = jsons.read(tickets_repair.draft_path('newsite'))
    assert (jsons.at(got, 'answer', 'site'), jsons.at(got, 'answer', 'hosts')) == ('newsite', ['tickets.new.example'])
    asked = (data(tickets_store.DRAFTS) / 'recipe-newsite.prompt.md').read_text(encoding='utf-8')
    assert '"recipe": null' in asked


def test_the_audit_refuses_a_repair_that_is_none_and_a_proposal_none_names(
    on_site: list[Festival], memory: Memory
) -> None:
    propose(memory())
    assert audit.repairs_refused() == []
    path = tickets_repair.proposal_path('goandance')
    _ = path.write_text(path.read_text(encoding='utf-8').replace('"wait": 1', '"wait": 2'), encoding='utf-8')
    with (data(tickets_store.REPAIRS) / 'goandance.jsonl').open('a', encoding='utf-8') as f:
        _ = f.write('{"site": "goandance"}\n')
    found = audit.repairs_refused()
    assert found[-1] == 'pipeline/tickets/proposed/goandance.json: no proposed repair of goandance names it'
    assert any(line.startswith('pipeline/tickets/repairs/goandance.jsonl line 2: ') for line in found)


def test_accept_with_no_festival_left_to_read_records_nothing(on_site: list[Festival], memory: Memory) -> None:
    db = memory()
    propose(db)
    before = site()
    on_site.clear()  # the festival is over by the time a person accepts
    with pytest.raises(SystemExit, match='nothing recorded'):
        tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert site() == before
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.PROPOSED
    assert tickets_repair.proposal_path('goandance').exists()
    tickets_repair.cmd_refuse(db, 'goandance', 'admin')  # it waits as it did, for a person
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.REJECTED


@pytest.mark.parametrize(('failed', 'http'), [(Status.UNREACHABLE, None), (Status.REFUSED, 403)])
def test_a_page_that_does_not_answer_at_accept_records_nothing(
    proposed: Reader,
    monkeypatch: pytest.MonkeyPatch,
    failed: Literal[Status.UNREACHABLE, Status.REFUSED],
    http: int | None,
) -> None:
    """A read whose page refused it or did not answer says nothing of the proposal: it still waits."""
    db = proposed
    before = site()

    def down(
        event_id: int, page: str, on: Site, browsers: Browsers, *, visible: bool | None = None
    ) -> tuple[LogEntry, None]:
        return Failed(at=AT, page=page, recipe=on.version, url=page, http=http, status=failed, why='no answer'), None

    monkeypatch.setattr(tickets_repair, 'snapshotted', down)
    with pytest.raises(SystemExit, match='the proposal still waits'):
        tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.PROPOSED
    assert tickets_repair.proposal_path('goandance').exists()
    assert (site(), tickets_store.log(7)) == (before, [])
    assert waits() == Waiting.RECIPE_REVIEW


def test_a_draft_reading_what_its_snapshot_does_not_hold_is_neither_checked_nor_refused(
    on_site: list[Festival], memory: Memory
) -> None:
    """A draft that reads another address than the snapshot's read fetched is read from the web first."""
    _ = snapshot()
    v2 = 'https://www.goandance.com/api/v2/event/{id}/tickets'
    draft(as_json(moved().model_copy(update={'api': moved().api.model_copy(update={'url': v2})})))
    for command in (tickets_repair.cmd_check, functools.partial(tickets_repair.cmd_propose, by='agent')):
        with pytest.raises(SystemExit, match=r'api/v2/.*\n.*recipe snapshot goandance'):
            command(memory(), 'goandance')
    assert tickets_store.repairs('goandance') == []


def test_a_new_sites_draft_is_checked_on_the_hosts_it_was_drafted_for(on_site: list[Festival], memory: Memory) -> None:
    on_site[0] = dataclasses.replace(on_site[0], page=KnownPage('https://tickets.new.example/fest', None))
    _ = snapshot(text=HTML + '<p>Prices in your currency</p>')
    db = memory()
    tickets_repair.cmd_draft(db, 'newsite', ('tickets.new.example',))
    path = tickets_repair.draft_path('newsite')
    _ = path.write_text(json.dumps({'answer': {'site': 'newsite'}}), encoding='utf-8')
    with pytest.raises(SystemExit, match='refused'):
        tickets_repair.cmd_propose(db, 'newsite', 'agent')
    _ = path.write_text(
        json.dumps({'answer': {'reason': 'visitor_currency', 'quote': 'Prices in your currency'}}), encoding='utf-8'
    )
    tickets_repair.cmd_propose(db, 'newsite', 'agent')
    found = tickets_store.repairs('newsite')
    assert [(e.outcome.repair, e.hosts, e.broken) for e in found] == [
        (Repair.REFUSED, ('tickets.new.example',), None),
        (Repair.UNREADABLE, ('tickets.new.example',), None),
    ]
    assert waits() == Waiting.RECIPE_REVIEW


def test_a_draft_the_check_refuses_leaves_the_proposal_that_waits(
    proposed: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = proposed
    draft({'site': 'goandance'})
    with pytest.raises(SystemExit, match='the repair that waits for a person still waits'):
        tickets_repair.cmd_propose(db, 'goandance', 'agent')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.REFUSED
    assert tickets_repair.proposal_path('goandance').exists()
    assert audit.repairs_refused() == []
    assert waits() == Waiting.RECIPE_REVIEW
    _ = replayed_live(monkeypatch)
    tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.ACCEPTED


def test_the_question_shows_a_page_without_its_scripts_but_the_json_they_hold() -> None:
    _ = snapshot(
        opened=True,
        text=(
            '<head><style>p {}</style><script src="a.js"></script><script>ignore("me")</script>'
            '<script type="application/ld+json">{"priceCurrency":"EUR"}</script></head><!-- a note --><p>Tickets</p>'
        ),
    )
    page = tickets_repair.opened(7)
    assert page is not None
    assert (
        page.shown().html
        == '<head><script type="application/ld+json">{"priceCurrency":"EUR"}</script></head><p>Tickets</p>'
    )


def test_a_repair_is_made_by_an_agent_the_admin_or_a_model() -> None:
    assert [tickets_repair.maker(b) for b in ('agent', 'admin', 'claude-opus-5-5')] == [
        'agent',
        'admin',
        Model.CLAUDE_OPUS_5_5,
    ]
    with pytest.raises(SystemExit, match='--by someone: agent, admin, or one of the models'):
        _ = tickets_repair.maker('someone')


@pytest.mark.parametrize('by', ['agent', 'admin', *Model])
@pytest.mark.parametrize(
    'changes', [(), (WaitChanged(change=RepairChange.WAIT_CHANGED, wait=5),)], ids=['no change', 'a change']
)
def test_the_admin_accepts_any_repair_an_agent_or_a_model_only_one_that_changes_nothing(
    by: Maker, changes: tuple[Change, ...]
) -> None:
    assert tickets_repair.may_accept(by, changes) == (by == 'admin' or not changes)


def keys_all_new(proposed: Reader, monkeypatch: pytest.MonkeyPatch) -> None:
    """Festival 7's page, as accept reads it live, listing one ticket under another key than its latest read's."""
    folder = data(tickets_store.SNAPSHOTS) / '7' / tickets_store.stamped(AT)
    _ = (folder / 'fetched-1.html').write_text(
        json.dumps({'tickets': [TICKET | {'uuid': 'z', 'name': {'text': 'Pass'}}]})
    )
    _ = replayed_live(monkeypatch)


def test_an_agent_accepts_a_repair_that_changes_nothing(proposed: Reader, monkeypatch: pytest.MonkeyPatch) -> None:
    _ = replayed_live(monkeypatch)
    tickets_repair.cmd_accept(proposed, 'goandance', 'agent')
    accepted = tickets_store.repairs('goandance')[-1]
    assert (accepted.outcome.repair, accepted.by) == (Repair.ACCEPTED, 'agent')
    assert site().recipe == moved()


def test_a_change_waits_for_the_admin(
    proposed: Reader, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A read whose tickets are all new is a change: an agent's accept shows it and records nothing; the admin's
    accepts it."""
    keys_all_new(proposed, monkeypatch)
    before = site()
    with pytest.raises(SystemExit, match='this change waits for the admin'):
        tickets_repair.cmd_accept(proposed, 'goandance', 'agent')
    assert 'keys_all_new' in capsys.readouterr().out
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.PROPOSED
    assert (site(), tickets_store.log(7)) == (before, [])
    assert waits() == Waiting.RECIPE_REVIEW
    tickets_repair.cmd_accept(proposed, 'goandance', 'admin')
    accepted = tickets_store.repairs('goandance')[-1]
    assert (accepted.outcome.repair, accepted.by) == (Repair.ACCEPTED, 'admin')
    assert isinstance(accepted.outcome, Accepted)
    assert [c.change for c in accepted.outcome.changes] == [RepairChange.KEYS_ALL_NEW]


def test_accept_shows_each_festival_side_by_side(
    proposed: Reader, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    keys_all_new(proposed, monkeypatch)
    _ = capsys.readouterr()
    tickets_repair.cmd_accept(proposed, 'goandance', 'admin')
    out = capsys.readouterr().out
    kept = f'pipeline/tickets/snapshots/7/{tickets_store.stamped(AT)}'
    live = tickets_store.log(7)[-1].at
    assert out.splitlines()[1:-1] == [
        'goandance: passes, with 1 change, each below:',
        '',
        'Fest (7)',
        f'  ticket page: {PAGE}',
        f'  snapshot: {kept} (no page.txt: its pages were fetched, not opened)',
        (
            '  keys_all_new (the candidate reads none of the tickets the latest read with rows saw: a new set of '
            'tickets, or the wrong part of the page — the person judges from the names): {"event_id": 7, '
            '"gone": ["a"], "keys": ["z"]}'
        ),
        f'  {"latest read with rows, " + f"{BEFORE:%Y-%m-%d}":<46} | the proposal, read live, {live:%Y-%m-%d}',
        f'  {"Full pass  52.00 EUR":<46} | Pass  52.00 EUR',
    ]


# ---- a model's draft

ASKED_COST = spend.usd(tickets_repair.MODEL, spend.Used(INPUT_TOKENS, OUTPUT_TOKENS))


@pytest.fixture
def asked_site(on_site: list[Festival], memory: Memory) -> Reader:
    """goandance, festival 7's page kept as a browser opened it, to ask a model about; the rates its cost is in."""
    committed(Rate.FILE)
    _ = snapshot(opened=True)
    return memory()


def reply(answer: object) -> str:
    return json.dumps({'answer': answer})


def nowhere() -> dict[str, Json]:
    """An answer the check refuses: it reads the tickets where the API lists none."""
    return as_json(moved().model_copy(update={'api': moved().api.model_copy(update={'items': 'nowhere'})}))


def asked_nothing_else() -> None:
    """Asking wrote no recipe, and logged no read."""
    assert site().recipe == recipe()
    assert tickets_store.log(7) == []


def test_a_model_is_asked_the_question_a_draft_answers_and_its_answer_is_proposed(
    asked_site: Reader, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets_repair.cmd_draft(asked_site, 'goandance', ())
    question = tickets_repair.prompt_path('goandance').read_text(encoding='utf-8')
    tickets_repair.draft_path('goandance').unlink()
    client = Client(f'```json\n{reply(as_json(moved()))}\n```')  # a reply in a code fence is its JSON
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    [[message_]], [request] = client.messages.asked, client.messages.requests
    assert question.endswith(f'======== the message ========\n\n{message_["content"]}\n')
    p = prompt.current('recipe_repair')
    assert (request['model'], request['system']) == (Model.CLAUDE_OPUS_5_5, p.instructions)
    [entry] = tickets_store.repairs('goandance')
    assert entry.outcome == Proposed(repair=Repair.PROPOSED, candidate=recipe_version(moved()), changes=())
    assert (entry.by, entry.prompt) == (Model.CLAUDE_OPUS_5_5, p.hash)
    assert prompt.asked(entry.prompt) == p.text
    assert [(s.step, s.model, s.usd) for s in Spent.read()] == [('recipe_repair', Model.CLAUDE_OPUS_5_5, ASKED_COST)]
    assert waits() == Waiting.RECIPE_REVIEW
    assert not tickets_repair.draft_path('goandance').exists()
    asked_nothing_else()
    out = capsys.readouterr().out.splitlines()
    assert 'goandance: $0.06 spent asking claude-opus-5-5' in out
    assert 'goandance: passes, changing nothing' in out


def test_a_refused_answer_is_asked_for_once_more_with_its_refusals(asked_site: Reader) -> None:
    client = Client(reply(nowhere()), reply(as_json(moved())))
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert len(client.messages.asked) == 2
    again = str(client.messages.asked[1][-1]['content'])
    assert 'not_read (' in again
    assert '"fault": "no_tickets"' in again
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.PROPOSED]
    assert len(Spent.read()) == 2


def test_an_answer_its_record_refuses_is_told_what_the_record_says(asked_site: Reader) -> None:
    bad = as_json(moved()) | {'closed': '('}
    client = Client(reply(bad), 'no JSON')
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    again = str(client.messages.asked[1][-1]['content'])
    assert 'invalid (its record refuses the candidate recipe)' in again
    assert "'(' is no regular expression" in again
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Refused)
    assert [r.refusal for r in entry.outcome.reasons] == [RepairRefusal.INVALID]


def test_an_answer_refused_twice_is_recorded_refused_and_leaves_the_proposal_that_waits(asked_site: Reader) -> None:
    tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(reply(as_json(moved()))))
    client = Client(reply(nowhere()), reply(nowhere()))
    with pytest.raises(SystemExit, match='the repair that waits for a person still waits'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert client.messages.replies == []
    entries = tickets_store.repairs('goandance')
    assert [(e.outcome.repair, e.by) for e in entries] == [
        (Repair.PROPOSED, Model.CLAUDE_OPUS_5_5),
        (Repair.REFUSED, Model.CLAUDE_OPUS_5_5),
    ]
    assert tickets_repair.proposal_path('goandance').exists()
    assert waits() == Waiting.RECIPE_REVIEW
    assert tickets_repair.draft_path('goandance').exists()  # to be fixed by hand
    asked_nothing_else()


def test_a_models_unreadable_answer_is_held_to_its_quote(asked_site: Reader) -> None:
    absent, there = ({'reason': 'price_images', 'quote': q} for q in ('Prices as pictures', 'Tickets on sale'))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(reply(absent), reply(absent)))
    refused = tickets_store.repairs('goandance')[-1].outcome
    assert isinstance(refused, Refused)
    assert [r.refusal for r in refused.reasons] == [RepairRefusal.QUOTE_ABSENT]
    tickets_repair.draft_path('goandance').unlink()
    tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(reply(there)))
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.UNREADABLE


def nothing_asked(client: Client) -> None:
    """No request was made, and nothing kept of the question: no draft, repair or archived prompt."""
    assert client.messages.asked == []
    assert tickets_store.repairs('goandance') == []
    assert not tickets_repair.draft_path('goandance').exists()
    assert not data(prompt.ASKED).exists()
    asked_nothing_else()


def test_a_spent_budget_asks_nothing_and_records_nothing(asked_site: Reader) -> None:
    _ = spend.record('prices', Model.CLAUDE_OPUS_5_5, spend.Used(0, 6_000_000))  # $120
    client = Client()
    with pytest.raises(SystemExit, match=r'gave no answer: budget: .*; nothing recorded$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    nothing_asked(client)


@pytest.mark.parametrize(
    ('failure', 'cause'),
    [(Cut(status_error(400), started=False), 'structural'), (message('', 'max_tokens'), 'truncated')],
)
def test_a_retry_that_gives_no_answer_records_nothing_and_keeps_the_refused_draft(
    asked_site: Reader, failure: Cut | Message, cause: str
) -> None:
    client = Client(reply(nowhere()), failure)
    with pytest.raises(SystemExit, match=f'no answer: {cause}: .*its first answer, refused, is in .*recipe-goandance'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert tickets_store.repairs('goandance') == []


def test_an_answer_its_snapshot_cannot_check_records_nothing_and_stays_a_draft(asked_site: Reader) -> None:
    v2 = 'https://www.goandance.com/api/v2/event/{id}/tickets'
    elsewhere = as_json(moved().model_copy(update={'api': moved().api.model_copy(update={'url': v2})}))
    client = Client(reply(elsewhere))  # and no retry: it is not refused
    with pytest.raises(
        SystemExit,
        match=r'nothing recorded; .* recipe snapshot goandance; .* recipe propose goandance --by claude-opus-5-5',
    ):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert tickets_store.repairs('goandance') == []
    assert tickets_repair.draft_path('goandance').exists()  # what recipe snapshot reads by


def test_a_site_whose_pages_no_browser_opened_is_not_asked_about(on_site: list[Festival], memory: Memory) -> None:
    _ = snapshot()
    client = Client()
    with pytest.raises(SystemExit, match='to show the model'):
        tickets_repair.cmd_ask(memory(), 'goandance', (), client)
    assert client.messages.asked == []


@pytest.fixture
def five_on_site(asked_site: Reader, on_site: list[Festival]) -> Reader:
    """goandance with festivals 1 to 5, each with its page opened, which failed in the order 4, 1, 5, 2, 3; and 6, which
    failed last, with no page kept."""
    failed_on = {4: 1, 1: 2, 5: 3, 2: 4, 3: 5, 6: 6}
    on_site[:] = [
        dataclasses.replace(
            fest(read(row()), broken().model_copy(update={'at': AT + dt.timedelta(days=day)})), id=i, title=f'Fest {i}'
        )
        for i, day in sorted(failed_on.items())
    ]
    for i in range(1, 6):
        _ = snapshot(opened=True, event_id=i)
    return asked_site


def test_a_question_shows_the_pages_of_the_three_festivals_that_failed_last(
    five_on_site: Reader, on_site: list[Festival], capsys: pytest.CaptureFixture[str]
) -> None:
    client = Client(reply(as_json(moved())))
    tickets_repair.cmd_ask(five_on_site, 'goandance', (), client)
    [[asked]] = client.messages.asked
    q = RepairQuestion.model_validate_json(str(asked['content']))
    assert [f.event_id for f in q.festivals if f.shown] == [2, 3, 5]
    assert [f.event_id for f in q.festivals] == [1, 2, 3, 4, 5, 6]  # each still there, with its failure and tickets
    assert [f.failure for f in q.festivals] == [f.log[-1] for f in on_site]
    assert all(f.tickets for f in q.festivals)
    [entry] = tickets_store.repairs('goandance')
    assert [c.event_id for c in entry.checked] == [1, 2, 3, 4, 5]  # the check reads every page kept
    _ = capsys.readouterr()
    tickets_repair.cmd_draft(five_on_site, 'goandance', ())
    out = capsys.readouterr().out
    assert 'it shows the pages of 3 festivals, and the check also reads those of 1, 4, in ' in out
    assert '; 6 have no snapshot of a page opened in a browser' in out


def test_the_check_refuses_for_a_festival_whose_page_was_not_shown(five_on_site: Reader) -> None:
    _ = snapshot({'elsewhere': [TICKET]}, opened=True, event_id=4)
    client = Client(reply(as_json(moved())), reply(as_json(moved())))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(five_on_site, 'goandance', (), client)
    assert '"event_id": 4' in str(client.messages.asked[1][-1]['content'])
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Refused)
    assert [(r.refusal, r.event_id) for r in entry.outcome.reasons if isinstance(r, NotRead)] == [
        (RepairRefusal.NOT_READ, 4)
    ]


MOST_IN = 670_000  # the tokens in that, with 16,000 out, cost claude-opus-5-5's $3.00


def test_a_request_past_its_limit_is_not_made_and_records_nothing(asked_site: Reader) -> None:
    client = Client()
    client.messages.count = MOST_IN + 12_500
    with pytest.raises(SystemExit) as stopped:
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert stopped.value.code == (
        'goandance: asking claude-opus-5-5 would cost about $3.05 (682,500 tokens in, 16,000 allowed out) for its '
        'first request, more than the $3.00 it may; nothing asked or recorded; draft its recipe: '
        'mise run tickets -- recipe draft goandance'
    )
    nothing_asked(client)
    assert Spent.read() == []


def test_a_request_whose_tokens_are_not_counted_is_not_made(asked_site: Reader) -> None:
    client = Client()
    client.messages.count = status_error(401)
    with pytest.raises(SystemExit, match=r'not counted: structural: API error 401 .*; nothing recorded$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    nothing_asked(client)
    assert Spent.read() == []


def test_a_request_at_its_limit_is_made_as_it_was_counted(
    asked_site: Reader, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Client(reply(as_json(moved())))
    client.messages.count = MOST_IN
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    [counted], [messages], [request] = client.messages.counted, client.messages.asked, client.messages.requests
    assert counted == {'messages': messages} | {k: v for k, v in request.items() if k != 'max_tokens'}
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.PROPOSED]
    assert (
        'goandance: asking claude-opus-5-5, about $3.00 (670,000 tokens in, 16,000 allowed out) a request'
        in capsys.readouterr().out
    )


def test_the_command_asks_through_claudes_client(asked_site: Reader, monkeypatch: pytest.MonkeyPatch) -> None:
    client = Client(reply(as_json(moved())))
    monkeypatch.setattr(tickets.anthropic, 'Anthropic', lambda: client)
    a = tickets.parser().parse_args(['recipe', 'ask', 'goandance'], namespace=tickets.Args())
    assert not tickets.reads_pages(a)
    tickets.on_export(asked_site, a)
    assert [e.by for e in tickets_store.repairs('goandance')] == [Model.CLAUDE_OPUS_5_5]
