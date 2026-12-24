"""Repairing a site's recipe (pipeline/tickets_repair.py): a draft checked on the snapshots of the site's pages,
proposed, then accepted on live reads or refused; each repair, refusal and change a state of its own."""

import dataclasses
import datetime as dt
import io
import json
import re
import signal
import time
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, cast

import pytest
from anthropic import omit
from anthropic.types import Message, MessageParam, MessageTokensCount
from pydantic import create_model

from pipeline import (
    audit,
    bounded,
    claims,
    data,
    prompt,
    records,
    spend,
    tickets,
    tickets_monthly,
    tickets_reading,
    tickets_repair,
    tickets_replay,
    tickets_state,
    tickets_statement,
    tickets_store,
    two_readers,
)
from pipeline.claims import SiteClaim
from pipeline.db import Reader
from pipeline.enums import FirstRead as FirstReadState
from pipeline.enums import LayoutFault, Model, Repair, RepairChange, RepairRefusal, Status, Style, Unreadable, Waiting
from pipeline.read_page import Browsers
from pipeline.records import (
    JSON,
    RECIPE,
    Accepted,
    Api,
    ApiRecipe,
    ByAgent,
    ByPerson,
    Change,
    Checked,
    Contract,
    Disagrees,
    Disputed,
    Drafted,
    Failed,
    Fetched,
    Find,
    Invalid,
    Json,
    LogEntry,
    Maker,
    MoneyUnread,
    NoRecipe,
    NoTickets,
    NotRead,
    NoVerdict,
    PageRecipe,
    Proposed,
    Rate,
    Read,
    Readers,
    Recipe,
    RecipeDraft,
    Record,
    Refusal,
    Refused,
    Rejected,
    RepairQuestion,
    Row,
    SettingChanged,
    Snapshot,
    Spent,
    StatedPage,
    Statement,
    StatementQuestion,
    StatusRow,
    SymbolUnsettled,
    TicketChanged,
    TooLong,
    dumped_recipe,
    recipe_version,
)
from pipeline.tickets_reading import Kept, Shown, attempt
from pipeline.tickets_repair import Subject
from pipeline.tickets_replay import Look
from pipeline.tickets_state import Festival, KnownPage
from pipeline.tickets_store import Site
from tests import exports
from tests.contract import Place, held, places, without
from tests.exports import committed
from tests.fakes import (
    AT,
    INPUT_TOKENS,
    OUTPUT_TOKENS,
    SITE_CLAIMS,
    Client,
    Cut,
    Memory,
    calling,
    message,
    status_error,
)

PAGE = 'https://www.goandance.com/en/events/1-fest'
UUID = '0f0f0f0f-0000-4000-8000-000000000001'
API = f'https://www.goandance.com/api/event/{UUID}/tickets'
HTML = f'<div data-event-uuid="{UUID}">Fest</div><script>{{"priceCurrency":"EUR"}}</script><p>Tickets on sale</p>'
TICKET = {'uuid': 'a', 'name': {'text': 'Full pass'}, 'price': {'price': 50}, 'distributionFee': 2, 'stockLeft': 5}
ON_PAGE = 'Full pass 50 € + 2 € fee'  # the ticket, as the page a browser opened shows it
BEFORE = AT - dt.timedelta(days=30)
PROMPT = '0' * 16  # the repair prompt a draft follows, as its question names it


@pytest.fixture(autouse=True)
def recipes() -> None:
    exports.recipes()


RUN = bounded.run  # in a new process


def not_none[T](x: T | None) -> T:
    assert x is not None
    return x


def here[*Ts, R](fn: Callable[[*Ts], R], *args: *Ts, seconds: int) -> R:
    """bounded.run in the test's own process, whose data folder and fakes a new one would not have."""
    return fn(*args)


@pytest.fixture(autouse=True)
def in_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bounded, 'run', here)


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
    now listing the tickets under 'tickets'; and the page as a browser opened it, when one did, its ticket on it."""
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
        _ = (folder / 'page.txt').write_text(f'Tickets on sale\n{ON_PAGE}', encoding='utf-8')
        _ = (folder / 'page.html').write_text(f'{text}<ul><li class="ticket">{ON_PAGE}</li></ul>', encoding='utf-8')
    return tickets_store.keep(kept, folder)


def ticket(**change: object) -> dict[str, object]:
    """Festival 7's one ticket, as a reader who reads its page right states it (row())."""
    right = {'name': 'Full pass', 'price': '50', 'fee': 2, 'pays': {'amount': 52, 'currency': 'EUR'}}
    return right | {'second': 'not_shown', 'sold_out': 'not_shown'} | change


def listing(*tickets: object) -> str:
    """A reader's answer: that a page lists these tickets, its one ticket by default."""
    return json.dumps({'page': {'shows': 'tickets', 'tickets': list(tickets or (ticket(),))}})


READERS = two_readers.MODELS


def state(
    says: str | None = None, by: Readers | ByAgent = READERS, event_id: int = 7, site: str = 'goandance'
) -> StatedPage:
    """What festival 7's page is stated to show, its one ticket by default, kept as the site's, by two models by
    default; not held to the page."""
    text = not_none(tickets_statement.page_text(event_id))
    page = tickets_statement.of_page(event_id, text, Statement.parse(says or listing()).page, by)
    tickets_statement.keep(site, page)
    return page


def as_draft(r: Recipe) -> dict[str, Json]:
    """The draft that makes a recipe, every field given."""
    whole = JSON.validate_json(r.model_dump_json(by_alias=True))
    assert isinstance(whole, dict)
    fields = whole['fields']
    assert isinstance(fields, dict)
    given = {
        **{k: v for k, v in whole.items() if k != ('row' if isinstance(r, ApiRecipe) else 'api')},
        'kind': 'api' if isinstance(r, ApiRecipe) else 'page',
        'fields': {k: 'not_shown' if v is None else v for k, v in fields.items()},
    }
    got = JSON.validate_json(json.dumps(given))
    assert isinstance(got, dict)
    return got


def text_of(draft: object) -> str:
    return json.dumps({'draft': draft})


def ask_of(site: str = 'goandance', hosts: tuple[str, ...] = ()) -> None:
    """The site's question, asked of the hosts of its recipe by default."""
    path = tickets_repair.asked_path(site)
    path.parent.mkdir(parents=True, exist_ok=True)
    asked = Drafted(site=site, hosts=hosts or recipe().hosts, prompt=PROMPT)
    _ = path.write_text(asked.dumped(), encoding='utf-8')


def draft(given: object) -> None:
    """goandance's draft as fill keeps one, and the question it answers."""
    ask_of()
    _ = tickets_repair.draft_path('goandance').write_text(text_of(given), encoding='utf-8')


def propose(db: Reader) -> None:
    """Festival 7's page kept, and goandance's repair, reading its API's tickets where they now are, proposed."""
    _ = snapshot()
    _ = state()
    draft(as_draft(moved()))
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

    def live(recipe: Recipe, event_id: int, page: str, keep: tickets_replay.Keep) -> tickets_replay.Look:
        read_ids.append(event_id)
        found = tickets_store.snapshot(event_id)
        assert found is not None
        look = tickets_replay.replay(recipe, *found)
        assert isinstance(look, tickets_replay.Look)
        return look

    monkeypatch.setattr(tickets_replay, 'live', live)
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
    stated = state()
    db = memory()
    tickets_repair.cmd_draft(db, 'goandance', ())
    assert not tickets_repair.draft_path('goandance').exists()  # the question alone: a command writes the draft
    asked = (data(tickets_store.DRAFTS) / 'recipe-goandance.prompt.md').read_text(encoding='utf-8')
    assert '"fault": "no_tickets"' in asked
    _ = capsys.readouterr()
    tickets_repair.cmd_fill(db, 'goandance', text_of(as_draft(moved())))
    out = capsys.readouterr().out
    assert "goandance: 7: read 'Full pass': price '50 + 2 fee', fee 2.00, a buyer pays 52.00 EUR" in out
    assert 'goandance: passes, changing nothing' in out
    assert tickets_store.repairs('goandance') == []  # fill records nothing
    kept = RecipeDraft.model_validate_json(tickets_repair.draft_path('goandance').read_bytes())
    assert kept == RecipeDraft.model_validate_json(text_of(as_draft(moved())))
    tickets_repair.cmd_propose(db, 'goandance', 'agent')
    proposed = tickets_store.repairs('goandance')[-1]
    assert proposed.outcome.repair == Repair.PROPOSED
    assert proposed.broken == site().version
    assert proposed.stated == (stated,)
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
    draft({'kind': 'unreadable', 'reason': 'visitor_currency', 'quote': 'Prices in   your currency'})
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
        subject(),
        Proposed(repair=Repair.PROPOSED, candidate=recipe_version(moved()), changes=()),
        (),
        tickets_repair.From('agent', PROMPT),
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
    return tickets_repair.check(candidate, subject(), [fest(*log)], {7: Look(live or read(row(), at=AT))})


def dollars() -> ApiRecipe:
    """The candidate, settling the dollar sign as the recipe it repairs does not."""
    got = RECIPE.validate_json(json.dumps(as_json(moved()) | {'symbols': [{'shown': '$', 'means': 'USD'}]}))
    assert isinstance(got, ApiRecipe)
    return got


def fields(**change: object) -> ApiRecipe:
    return moved().model_copy(update={'fields': moved().fields.model_copy(update=change)})


def with_host(host: str) -> ApiRecipe:
    return moved().model_copy(update={'hosts': (*recipe().hosts, host)})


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
    (lambda: {r.refusal for r in verdict(with_host('www.eventbrite.com')).refusals}, {RepairRefusal.HOSTS_TAKEN}),
    (lambda: {r.refusal for r in verdict(with_host(SITE_CLAIMS[0].host)).refusals}, {RepairRefusal.HOSTS_TAKEN}),
    (
        lambda: {
            r.refusal
            for r in tickets_repair.check(
                moved(), subject(), [fest(read(row()))], {7: Look(read(row(), at=AT), closed='on sale')}
            ).refusals
        },
        {RepairRefusal.CLOSED_MATCHES},
    ),
]


@pytest.mark.parametrize(('refusals', 'expected'), REFUSAL_CASES)
def test_the_check_refuses_a_candidate_for_each_of_its_reasons(
    refusals: Callable[[], set[RepairRefusal]], expected: set[RepairRefusal]
) -> None:
    assert refusals() == expected


def checked(given: object, *fs: Festival) -> tickets_repair.Outcome:
    """The check of a draft of goandance's, on the snapshots of these festivals (7, its read broken, by default), 7's
    page stated as it is unless it is already."""
    if tickets_store.snapshot(7) and not tickets_statement.stated('goandance'):
        _ = state()
    asked = Drafted(site='goandance', hosts=recipe().hosts, prompt=PROMPT)
    got = tickets_repair.judged(asked, text_of(given), fs or [fest(read(row()), broken())])
    assert isinstance(got, tickets_repair.Outcome)
    return got


def refusals(o: tickets_repair.Outcome) -> list[Refusal]:
    return list(o.outcome.reasons) if isinstance(o.outcome, Refused) else []


def test_the_check_refuses_a_draft_its_record_refuses() -> None:
    got = checked({'kind': 'api', 'site': 'goandance'})
    assert [r.refusal for r in refusals(got)] == [RepairRefusal.INVALID]
    assert any('hosts' in x for x in got.errors)


FIND = {'css': 'b', 'attr': None, 'match': None, 'page': False, 'up': None, 'all': False}
SETTINGS: dict[str, object] = {
    'site': 'newsite',
    'hosts': ['tickets.new.example'],
    'reseller': None,
    'widget': {'in': 'html', 'pattern': 'https://shop.new.example/[0-9]+', 'address': '{0}'},
    'visible': False,
    'wait': 1,
    'open': None,
    'closed': None,
    'symbols': [{'shown': '$', 'means': 'USD', 'hosts': None}],
}
NONE_SHOWN = dict.fromkeys(('alt_price', 'alt_amount', 'alt_currency', 'sold_out'), 'not_shown')
PATHS = {
    'key': {'json': 'id', 'match': None},
    'name': {'text': '{name}', 'match': None},
    'price': {'page': '(.+) {id}', 'match': None},
    'amount': {'json': 'price', 'match': None},
    'currency': {'json': 'currency', 'match': None},
    'fee': 'not_shown',
}
API_READS = {'id': 'id=([0-9]+)', 'url': 'https://api.new.example/{id}', 'items': 'tickets'}
EMBEDDED = {'json': 'tickets = (.+);', 'items': 'tickets'}
WHOLE_DRAFTS: dict[str, Mapping[str, object]] = {
    'page': SETTINGS
    | {
        'kind': 'page',
        'row': '.ticket',
        'fields': dict.fromkeys(('key', 'name', 'price', 'amount', 'currency', 'fee'), FIND) | NONE_SHOWN,
    },
    'api': SETTINGS | {'kind': 'api', 'api': API_READS, 'fields': PATHS | NONE_SHOWN},
    'embedded': SETTINGS | {'kind': 'api', 'api': EMBEDDED, 'fields': PATHS | NONE_SHOWN},
    'unreadable': {'kind': 'unreadable', 'reason': 'price_images', 'quote': 'Prices as pictures'},
}
OMITTED = [
    pytest.param(name, at, id=f'{name} {".".join(map(str, at))}')
    for name, whole in WHOLE_DRAFTS.items()
    for at in places(JSON.validate_json(json.dumps(whole)))
]


@pytest.mark.parametrize(('name', 'at'), OMITTED)
def test_a_draft_that_leaves_out_a_field_is_refused_by_its_name(name: str, at: Place) -> None:
    got = tickets_repair.given(text_of(without(JSON.validate_json(json.dumps(WHOLE_DRAFTS[name])), at)))
    assert isinstance(got, tickets_repair.Unfit)
    assert any(re.search(rf'\b{at[-1]}\b', x.removeprefix('draft: ')) for x in got.errors), got.errors


def test_the_drafts_above_give_every_field_of_the_contract() -> None:
    """Each is valid, so gives every field of the records it holds; and between them they hold every one."""
    drafts = [RecipeDraft.model_validate_json(text_of(d)) for d in WHOLE_DRAFTS.values()]
    assert set[object]().union(*(held(d) for d in drafts)) == {RecipeDraft, *records.records_in(RecipeDraft)}


def test_a_contract_whose_field_has_a_default_is_no_contract() -> None:
    class Inner(Record):
        fee: str | None = None

    with pytest.raises(TypeError, match=r'Outer: Inner\.fee has a default'):
        _ = create_model('Outer', __base__=Contract, tickets=(tuple[Inner, ...], ...))


@pytest.mark.parametrize('name', sorted(tickets_store.sites()))
def test_a_draft_of_each_sites_recipe_makes_that_recipe(name: str) -> None:
    """The contract says all a recipe does, and the recipe it makes is the one a file holds, version and all."""
    committed(tickets_store.SITES)
    r = tickets_store.sites()[name].recipe
    match tickets_repair.given(text_of(as_draft(r))):
        case tickets_repair.Given(_, made):
            assert made == r
            assert recipe_version(made) == recipe_version(r)
        case other:
            pytest.fail(f'{other}')


def test_the_check_refuses_an_unreadable_answer_whose_words_are_on_no_page() -> None:
    _ = snapshot()
    got = tickets_repair.unreadable_verdict(
        NoRecipe(kind='unreadable', reason=Unreadable.PRICE_IMAGES, quote='Prices as pictures'), [fest()]
    )
    assert [r.refusal for r in got.refusals] == [RepairRefusal.QUOTE_ABSENT]
    assert got.checked == (Checked(event_id=7, at=AT),)


def disagreements(says: str, api: object = None) -> list[tuple[str | None, str, str | None, str | None]]:
    """What the check says a right recipe reads of festival 7's page otherwise than this statement of it."""
    _ = snapshot(api)
    _ = state(says)
    return [
        (r.ticket, r.field, r.expected, r.read)
        for r in refusals(checked(as_draft(moved())))
        if isinstance(r, Disagrees)
    ]


NO_PRICE = ticket(name='Party', price='not_shown', fee='not_shown', pays='not_shown')


@pytest.mark.parametrize(
    ('says', 'found'),
    [
        (listing(), []),
        (listing(ticket(name='FULL  pass')), []),  # a style may write a name in capitals
        (listing(ticket(name='Full · pass')), []),  # and a page in two places
        (listing(ticket(name='Pass')), [('Pass', 'name', 'Pass', 'Full pass')]),
        (listing(ticket(price='50 + 2 fee, all in')), []),  # more or less of the same line
        (listing(ticket(price='60')), [('Full pass', 'price', '60', '50 + 2 fee')]),
        (listing(ticket(fee='not_shown')), [('Full pass', 'fee', None, '2.00')]),
        (listing(ticket(fee=3)), [('Full pass', 'fee', '3.00', '2.00')]),
        (
            listing(ticket(pays={'amount': 50, 'currency': 'USD'})),
            [('Full pass', 'pays', '50.00 USD', '52.00 EUR')],
        ),
        (listing(ticket(), ticket(name='Party')), [('Party', 'ticket', 'Party', None)]),
        (listing(ticket(), NO_PRICE), []),  # no recipe can read a ticket with no price
        (listing(ticket(sold_out='Sold out')), [('Full pass', 'sold_out', 'Sold out', None)]),
        (listing(ticket(second={'amount': 60, 'currency': 'USD'})), [('Full pass', 'second', '60.00 USD', None)]),
        (
            json.dumps({'page': {'shows': 'closed', 'quote': 'Sales closed'}}),
            [(None, 'shows', 'closed', 'tickets')],
        ),
        (json.dumps({'page': {'shows': 'nothing_listed'}}), [(None, 'shows', 'nothing_listed', 'tickets')]),
    ],
)
def test_the_check_refuses_a_page_read_otherwise_than_it_is_stated_to_show(
    says: str, found: list[tuple[str | None, str, str | None, str | None]]
) -> None:
    assert disagreements(says) == found


def test_the_check_refuses_a_ticket_not_stated() -> None:
    party = TICKET | {'uuid': 'b', 'name': {'text': 'Party'}}
    assert disagreements(listing(), {'tickets': [TICKET, party]}) == [('Party', 'ticket', None, 'Party')]


def test_a_ticket_read_as_sold_out_where_no_words_say_so_is_not_refused() -> None:
    """A page may say it by a class alone, which no reader of its text sees: it is a change, for the admin."""
    _ = snapshot({'tickets': [TICKET | {'stockLeft': 0}]})
    o = checked(as_draft(moved()))
    assert isinstance(o.outcome, Proposed)
    [change] = o.outcome.changes
    assert isinstance(change, TicketChanged)
    assert [(f.field, f.after) for f in change.fields] == [('sold_out', True)]
    shown = tickets_repair.compared([fest(read(row()), broken())], o.looks, o.stated, o.outcome, 'the draft')
    assert "    the page's text has no words for it being sold out" in shown


def test_no_recipe_is_checked_until_its_pages_are_stated(on_site: list[Festival], memory: Memory) -> None:
    _ = snapshot()
    ask_of()
    with pytest.raises(SystemExit, match=r'the pages of 7 show is not stated.*recipe state goandance --festival 7'):
        tickets_repair.cmd_fill(memory(), 'goandance', text_of(as_draft(moved())))
    asked = tickets_repair.state_path('goandance').read_text(encoding='utf-8')
    assert asked.startswith(prompt.current('page_statement').text)
    assert '"festival": "Fest"' in asked
    assert 'Tickets on sale' in asked
    assert tickets_store.repairs('goandance') == []


def test_a_page_whose_text_changed_is_to_be_stated_again() -> None:
    _ = snapshot()
    _ = state()
    assert set(tickets_statement.stated('goandance')) == {7}
    _ = snapshot(text=HTML + '<p>New prices</p>')
    assert tickets_statement.stated('goandance') == {}


def test_every_repair_refusal_is_reached() -> None:
    """The cases above, the record's, what its pages are stated to show, the quote's and a person's."""
    reached = {r for _, expected in REFUSAL_CASES for r in expected}
    assert reached | {
        RepairRefusal.INVALID,
        RepairRefusal.TOO_LONG,
        RepairRefusal.DISAGREES,
        RepairRefusal.QUOTE_ABSENT,
        RepairRefusal.PERSON,
    } == set(RepairRefusal)


# ---- the trial: a fee its recipe matched with its currency

WORLDTICKETS = 'https://worldtickets.es/es/events/open-summer-festival-2027'
TEXTS = [  # what each ticket of the page shows, by the css that finds it, as Chromium gives its text
    {
        '[data-ticket]': '019feb57-c7be-7057-a0c0-dd8d950f43c9',
        'div.text-lg.font-bold': 'FULL PASS',
        'div.text-xl.font-semibold': '80,00 € / ud',
        'div.mt-1.text-sm': '82,80 € con gastos de gestión (2,80 €)',
    },
    {
        '[data-ticket]': '01a01ef0-b75a-72fa-9200-d68afede329d',
        'div.text-lg.font-bold': 'FULL PASS VIP',
        'div.text-xl.font-semibold': '160,00 € / ud',
        'div.mt-1.text-sm': '165,60 € con gastos de gestión (5,60 €)',
    },
]
WITH_CURRENCY, ALONE = r'\(([\d.,]+\s*€)\)', r'\(([\d.,]+)'


@pytest.fixture
def worldtickets(on_site: list[Festival], monkeypatch: pytest.MonkeyPatch) -> list[Festival]:
    """Festival 7 on worldtickets, whose page is kept; its rows as pipeline/rows.js reads them from what it shows."""
    on = tickets_store.sites()['worldtickets']
    articles = f'{WORLDTICKETS}/articles'

    def browsed(url: str, r: PageRecipe, *_: object, **__: object) -> Shown:
        def found(texts: dict[str, str], f: Find | None) -> str | None:
            shown = texts.get(f.css or '', ' '.join(texts.values())) if f else None  # no css: the whole row
            m = re.search(f.match, shown) if f and f.match and shown is not None else None
            return (m[1] if m else None) if f and f.match else shown

        read_ = [{k: found(t, f) for k, f in r.fields.named()} | {'': '\n'.join(t.values())} for t in TEXTS]
        return 200, 'Open Summer Festival', read_, ''

    monkeypatch.setattr(tickets_reading, 'browsed', browsed)
    folder = data('') / 'kept'
    folder.mkdir()
    _ = (folder / 'fetched-0.html').write_text(f'<a href="{articles}">Entradas</a>', encoding='utf-8')
    _ = (folder / 'page.har').write_text('{}', encoding='utf-8')
    _ = (folder / 'page.txt').write_text('\n'.join(x for t in TEXTS for x in t.values()), encoding='utf-8')
    kept = Snapshot(
        event_id=7,
        at=AT,
        page=WORLDTICKETS,
        recipe=on.version,
        fetched=(Fetched(url=WORLDTICKETS, status=200, file='fetched-0.html'),),
        address=articles,
        visible=False,
    )
    _ = tickets_store.keep(kept, folder)
    on_site[0] = dataclasses.replace(on_site[0], page=KnownPage(WORLDTICKETS, on))
    ask_of('worldtickets', on.recipe.hosts)
    _ = state(both_tickets(), site='worldtickets')
    return on_site


def both_tickets(*, fee_stated: bool = True) -> str:
    """The page's two tickets, as a reader states them who sees their fees, or misses them."""

    def one(name: str, price: str, base: float, fee: float) -> dict[str, object]:
        pays = {'amount': base + fee if fee_stated else base, 'currency': 'EUR'}
        return ticket(name=name, price=price, fee=fee if fee_stated else 'not_shown', pays=pays)

    return listing(one('FULL PASS', '80,00 €', 80, 2.8), one('FULL PASS VIP', '160,00 €', 160, 5.6))


def worldtickets_draft(fee_match: str) -> dict[str, Json]:
    """The trial's draft, its fee read by this match."""
    r = tickets_store.sites()['worldtickets'].recipe
    assert isinstance(r, PageRecipe)
    fee = Find(css='div.mt-1.text-sm', attr=None, match=fee_match)

    return as_draft(r.model_copy(update={'fields': r.fields.model_copy(update={'fee': fee})}))


@pytest.mark.parametrize('fee_stated', [True, False])
def test_a_fee_matched_with_its_currency_is_refused_naming_the_fee(
    worldtickets: list[Festival], memory: Memory, capsys: pytest.CaptureFixture[str], *, fee_stated: bool
) -> None:
    """The amount would read 80.00 where a buyer pays 82.80, with no word of it."""
    _ = state(both_tickets(fee_stated=fee_stated), site='worldtickets')
    given = worldtickets_draft(WITH_CURRENCY)
    with pytest.raises(SystemExit, match='nothing written'):
        tickets_repair.cmd_fill(memory(), 'worldtickets', text_of(given))
    out = capsys.readouterr().out
    assert '"fault": "not_a_number"' in out
    assert '"field": "fee"' in out
    assert '2,80 €' in out
    assert not tickets_repair.draft_path('worldtickets').exists()


def test_a_fee_matched_as_its_number_alone_passes(
    worldtickets: list[Festival], memory: Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets_repair.cmd_fill(memory(), 'worldtickets', text_of(worldtickets_draft(ALONE)))
    out = capsys.readouterr().out
    assert "read 'FULL PASS': price '80,00 € / ud', fee 2.80, a buyer pays 82.80 EUR" in out
    assert "read 'FULL PASS VIP': price '160,00 € / ud', fee 5.60, a buyer pays 165.60 EUR" in out
    assert tickets_repair.draft_path('worldtickets').exists()


def test_a_fee_stated_that_its_recipe_ignores_is_refused(
    worldtickets: list[Festival], memory: Memory, capsys: pytest.CaptureFixture[str]
) -> None:
    given = worldtickets_draft(ALONE)
    fields = given['fields']
    assert isinstance(fields, dict)
    with pytest.raises(SystemExit, match='nothing written'):
        tickets_repair.cmd_fill(memory(), 'worldtickets', text_of(given | {'fields': fields | {'fee': 'not_shown'}}))
    out = capsys.readouterr().out
    assert '"ticket": "FULL PASS", "field": "fee", "expected": "2.80", "read": null' in out
    assert '"ticket": "FULL PASS", "field": "pays", "expected": "82.80 EUR", "read": "80.00 EUR"' in out


def as_read(fee: float | None) -> Read:
    """Festival 7's latest read, of the page's two tickets, their prices as it shows them, with this fee each."""
    on = tickets_store.sites()['worldtickets']
    rows = [
        row(t['[data-ticket]'], t['div.text-lg.font-bold'], base + (fee or 0) * n, t['div.text-xl.font-semibold'])
        for n, (t, base) in enumerate(zip(TEXTS, (80.0, 160.0), strict=True), 1)
    ]
    got = [r.model_copy(update={'fee': fee and fee * n}) for n, r in enumerate(rows, 1)]
    return read(*got, version=on.version).model_copy(update={'page': WORLDTICKETS})


def changed(fs: list[Festival], given: Mapping[str, Json], fee: float | None) -> list[Change]:
    """What a draft of worldtickets' that passes changes, after a latest read with this fee."""
    fs[0] = dataclasses.replace(fs[0], log=(as_read(fee), broken()))
    o = tickets_repair.judged(tickets_repair.asked_of('worldtickets'), text_of(given), fs)
    assert isinstance(o, tickets_repair.Outcome)
    assert isinstance(o.outcome, Proposed), tickets_repair.findings(o)
    return list(o.outcome.changes)


def no_fee() -> dict[str, Json]:
    """A draft that reads no fee, held to readers who both missed it, though the page shows it."""
    _ = state(both_tickets(fee_stated=False), site='worldtickets')
    given = worldtickets_draft(ALONE)
    fields = given['fields']
    assert isinstance(fields, dict)
    fields['fee'] = 'not_shown'
    return given


def test_the_fee_read_as_the_latest_read_had_it_changes_nothing(worldtickets: list[Festival]) -> None:
    assert changed(worldtickets, worldtickets_draft(ALONE), 2.8) == []


def test_a_fee_neither_read_nor_stated_is_a_change_naming_the_money(worldtickets: list[Festival]) -> None:
    """The latest read had lost it too, so nothing else differs."""
    found = changed(worldtickets, no_fee(), None)
    assert [(c.name, c.amounts) for c in found if isinstance(c, MoneyUnread)] == [
        ('FULL PASS', ('82,80', '2,80')),
        ('FULL PASS VIP', ('165,60', '5,60')),
    ]
    assert len(found) == 2


def setting(**change: Json) -> dict[str, Json]:
    given = worldtickets_draft(ALONE)
    given.update(change)
    return given


@pytest.mark.parametrize(
    ('given', 'setting_'),
    [
        (lambda: setting(open='a[href]'), 'open'),
        (lambda: setting(wait=60), 'wait'),
        (lambda: setting(closed='Venta cerrada'), 'closed'),
        (lambda: setting(visible=True), 'visible'),
        (lambda: setting(reseller='Someone'), 'reseller'),
        (lambda: setting(hosts=['worldtickets.es', 'www.worldtickets.es', 'shop.worldtickets.es']), 'hosts'),
        (lambda: setting(widget={'in': 'html', 'pattern': 'https://[^"]+/articles', 'address': '{0}'}), 'widget'),
    ],
)
def test_each_setting_that_differs_is_a_change(
    worldtickets: list[Festival], given: Callable[[], dict[str, Json]], setting_: str
) -> None:
    [found] = changed(worldtickets, given(), 2.8)
    assert isinstance(found, SettingChanged)
    assert found.setting == setting_


@pytest.mark.parametrize('name', [n for n in Row.model_fields if n != 'key'])
def test_each_field_of_a_row_that_differs_is_a_change(name: str) -> None:
    """Whatever fields a row has: one that is added is compared with no more said."""
    old = row().model_copy(update={'alt_price': '60 $', 'alt_amount': 60.0, 'alt_currency': 'USD'})
    value = cast('str | float | bool', getattr(old, name))
    other = True if isinstance(value, bool) else 'other' if isinstance(value, str) else 1.0
    [found] = tickets_repair.read_changes(7, read(old.model_copy(update={name: other}), at=AT), read(old))
    assert isinstance(found, TicketChanged)
    assert [(f.field, f.before, f.after) for f in found.fields] == [(name, value, other)]


def test_a_closed_pattern_a_page_with_tickets_matches_is_refused(worldtickets: list[Festival]) -> None:
    o = tickets_repair.judged(tickets_repair.asked_of('worldtickets'), text_of(setting(closed='.')), worldtickets)
    assert isinstance(o, tickets_repair.Outcome)
    assert [r.refusal for r in refusals(o)] == [RepairRefusal.CLOSED_MATCHES]


@pytest.mark.parametrize(
    'address', ['https://example.com/?leak={0}', 'https://worldtickets.es@example.com/', '{1}.example.com/']
)
def test_an_address_built_elsewhere_is_no_read_and_the_draft_is_told(
    worldtickets: list[Festival], address: str
) -> None:
    given = setting(widget={'in': 'html', 'pattern': '(https://worldtickets[.]es)/.*/articles', 'address': address})
    o = tickets_repair.judged(tickets_repair.asked_of('worldtickets'), text_of(given), worldtickets)
    assert isinstance(o, tickets_repair.Outcome)
    [refused] = refusals(o)
    assert isinstance(refused, NotRead)
    assert [f.fault for f in refused.faults] == [LayoutFault.ADDRESS_ELSEWHERE]


def test_every_recipe_builds_its_addresses_on_its_hosts() -> None:
    """Each address a logged read built is one its site's recipe, as it is now, may read."""
    committed(tickets_store.LOG)
    known = tickets_store.sites()
    addresses = {
        (e.recipe.split('@')[0], e.url)
        for i in tickets_store.stems(tickets_store.LOG, 'jsonl')
        for e in tickets_store.log(i)
        if e.url and e.url != e.page
    }
    assert {name for name, _ in addresses} >= {'billetweb', 'eventbrite', 'goandance', 'salsero', 'weezevent'}
    for name, url in addresses:
        assert tickets_reading.built(url, known[name].recipe) == url


def test_a_pattern_that_never_ends_is_stopped_and_told_to_the_drafter(
    asked_site: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a process of its own, killed at its time: a page with no event id, on which the closed pattern backtracks."""
    _ = snapshot(text=HTML + 'word ' * 40, opened=True)
    monkeypatch.setattr(bounded, 'run', RUN)
    monkeypatch.setattr(tickets_replay, 'REPLAY_S', 4)
    api = recipe().api
    assert isinstance(api, Api)
    endless = moved().model_copy(update={'api': api.model_copy(update={'id': 'none'}), 'closed': r'(\w+\s?)+#'})
    client = Client(reply(as_draft(endless)), message('', 'max_tokens'))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert 'too_long (reading a page by it took longer than a read may, and was stopped)' in told(client, 1)
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Refused)
    assert entry.outcome.reasons == (TooLong(refusal=RepairRefusal.TOO_LONG, event_id=7, seconds=recipe().wait + 4),)


def on_the_web(monkeypatch: pytest.MonkeyPatch) -> None:
    """Festival 7's page and its API's answer, as plain requests get them."""

    def get(url: str, **_: object) -> SimpleNamespace:
        return SimpleNamespace(
            status_code=200, text={PAGE: HTML + ' On sale', API: json.dumps({'tickets': [TICKET]})}[url]
        )

    monkeypatch.setattr('curl_cffi.requests.get', get)


def test_a_live_read_is_kept_always_or_once_it_breaks_its_recipe(monkeypatch: pytest.MonkeyPatch) -> None:
    on_the_web(monkeypatch)
    left = tickets_replay.live(moved(), 7, PAGE, 'broken')
    assert isinstance(left, Look)
    assert (left.entry.status, left.kept, tickets_store.snapshot(7)) == (Status.READ, None, None)
    broke = tickets_replay.live(recipe(), 7, PAGE, 'broken')
    assert isinstance(broke, Look)
    assert broke.entry.status == Status.LAYOUT_BROKEN
    assert broke.kept is not None
    kept = tickets_replay.live(moved(), 7, PAGE, 'always')
    assert isinstance(kept, Look)
    assert kept.kept is not None
    assert (kept.kept / 'fetched-1.html').exists()


@pytest.mark.parametrize(('closed', 'words'), [('On sale', 'On sale'), ('stockLeft', None), ('Suspended', None)])
def test_a_closed_pattern_is_held_to_the_page_not_to_its_apis_answer(
    monkeypatch: pytest.MonkeyPatch, closed: str, words: str | None
) -> None:
    on_the_web(monkeypatch)
    look = tickets_replay.live(moved().model_copy(update={'closed': closed}), 7, PAGE, 'always')
    assert isinstance(look, Look)
    assert look.closed == words
    again = tickets_replay.replay(moved().model_copy(update={'closed': closed}), *not_none(tickets_store.snapshot(7)))
    assert isinstance(again, Look)
    assert again.closed == words


def test_a_live_read_that_never_ends_rejects_the_proposal(proposed: Reader, monkeypatch: pytest.MonkeyPatch) -> None:
    def live(*_: object) -> tickets_replay.TimedOut:
        return tickets_replay.TimedOut(190)

    monkeypatch.setattr(tickets_replay, 'live', live)
    with pytest.raises(SystemExit, match='its live reads reject the proposal'):
        tickets_repair.cmd_accept(proposed, 'goandance', 'admin')
    rejected = tickets_store.repairs('goandance')[-1].outcome
    assert isinstance(rejected, Rejected)
    assert rejected.reasons == (TooLong(refusal=RepairRefusal.TOO_LONG, event_id=7, seconds=190),)


def test_a_pattern_that_is_none_is_a_fault_of_its_recipe() -> None:
    _ = snapshot()
    api = recipe().api
    assert isinstance(api, Api)
    [refused] = refusals(checked(as_draft(moved().model_copy(update={'api': api.model_copy(update={'id': '('})}))))
    assert isinstance(refused, NotRead)
    assert [f.fault for f in refused.faults] == [LayoutFault.SELECTOR_ERROR]


def test_pages_kept_by_a_draft_are_then_to_be_stated(
    on_site: list[Festival], memory: Memory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A site whose pages plain requests read, and none is kept, is drafted before it is stated."""
    tickets_repair.cmd_draft(memory(), 'goandance', ())

    def live(recipe: Recipe, event_id: int, page: str, keep: tickets_replay.Keep) -> Look:
        assert keep == 'always'
        return Look(read(row(), at=AT), kept=snapshot())

    monkeypatch.setattr(tickets_replay, 'live', live)
    tickets_repair.cmd_snapshot(memory(), 'goandance', text_of(as_draft(moved())))
    assert 'what the pages of 7 show is not stated' in capsys.readouterr().out
    tickets_repair.cmd_state(memory(), 'goandance', (), 7, listing())
    tickets_repair.cmd_fill(memory(), 'goandance', text_of(as_draft(moved())))
    assert tickets_repair.draft_path('goandance').exists()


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


LATER = BEFORE + dt.timedelta(days=1)


def closed(notice: str) -> Read:
    return Read.model_validate(read(at=AT).model_dump() | {'status': Status.CLOSED, 'notice': notice})


CHANGE_CASES: list[tuple[Callable[[], tickets_repair.Verdict], set[RepairChange]]] = [
    (lambda: verdict(moved(), read(row(amount=62.0, price='60 + 2 fee'), at=AT)), {RepairChange.TICKET_CHANGED}),
    (lambda: verdict(moved(), read(row(), at=AT), log=(read(row(), row('b')), broken())), {RepairChange.TICKETS_GONE}),
    (lambda: verdict(moved(), read(row(), row('b'), at=AT)), {RepairChange.NEW_TICKETS}),
    (lambda: verdict(moved(), log=(broken(),)), {RepairChange.NEW_TICKETS}),
    (lambda: verdict(moved(), log=(read(row()), read(at=LATER), broken())), {RepairChange.NEW_TICKETS}),
    (lambda: verdict(moved(), read(row('z'), at=AT)), {RepairChange.KEYS_ALL_NEW}),
    (lambda: verdict(moved(), closed('Sales closed')), {RepairChange.LISTS_NONE}),
    (lambda: verdict(moved(), read(at=AT)), {RepairChange.LISTS_NONE}),
    (lambda: verdict(moved(), read(at=AT), log=(broken(),)), {RepairChange.LISTS_NONE}),
    (lambda: verdict(moved(), read(at=AT), log=(read(row()), read(at=LATER), broken())), set()),
    (lambda: verdict(moved().model_copy(update={'wait': 5})), {RepairChange.SETTING_CHANGED}),
    (
        lambda: tickets_repair.check(
            moved(), subject(), [fest(read(row()), broken())], {7: Look(read(row(), at=AT), ('50 € + 2 €, 9 €',))}
        ),
        {RepairChange.MONEY_UNREAD},
    ),
    (
        lambda: tickets_repair.check(
            moved(), Subject('goandance', None, recipe().hosts), [fest(broken())], {7: Look(read(row(), at=AT))}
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
    got = Drafted.model_validate_json(tickets_repair.asked_path('newsite').read_bytes())
    assert (got.site, got.hosts) == ('newsite', ('tickets.new.example',))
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

    def down(recipe: Recipe, event_id: int, page: str, keep: tickets_replay.Keep) -> Look:
        version = recipe_version(recipe)
        return Look(Failed(at=AT, page=page, recipe=version, url=page, http=http, status=failed, why='no answer'))

    monkeypatch.setattr(tickets_replay, 'live', down)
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
    elsewhere = as_draft(moved().model_copy(update={'api': moved().api.model_copy(update={'url': v2})}))
    draft(elsewhere)
    with pytest.raises(SystemExit, match=r'api/v2/.*\n.*recipe snapshot goandance < DRAFT'):
        tickets_repair.cmd_fill(memory(), 'goandance', text_of(elsewhere))
    with pytest.raises(SystemExit, match=r'api/v2/.*\n.*recipe snapshot goandance < pipeline/.*recipe-goandance.json'):
        tickets_repair.cmd_propose(memory(), 'goandance', 'agent')
    assert tickets_store.repairs('goandance') == []


def test_a_new_sites_draft_is_checked_on_the_hosts_it_was_drafted_for(on_site: list[Festival], memory: Memory) -> None:
    on_site[0] = dataclasses.replace(on_site[0], page=KnownPage('https://tickets.new.example/fest', None))
    _ = snapshot(text=HTML + '<p>Prices in your currency</p>')
    db = memory()
    tickets_repair.cmd_draft(db, 'newsite', ('tickets.new.example',))
    path = tickets_repair.draft_path('newsite')
    _ = path.write_text(text_of({'kind': 'api', 'site': 'newsite'}), encoding='utf-8')
    with pytest.raises(SystemExit, match='refused'):
        tickets_repair.cmd_propose(db, 'newsite', 'agent')
    _ = path.write_text(
        text_of({'kind': 'unreadable', 'reason': 'visitor_currency', 'quote': 'Prices in your currency'}),
        encoding='utf-8',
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
    draft({'kind': 'api', 'site': 'goandance'})
    with pytest.raises(SystemExit, match='the repair that waits for a person still waits'):
        tickets_repair.cmd_propose(db, 'goandance', 'agent')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.REFUSED
    assert tickets_repair.proposal_path('goandance').exists()
    assert audit.repairs_refused() == []
    assert waits() == Waiting.RECIPE_REVIEW
    _ = replayed_live(monkeypatch)
    tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.ACCEPTED


def test_a_repair_is_made_by_an_agent_the_admin_or_a_model() -> None:
    assert [tickets_repair.maker(b) for b in ('agent', 'admin', 'claude-opus-5-5')] == [
        'agent',
        'admin',
        Model.CLAUDE_OPUS_5_5,
    ]
    with pytest.raises(SystemExit, match='--by someone: agent, admin, or one of the models'):
        _ = tickets_repair.maker('someone')


LIVE = {7: Look(read(row(), at=AT))}
A_CHANGE = (SettingChanged(change=RepairChange.SETTING_CHANGED, setting='wait', before=1, after=5),)


@pytest.mark.parametrize('by', ['agent', *Model])
@pytest.mark.parametrize(
    ('changes', 'stated', 'why'),
    [
        ((), lambda: (state(),), None),
        (A_CHANGE, lambda: (state(),), 'it changes what the site reads'),
        ((), lambda: (state(by='agent'),), 'no two readers say what its pages show'),
        ((), tuple[StatedPage, ...], 'no two readers say what its pages show'),
        ((), lambda: (state(listing(ticket(fee=3))),), 'a page reads otherwise live than its readers say'),
    ],
    ids=['as two readers say', 'a change', "an agent's word", 'none stated', 'read otherwise'],
)
def test_the_admin_accepts_any_repair_an_agent_or_a_model_only_one_as_two_readers_say_that_changes_nothing(
    by: Maker, changes: tuple[Change, ...], stated: Callable[[], tuple[StatedPage, ...]], why: str | None
) -> None:
    _ = snapshot()
    assert tickets_repair.for_the_admin(by, changes, stated(), LIVE) == why
    assert tickets_repair.for_the_admin('admin', changes, stated(), LIVE) is None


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


def test_a_recipe_held_to_an_agents_own_word_waits_for_the_admin(
    on_site: list[Festival], memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whoever stated the page and drafted the recipe, nothing changed: still no other reader says so."""
    _ = snapshot()
    db = memory()
    tickets_repair.cmd_state(db, 'goandance', (), 7, listing())
    draft(as_draft(moved()))
    tickets_repair.cmd_propose(db, 'goandance', 'agent')
    _ = replayed_live(monkeypatch)
    for by in ('agent', Model.CLAUDE_OPUS_5_5):
        with pytest.raises(SystemExit, match='waits for the admin: no two readers say what its pages show'):
            tickets_repair.cmd_accept(db, 'goandance', by)
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.PROPOSED
    tickets_repair.cmd_accept(db, 'goandance', 'admin')
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.ACCEPTED


def test_a_change_waits_for_the_admin(
    proposed: Reader, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A read whose tickets are all new is a change: an agent's accept shows it and records nothing; the admin's
    accepts it."""
    keys_all_new(proposed, monkeypatch)
    before = site()
    with pytest.raises(SystemExit, match='this waits for the admin: it changes what the site reads'):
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
    assert out.splitlines()[1:-1] == [
        'goandance: passes, with 1 change, each below:',
        '',
        'Fest (7)',
        f'  ticket page: {PAGE}',
        f'  snapshot: {kept} (no page.txt: its pages were fetched, not opened)',
        (
            '  keys_all_new (the candidate reads none of the tickets the latest read saw: a new set of '
            'tickets, or the wrong part of the page — the person judges from the names): {"event_id": 7, '
            '"gone": ["a"], "keys": ["z"]}'
        ),
        '',
        '  Pass',
        "    claude-opus-5-5 and claude-sonnet-5-5 say: 'Full pass': price '50', fee 2.00, a buyer pays 52.00 EUR",
        "    the proposal, live, reads: 'Pass': price '50 + 2 fee', fee 2.00, a buyer pays 52.00 EUR",
        f'    latest read, {BEFORE:%Y-%m-%d}: no ticket by its key',
        '',
        '  no longer read:',
        "    'Full pass': price '50 + 2 fee', fee 2.00, a buyer pays 52.00 EUR",
    ]


def test_each_ticket_is_shown_as_its_row_says_it_is_stated_read_and_was(worldtickets: list[Festival]) -> None:
    worldtickets[0] = dataclasses.replace(worldtickets[0], log=(as_read(None), broken()))
    o = tickets_repair.judged(tickets_repair.asked_of('worldtickets'), text_of(worldtickets_draft(ALONE)), worldtickets)
    assert isinstance(o, tickets_repair.Outcome)
    out = tickets_repair.compared(worldtickets, o.looks, o.stated, cast('Proposed', o.outcome), 'the draft')
    at = out.index('  FULL PASS')
    assert out[at + 1 : at + 6] == [
        f'    on the page: {" ".join(TEXTS[0].values())}',
        "    claude-opus-5-5 and claude-sonnet-5-5 say: 'FULL PASS': price '80,00 €', fee 2.80, a buyer pays 82.80 EUR",
        "    the draft reads: 'FULL PASS': price '80,00 € / ud', fee 2.80, a buyer pays 82.80 EUR",
        f"    latest read, {BEFORE:%Y-%m-%d}: 'FULL PASS': price '80,00 € / ud', fee none, a buyer pays 80.00 EUR",
        '',
    ]


# ---- a model's draft

ASKED_COST = spend.usd(tickets_repair.MODEL, spend.Used(INPUT_TOKENS, OUTPUT_TOKENS))


@pytest.fixture
def asked_site(on_site: list[Festival], memory: Memory) -> Reader:
    """goandance, festival 7's page kept as a browser opened it and stated by two models, to ask for a draft of; the
    rates its cost is in."""
    committed(Rate.FILE)
    _ = snapshot(opened=True)
    _ = state()
    return memory()


def reply(given: object, written: int = 0, read: int = 0) -> Message:
    return calling('fill_recipe', {'draft': given}, written, read)


def told(client: Client, n: int) -> str:
    """What a client's request n, from 0, says of the draft before it, as the result of its call."""
    match client.messages.asked[n][-1]['content']:
        case [{'type': 'tool_result', 'tool_use_id': 'toolu_test', 'is_error': True, 'content': str(text)}]:
            return text
        case other:
            pytest.fail(f'no tool result: {other}')


def nowhere() -> dict[str, Json]:
    """A draft the check refuses: it reads the tickets where the API lists none."""
    return as_draft(moved().model_copy(update={'api': moved().api.model_copy(update={'items': 'nowhere'})}))


def asked_nothing_else() -> None:
    """Asking wrote no recipe, and logged no read."""
    assert site().recipe == recipe()
    assert tickets_store.log(7) == []


def test_a_model_is_asked_the_question_a_draft_answers_and_its_answer_is_proposed(
    asked_site: Reader, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets_repair.cmd_draft(asked_site, 'goandance', ())
    question = tickets_repair.prompt_path('goandance').read_text(encoding='utf-8')
    client = Client(reply(as_draft(moved())))
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    [[message_]], [request] = client.messages.asked, client.messages.requests
    match message_['content']:
        case [{'type': 'text', 'text': str(text), 'cache_control': {'type': 'ephemeral'}}]:  # and all before it, cached
            assert question.endswith(f'======== the message ========\n\n{text}\n')
        case other:
            pytest.fail(f'{other}')
    p = prompt.current('recipe_repair')
    assert (request['model'], request['system']) == (Model.CLAUDE_OPUS_5_5, p.system)
    [entry] = tickets_store.repairs('goandance')
    assert entry.outcome == Proposed(repair=Repair.PROPOSED, candidate=recipe_version(moved()), changes=())
    assert (entry.by, entry.prompt) == (Model.CLAUDE_OPUS_5_5, p.hash)
    assert prompt.asked(entry.prompt) == p.text
    assert [(s.step, s.model, s.usd) for s in Spent.read()] == [('recipe_repair', Model.CLAUDE_OPUS_5_5, ASKED_COST)]
    assert waits() == Waiting.RECIPE_REVIEW
    assert not tickets_repair.draft_path('goandance').exists()
    asked_nothing_else()
    out = capsys.readouterr().out.splitlines()
    assert 'goandance: recipe_repair, claude-opus-5-5: 6,000 tokens in, 2,000 out, $0.0640' in out
    assert 'goandance: $0.06 spent asking models' in out
    assert 'goandance: passes, changing nothing' in out


def test_a_refused_draft_is_asked_for_again_with_its_errors(asked_site: Reader) -> None:
    refused = reply(nowhere())
    client = Client(refused, reply(as_draft(moved())))
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    first, second = client.messages.asked
    assert second[: len(first)] == first  # nothing before it changes, so the page is read from the cache
    assert second[len(first)] == {'role': 'assistant', 'content': refused.content}
    assert client.messages.requests[0] == client.messages.requests[1]
    assert 'not_read (' in told(client, 1)
    assert '"fault": "no_tickets"' in told(client, 1)
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.PROPOSED]
    assert len(Spent.read()) == 2
    assert not tickets_repair.given_path('goandance').exists()


def test_the_requests_after_the_first_are_charged_the_page_as_read_from_the_cache(asked_site: Reader) -> None:
    client = Client(reply(nowhere(), written=100_000), reply(as_draft(moved()), read=100_000))
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    first, second = Spent.read()
    assert first.input_tokens == second.input_tokens == 100_000 + INPUT_TOKENS
    assert first.usd == pytest.approx(ASKED_COST + 0.50)
    assert second.usd == pytest.approx(ASKED_COST + 0.02)


def test_a_draft_its_record_refuses_is_told_what_the_record_says(asked_site: Reader) -> None:
    bad = as_draft(moved()) | {'closed': '('}
    client = Client(reply(bad), 'Here is why.', reply({k: v for k, v in bad.items() if k != 'wait'}))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert 'invalid (its record refuses the candidate recipe)' in told(client, 1)
    assert "'(' is no regular expression" in told(client, 1)
    assert 'no tool was called' in str(client.messages.asked[2][-1]['content'])  # a reply that only talks
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Refused)
    [invalid] = entry.outcome.reasons
    assert isinstance(invalid, Invalid)
    assert [(e.loc[-1], e.type) for e in invalid.errors] == [('wait', 'missing')]


def test_a_draft_refused_at_every_request_is_recorded_refused(asked_site: Reader) -> None:
    client = Client(*[reply(nowhere())] * (tickets_repair.CALLS + 1))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert len(client.messages.asked) == tickets_repair.CALLS == 3
    entries = tickets_store.repairs('goandance')
    assert [(e.outcome.repair, e.by) for e in entries] == [(Repair.REFUSED, Model.CLAUDE_OPUS_5_5)]
    assert waits() == Waiting.RECIPE_FIX
    assert not tickets_repair.draft_path('goandance').exists()  # only a draft that passes is one
    assert tickets_repair.given_path('goandance').exists()  # what an agent corrects
    asked_nothing_else()


def test_a_repair_that_waits_is_not_asked_about(proposed: Reader) -> None:
    client = Client()
    for again in (False, True):
        with pytest.raises(SystemExit, match=r'a repair waits for a person .*nothing asked: settle it first'):
            tickets_repair.cmd_ask(proposed, 'goandance', (), client, again=again)
    assert client.messages.asked == client.messages.counted == []


def test_a_recipe_a_model_was_asked_about_is_asked_about_again_only_when_told_to(asked_site: Reader) -> None:
    client = Client(*[reply(nowhere())] * tickets_repair.CALLS, reply(as_draft(moved())))
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    with pytest.raises(SystemExit, match=r'models were asked about this recipe by this prompt .*: refused.* --again$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert (len(client.messages.asked), len(tickets_store.repairs('goandance'))) == (tickets_repair.CALLS, 1)
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client, again=True)
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.PROPOSED
    assert tickets.parser().parse_args(['recipe', 'ask', 'goandance', '--again'], namespace=tickets.Args()).again


def no_verdict() -> str:
    """Why the one repair recorded of goandance is that no draft could be checked."""
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, NoVerdict)
    assert (entry.by, prompt.asked(entry.prompt)) == (Model.CLAUDE_OPUS_5_5, prompt.current('recipe_repair').text)
    assert waits() == Waiting.RECIPE_FIX
    return entry.outcome.why


@pytest.mark.parametrize(
    ('replies', 'why'),
    [
        (('First.', 'Second.', 'Third.'), 'checker: no tool was called'),
        ((message('', 'max_tokens'),), 'truncated: stopped on max_tokens'),
        ((Cut(status_error(500), started=True),), 'transient: API error 500'),
    ],
)
def test_an_asking_paid_for_that_gave_no_draft_is_recorded(
    asked_site: Reader, replies: tuple[str | Message | Cut, ...], why: str
) -> None:
    with pytest.raises(SystemExit, match=f'gave no draft to check: {why}.*; recorded no_verdict$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(*replies))
    assert no_verdict().startswith(why)


@pytest.mark.parametrize('stop', [KeyboardInterrupt(), SystemExit('7: no browser would start')])
def test_an_asking_stopped_once_paid_for_is_recorded(
    asked_site: Reader, monkeypatch: pytest.MonkeyPatch, stop: BaseException
) -> None:
    def replay(*_: object) -> Look:
        raise stop

    monkeypatch.setattr(tickets_replay, 'replay', replay)
    with pytest.raises(type(stop)):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(reply(as_draft(moved()))))
    assert no_verdict().startswith(type(stop).__name__)


def test_an_asking_that_cost_nothing_records_nothing(asked_site: Reader) -> None:
    client = Client(Cut(status_error(401), started=False))
    with pytest.raises(SystemExit, match=r'gave no draft to check: structural: .*; nothing recorded$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert Spent.read() == []
    assert tickets_store.repairs('goandance') == []


@pytest.mark.parametrize(('written', 'asked'), [(100_000, 3), (150_000, 1)])
def test_no_request_is_made_that_could_take_the_asking_past_its_limit(
    asked_site: Reader, capsys: pytest.CaptureFixture[str], written: int, asked: int
) -> None:
    """Each could write its tokens to the cache again, and reply as long as it may: of 100,000, $0.82, after $0.56 and
    $0.08; of 150,000, $1.07, after $0.81."""
    replies = [reply(nowhere(), written=written), *[reply(nowhere(), read=written)] * 2]
    client = Client(*replies)
    client.messages.count = written
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert len(client.messages.asked) == asked
    assert all(r['max_tokens'] == 16_000 for r in client.messages.requests)
    assert ('no more drafts asked for: budget: $0.81 spent, and a request' in capsys.readouterr().out) == (asked == 1)
    assert sum(r.usd for r in Spent.read()) <= tickets_repair.MOST_USD
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.REFUSED]


def test_a_models_unreadable_answer_is_held_to_its_quote(asked_site: Reader) -> None:
    absent, there = (
        {'kind': 'unreadable', 'reason': 'price_images', 'quote': q} for q in ('Prices as pictures', 'Tickets on sale')
    )
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(*[reply(absent)] * tickets_repair.CALLS))
    refused = tickets_store.repairs('goandance')[-1].outcome
    assert isinstance(refused, Refused)
    assert [r.refusal for r in refused.reasons] == [RepairRefusal.QUOTE_ABSENT]
    tickets_repair.cmd_ask(asked_site, 'goandance', (), Client(reply(there)), again=True)
    assert tickets_store.repairs('goandance')[-1].outcome.repair == Repair.UNREADABLE


def nothing_asked(client: Client) -> None:
    """No request was made, and nothing kept of the question: no draft, repair or archived prompt."""
    assert client.messages.asked == []
    assert tickets_store.repairs('goandance') == []
    assert not tickets_repair.draft_path('goandance').exists()
    assert {p.stem for p in data(prompt.ASKED).glob('*')} == {prompt.current('page_statement').hash}  # asked_site's
    asked_nothing_else()


def test_a_spent_budget_asks_nothing_and_records_nothing(asked_site: Reader) -> None:
    _ = spend.record('prices', Model.CLAUDE_OPUS_5_5, spend.Used(0, 6_000_000))  # $120
    client = Client()
    with pytest.raises(SystemExit, match=r'gave no draft to check: budget: .*; nothing recorded$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    nothing_asked(client)


@pytest.mark.parametrize(
    ('failure', 'cause'),
    [(Cut(status_error(400), started=False), 'structural'), (message('', 'max_tokens'), 'truncated')],
)
def test_a_retry_that_gives_no_answer_records_the_refused_draft(
    asked_site: Reader, capsys: pytest.CaptureFixture[str], failure: Cut | Message, cause: str
) -> None:
    client = Client(reply(nowhere()), failure)
    with pytest.raises(SystemExit, match=r'refused; correct the draft \(its last one is .*recipe-goandance'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert f'goandance: no more drafts asked for: {cause}: ' in capsys.readouterr().out
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.REFUSED]


def test_an_answer_its_snapshot_cannot_check_is_recorded_as_none_checked_and_kept(asked_site: Reader) -> None:
    v2 = 'https://www.goandance.com/api/v2/event/{id}/tickets'
    elsewhere = as_draft(moved().model_copy(update={'api': moved().api.model_copy(update={'url': v2})}))
    client = Client(reply(elsewhere))  # and no retry: it is not refused
    with pytest.raises(
        SystemExit,
        match=(
            r'recipe snapshot goandance < \S+given.json; .* recipe fill goandance < \S+given.json, '
            r'and recipe propose goandance --by claude-opus-5-5'
        ),
    ):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert 'its snapshot does not hold what the draft reads' in no_verdict()
    assert tickets_repair.given_path('goandance').exists()  # what recipe snapshot reads by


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
    for i in (2, 3, 5):
        _ = state(event_id=i)
    return asked_site


def ask_text(asked: MessageParam) -> str:
    """The question a request asks."""
    match asked['content']:
        case [{'type': 'text', 'text': str(text)}]:
            return text
        case other:
            pytest.fail(f'{other}')


def test_a_question_shows_the_pages_of_the_three_festivals_that_failed_last(
    five_on_site: Reader, on_site: list[Festival], capsys: pytest.CaptureFixture[str]
) -> None:
    client = Client(reply(as_draft(moved())))
    tickets_repair.cmd_ask(five_on_site, 'goandance', (), client)
    [[asked]] = client.messages.asked
    q = RepairQuestion.model_validate_json(ask_text(asked))
    assert [f.event_id for f in q.festivals if f.shown] == [2, 3, 5]
    assert [f.event_id for f in q.festivals] == [1, 2, 3, 4, 5, 6]  # each still there, with its failure and tickets
    assert [f.failure for f in q.festivals] == [f.log[-1] for f in on_site]
    assert [f.event_id for f in q.festivals if f.tickets] == [2, 3, 5]
    assert [f.event_id for f in q.festivals if f.stated] == [2, 3, 5]
    [entry] = tickets_store.repairs('goandance')
    assert [c.event_id for c in entry.checked] == [1, 2, 3, 4, 5]  # the check reads every page kept
    assert [p.event_id for p in entry.stated] == [3, 2, 5]  # the one that failed last first
    _ = capsys.readouterr()
    for i in (2, 3, 5):
        _ = state(event_id=i)
    tickets_repair.cmd_draft(five_on_site, 'goandance', ())
    out = capsys.readouterr().out
    assert 'it shows the pages of 3 festivals, and the check also reads those of 1, 4, in ' in out
    assert '; 6 have no snapshot of a page opened in a browser' in out


def test_the_check_refuses_for_a_festival_whose_page_was_not_shown(five_on_site: Reader) -> None:
    _ = snapshot({'elsewhere': [TICKET]}, opened=True, event_id=4)
    client = Client(*[reply(as_draft(moved()))] * tickets_repair.CALLS)
    with pytest.raises(SystemExit, match='goandance: refused'):
        tickets_repair.cmd_ask(five_on_site, 'goandance', (), client)
    assert '"event_id": 4' in told(client, 1)
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Refused)
    assert [(r.refusal, r.event_id) for r in entry.outcome.reasons if isinstance(r, NotRead)] == [
        (RepairRefusal.NOT_READ, 4)
    ]


MOST_IN = 236_000  # the tokens in that, written to the prompt cache and with 16,000 out, cost claude-opus-5-5's $1.50


def test_a_request_past_its_limit_is_not_made_and_records_nothing(asked_site: Reader) -> None:
    client = Client()
    client.messages.count = MOST_IN + 10_000
    with pytest.raises(SystemExit) as stopped:
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    assert stopped.value.code == (
        'goandance: claude-opus-5-5 gave no draft to check: budget: $0.00 spent, and a request to claude-opus-5-5 '
        'could cost $1.55 at most (246,000 tokens in, 16,000 out): past $1.50 in all; nothing recorded'
    )
    nothing_asked(client)
    assert Spent.read() == []


def test_a_request_whose_tokens_are_not_counted_is_not_made(asked_site: Reader) -> None:
    client = Client()
    client.messages.count = status_error(401)
    with pytest.raises(SystemExit, match=r'structural: API error 401 .*; nothing recorded$'):
        tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    nothing_asked(client)
    assert Spent.read() == []


def test_a_request_at_its_limit_is_made_as_it_was_counted(asked_site: Reader) -> None:
    client = Client(reply(as_draft(moved())))
    client.messages.count = MOST_IN
    tickets_repair.cmd_ask(asked_site, 'goandance', (), client)
    [counted], [messages], [request] = client.messages.counted, client.messages.asked, client.messages.requests
    assert counted == {'messages': messages} | {k: v for k, v in request.items() if k != 'max_tokens'}
    assert [e.outcome.repair for e in tickets_store.repairs('goandance')] == [Repair.PROPOSED]


def test_the_command_asks_through_claudes_client(asked_site: Reader, monkeypatch: pytest.MonkeyPatch) -> None:
    client = Client(reply(as_draft(moved())))
    monkeypatch.setattr(tickets.anthropic, 'Anthropic', lambda: client)
    a = tickets.parser().parse_args(['recipe', 'ask', 'goandance'], namespace=tickets.Args())
    assert not tickets.reads_pages(a)
    tickets.on_export(asked_site, a)
    assert [e.by for e in tickets_store.repairs('goandance')] == [Model.CLAUDE_OPUS_5_5]


# ---- what the pages show, asked of models


@pytest.fixture
def unstated(asked_site: Reader) -> Reader:
    """asked_site, its page not stated yet."""
    tickets_statement.stated_path('goandance').unlink()
    return asked_site


NO_FEE = listing(ticket(fee='not_shown', pays={'amount': 50, 'currency': 'EUR'}))
OTHER = listing(
    ticket(price='50 €', fee='not_shown', pays={'amount': 50, 'currency': 'EUR'}), NO_PRICE | {'name': 'on'}
)


def test_ask_has_two_readers_state_the_page_then_a_draft_held_to_it(unstated: Reader) -> None:
    client = Client(listing(), listing(ticket(price='50 €')), reply(as_draft(moved())))
    tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    opus, sonnet, drafter = client.messages.requests
    assert [opus['model'], sonnet['model']] == list(READERS)
    p = prompt.current('page_statement')
    assert opus['system'] == p.system
    first, second = (asked[0]['content'] for asked in client.messages.asked[:2])
    assert (
        first
        == second
        == p.message(  # the page's text and the festival's name, and nothing of the other's answer
            StatementQuestion(festival='Fest', text=f'Tickets on sale\n{ON_PAGE}')
        )
    )
    assert drafter['model'] == tickets_repair.MODEL
    [seven] = RepairQuestion.model_validate_json(ask_text(client.messages.asked[2][0])).festivals
    assert seven.stated == Statement.parse(listing()).page
    assert seven.shown is not None
    assert seven.shown.html == f'<li class="ticket">{ON_PAGE}</li>'
    [entry] = tickets_store.repairs('goandance')
    assert entry.outcome.repair == Repair.PROPOSED
    assert [p.by for p in entry.stated] == [READERS]
    assert [s.step for s in Spent.read()] == ['page_statement', 'page_statement', 'recipe_repair']


def test_a_reader_who_misses_the_fee_is_outvoted(unstated: Reader) -> None:
    client = Client(listing(), NO_FEE, listing(), reply(as_draft(moved())))
    tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    assert client.messages.requests[2]['model'] == two_readers.TIE_BREAK
    [entry] = tickets_store.repairs('goandance')
    [page] = entry.stated
    assert page.by == (READERS[0], two_readers.TIE_BREAK)
    assert page.shows == Statement.parse(listing()).page


def test_a_page_no_two_models_read_alike_is_disputed_and_nothing_is_drafted(unstated: Reader) -> None:
    client = Client(listing(), NO_FEE, OTHER)
    with pytest.raises(SystemExit, match=r'nothing drafted; recorded disputed; .* --festival 7 < STATEMENT'):
        tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    assert len(client.messages.asked) == 3
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, Disputed)
    assert (entry.outcome.event_id, set(entry.outcome.reads)) == (7, {*READERS, two_readers.TIE_BREAK})
    assert prompt.asked(entry.prompt) == prompt.current('page_statement').text
    assert waits() == Waiting.RECIPE_FIX
    for ask in (tickets_repair.cmd_ask, tickets_repair.cmd_state_by_models):
        with pytest.raises(SystemExit, match=r': disputed; nothing asked: .* --again$'):
            ask(unstated, 'goandance', (), client)
    asked_nothing_else()


def test_a_page_one_model_alone_read_leaves_no_verdict(unstated: Reader) -> None:
    cut = message('', 'max_tokens')
    with pytest.raises(SystemExit, match=r'no two models read its pages: truncated: 1 model read made .*recorded'):
        tickets_repair.cmd_ask(unstated, 'goandance', (), Client(listing(), cut, cut))
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, NoVerdict)
    assert prompt.asked(entry.prompt) == prompt.current('page_statement').text


def test_a_page_that_lists_nothing_is_stated_and_nothing_is_drafted(unstated: Reader) -> None:
    nothing = json.dumps({'page': {'shows': 'nothing_listed'}})
    client = Client(nothing, nothing)
    with pytest.raises(SystemExit, match=r'nothing to draft from: .*; recorded no_verdict'):
        tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    assert len(client.messages.asked) == 2
    assert [p.by for p in tickets_store.repairs('goandance')[-1].stated] == [READERS]


def test_the_readers_and_the_drafter_share_one_limit(unstated: Reader) -> None:
    """$0.10 for the page, and a draft that could cost $1.42."""
    client = Client(listing(), listing(), reply(as_draft(moved())))
    count = client.messages.count_tokens

    def counted(**request: object) -> MessageTokensCount:
        client.messages.count = 220_000 if request['tools'] is not omit else INPUT_TOKENS
        return count(**request)

    client.messages.count_tokens = counted
    with pytest.raises(SystemExit, match=r'budget: \$0\.10 spent, and a request .* past \$1\.50 in all; recorded no_v'):
        tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    assert len(client.messages.asked) == 2


def test_state_asks_two_readers_and_its_statement_is_not_paid_for_twice(
    unstated: Reader, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = state(by='agent')  # an agent's word is not one of theirs
    tickets_repair.cmd_state_by_models(unstated, 'goandance', (), Client(listing(), listing()))
    assert tickets_statement.stated('goandance')[7].by == READERS
    assert tickets_store.repairs('goandance') == []
    assert "7: claude-sonnet-5-5 says: 'Full pass': price '50', fee 2.00" in capsys.readouterr().out
    tickets_repair.cmd_state_by_models(unstated, 'goandance', (), Client())
    client = Client(reply(as_draft(moved())))
    tickets_repair.cmd_ask(unstated, 'goandance', (), client)
    assert len(client.messages.asked) == 1


def test_an_agents_statement_is_held_to_its_page(unstated: Reader) -> None:
    wrong = json.dumps({'page': {'shows': 'tickets', 'tickets': [{k: v for k, v in ticket().items() if k != 'fee'}]}})
    with pytest.raises(SystemExit, match=r'7: statement: page/tickets/tickets/0/fee: Field required'):
        tickets_repair.cmd_state(unstated, 'goandance', (), 7, wrong)
    with pytest.raises(SystemExit, match='do not add up'):
        tickets_repair.cmd_state(unstated, 'goandance', (), 7, listing(ticket(fee=3)))
    with pytest.raises(SystemExit, match='8: no festival to come'):
        tickets_repair.cmd_state(unstated, 'goandance', (), 8, listing())
    assert tickets_statement.stated('goandance') == {}


def test_state_takes_an_agents_word_for_one_festival_and_asks_models_for_none(
    unstated: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tickets.sys, 'stdin', io.StringIO(listing()))
    a = tickets.parser().parse_args(['recipe', 'state', 'goandance', '--festival', '7'], namespace=tickets.Args())
    tickets.on_export(unstated, a)
    assert tickets_statement.stated('goandance')[7].by == 'agent'
    client = Client(listing(), listing())
    monkeypatch.setattr(tickets.anthropic, 'Anthropic', lambda: client)
    tickets.on_export(unstated, tickets.parser().parse_args(['recipe', 'state', 'goandance'], namespace=tickets.Args()))
    assert tickets_statement.stated('goandance')[7].by == READERS


# ---- the monthly run's repairs (pipeline/tickets_monthly.py)


@pytest.fixture
def summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The summary of the Action's step."""
    path = tmp_path / 'summary.md'
    monkeypatch.setenv(tickets_monthly.SUMMARY, str(path))
    return path


@pytest.fixture
def month(asked_site: Reader, on_site: list[Festival], monkeypatch: pytest.MonkeyPatch, summary: Path) -> Reader:
    """goandance as the run finds it once a read broke its recipe, its page kept."""

    def festivals(db: Reader, today: dt.date) -> list[Festival]:
        return on_site

    monkeypatch.setattr(tickets_monthly, 'festivals', festivals)
    return asked_site


def monthly(db: Reader, client: Client, *, only: set[int] | None = None, limit: int | None = None) -> str:
    """What the run's repairs end with; '' when nothing is broken."""
    try:
        tickets_monthly.run(db, only, limit, lambda: client)
    except SystemExit as e:
        return str(e.code)
    return ''


ACCEPT = 'mise run tickets -- recipe accept goandance --by admin'
REFUSE = 'mise run tickets -- recipe refuse goandance --by admin'


def test_the_run_proposes_a_repair_and_ends_with_what_to_run(month: Reader, summary: Path) -> None:
    said = monthly(month, Client(reply(as_draft(moved()))))
    [entry] = tickets_store.repairs('goandance')
    head = f'goandance (festival 7): a repair waits for you: by claude-opus-5-5, {entry.at:%Y-%m-%d}, changing nothing'
    assert said.splitlines() == ['', head, f'    {ACCEPT}', f'    {REFUSE}']
    assert entry.outcome.repair == Repair.PROPOSED
    asked_nothing_else()
    shown = summary.read_text(encoding='utf-8')
    assert f'### {head}\n\n```text\n{ACCEPT}\n{REFUSE}\n```\n' in shown
    assert "the proposal reads: 'Full pass'" in shown


def test_the_next_run_pays_for_nothing_while_a_repair_waits_and_says_so_again(month: Reader) -> None:
    first = monthly(month, Client(reply(as_draft(moved()))))
    assert monthly(month, Client()) == first
    assert len(tickets_store.repairs('goandance')) == 1


def test_a_recipe_a_run_was_refused_a_draft_of_is_not_paid_for_again(month: Reader, summary: Path) -> None:
    said = monthly(month, Client(*[reply(nowhere())] * tickets_repair.CALLS))
    assert 'no repair waits: refused, ' in said
    assert 'mise run tickets -- recipe ask goandance --again' in said
    assert '"fault": "no_tickets"' in summary.read_text(encoding='utf-8')
    assert monthly(month, Client()) == said
    assert 'models not asked again: ' in summary.read_text(encoding='utf-8')


def test_a_run_with_no_recipe_broken_makes_no_client_and_says_nothing(
    month: Reader, on_site: list[Festival], summary: Path
) -> None:
    on_site[0] = fest(read(row()))

    def none() -> Client:
        pytest.fail('Claude is asked')

    tickets_monthly.run(month, None, None, none)
    tickets_monthly.show(month, None)
    assert tickets_monthly.pages_to_hand(month) == {}
    assert not summary.exists()


def test_a_run_for_named_festivals_asks_only_about_their_sites(month: Reader) -> None:
    assert monthly(month, Client(), only={8}) == ''
    assert 'a repair waits for you' in monthly(month, Client(reply(as_draft(moved()))), only={7})
    with pytest.raises(SystemExit, match='recipe accept goandance'):
        tickets_monthly.show(month, {7})
    tickets_monthly.show(month, {8})


@pytest.mark.parametrize(
    ('name', 'value', 'why'),
    [
        ('MOST_USD_RUN', 1.0, r'this run spent \$0.00 of the \$1.00 its repairs may cost'),
        ('RUN_S', 60, 'no time is left for it of the 1 minutes'),
    ],
)
def test_a_site_past_what_a_run_may_take_is_not_asked_about_and_told_why(
    month: Reader, monkeypatch: pytest.MonkeyPatch, name: str, value: float, why: str
) -> None:
    monkeypatch.setattr(tickets_monthly, name, value)
    said = monthly(month, Client())
    assert re.search(rf'goandance \(festival 7\): no repair waits: {why}.*; a later run asks', said)
    assert 'mise run tickets -- recipe draft goandance' in said
    assert tickets_store.repairs('goandance') == []


def test_a_site_the_months_budget_may_not_cover_is_not_asked_about(
    month: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spend, 'month_usd', lambda: spend.BUDGET_EUR / spend.eur(1) - 1)
    said = monthly(month, Client())
    assert "the month's budget for Claude has $1.00 left, and a site may cost $1.50; a later run asks" in said


def test_a_run_asks_about_as_many_sites_as_it_is_told_to(month: Reader) -> None:
    bounds = tickets_monthly.Bounds(limit=1)
    [b] = tickets_monthly.broken(tickets_monthly.festivals(month, AT.date()))
    assert tickets_monthly.unasked(b, bounds) is None
    bounds.asked += 1
    assert tickets_monthly.unasked(b, bounds) == 'this run asks about 1 at most; a later run asks'


def test_a_site_with_no_page_to_show_a_model_is_told_as_one(month: Reader) -> None:
    _ = snapshot()  # as plain requests read it
    assert 'no repair waits: no page of it is kept that a browser opened' in monthly(month, Client())


def test_an_asking_that_hangs_is_stopped_and_what_it_paid_for_recorded(
    month: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tickets_monthly, 'ASK_S', 0.5)
    client = Client(reply(nowhere()))
    stream = client.messages.stream

    def hangs(*, messages: list[MessageParam], **request: object) -> object:
        if client.messages.asked:
            time.sleep(30)
        return stream(messages=messages, **request)

    monkeypatch.setattr(client.messages, 'stream', hangs)
    started = time.monotonic()
    said = monthly(month, client)
    assert time.monotonic() - started < 20
    assert 'no repair waits: no_verdict, ' in said
    [entry] = tickets_store.repairs('goandance')
    assert isinstance(entry.outcome, NoVerdict)
    assert 'OutOfTimeError' in entry.outcome.why
    assert len(Spent.read()) == 1


def test_an_asking_that_fails_before_it_costs_anything_is_told_and_recorded_nowhere(
    month: Reader, summary: Path
) -> None:
    said = monthly(month, Client(Cut(status_error(401), started=False)))
    assert 'no repair waits: models were asked, and nothing came of it' in said
    assert '401' not in said  # what a server says is shown, and never as the run's own words
    assert 'refused' in summary.read_text(encoding='utf-8')
    assert tickets_store.repairs('goandance') == []


def test_a_time_ends_with_what_it_is_for() -> None:
    before = signal.getsignal(signal.SIGALRM)
    with pytest.raises(tickets_monthly.OutOfTimeError), tickets_monthly.within(0.05):
        time.sleep(5)
    with tickets_monthly.within(5):
        pass
    assert signal.getsignal(signal.SIGALRM) is before


def test_nothing_a_page_says_is_markup_in_the_summary() -> None:
    page = 'Full pass\n```\n# ![x](https://evil.example/x.png) <img src=x> @clombion\n````\n\x1b[2K\u202e\u200bend'
    out = tickets_monthly.literal(tickets_monthly.plain(page))
    fence, *lines, end, _ = out.split('\n')
    assert (fence, end) == ('`````text', '`````')  # longer than any the page has, so only the last line closes it
    assert not any(line.startswith(end) for line in lines)
    assert lines[-1] == '[2Kend'


def test_a_summary_stays_within_what_github_takes(
    month: Reader, summary: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tickets_monthly, 'MOST_SITE_BYTES', 200)
    _ = monthly(month, Client(reply(as_draft(moved()))))
    shown = summary.read_text(encoding='utf-8')
    assert '… cut here; the rest is in the log' in shown
    assert len(shown.encode()) < 200 + 600
    assert ACCEPT in shown
    assert tickets_monthly.cut('é' * 10, 5) == 'éé\n… cut here; the rest is in the log'


def test_an_answer_that_no_recipe_can_read_the_site_is_told_as_one(month: Reader) -> None:
    said = monthly(month, Client(reply({'kind': 'unreadable', 'reason': 'price_images', 'quote': 'Tickets on sale'})))
    assert 'an answer waits for you: no recipe can read it (' in said
    assert 'write a site claim for ' in said
    assert REFUSE in said


def test_the_run_is_its_three_parts_and_ends_failed_for_a_broken_recipe(
    month: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = Client(reply(as_draft(moved())))
    monkeypatch.setattr(tickets.anthropic, 'Anthropic', lambda: client)
    a = tickets.parser().parse_args(['run', '--part', 'repairs'], namespace=tickets.Args())
    with pytest.raises(SystemExit, match='recipe accept goandance'):
        tickets.on_export(month, a)
    with pytest.raises(SystemExit, match='recipe accept goandance'):
        tickets.on_export(month, tickets.parser().parse_args(['broken'], namespace=tickets.Args()))


def test_the_pages_handed_on_are_those_of_the_recipes_broken(month: Reader, tmp_path: Path) -> None:
    archive = tmp_path / 'snapshots.zip'
    args = ['snapshots', 'give', str(archive)]
    tickets.on_export(month, tickets.parser().parse_args(args, namespace=tickets.Args()))
    with zipfile.ZipFile(archive) as z:
        assert {name.split('/')[0] for name in z.namelist()} == {'7'}
