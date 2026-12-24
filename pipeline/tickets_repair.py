"""Repairing a ticket site's recipe, or writing one for a new site (pipeline/tickets.py, recipe), by an agent or a
model and a person, so that the recipe that reads the site's pages is one a check passed and a person accepted:

    mise run tickets -- recipe state SITE [--host H] [--again]  # have two models say what the site's pages show
    mise run tickets -- recipe state SITE --festival ID < STATEMENT  # or say it yourself, of one page
    mise run tickets -- recipe draft SITE [--host H]  # the question (tickets/drafts/)
    mise run tickets -- recipe snapshot SITE < DRAFT  # read the site's pages by a draft, keeping each as its snapshot
    mise run tickets -- recipe fill SITE < DRAFT      # check a draft, and keep it as the site's when it passes
    mise run tickets -- recipe ask SITE [--host H] [--again]  # all of it by models: state, draft, check, propose
    mise run tickets -- recipe propose SITE   # record the draft's check: proposed, refused or unreadable
    mise run tickets -- recipe accept SITE    # read the site's pages by the proposal, and write it if they pass
                                              # and who accepts may (for_the_admin)
    mise run tickets -- recipe refuse SITE    # reject the proposal

What a page shows and how to read it are two answers, by two askings. A statement (records.StatedPage,
pipeline/tickets_statement.py) says what the pages of SHOWN festivals at most show (to_state): two models who saw the
page's text alone agree on it, or an agent gives their own word. A draft is a records.RecipeDraft: how each field of a
ticket is read or that the page shows none, and the recipe's other settings; or that no recipe can read the site, why
(an unreadable state) and words of its page that show it. Its drafter is given the statement and cannot change it, and
the check refuses a recipe that reads a page otherwise. Both are JSON, on a command's standard input or as a model
gives it, whose every field is given: a left out one is an error naming it. drafted_recipe makes the site's recipe of a
draft, so no drafter writes a recipe's file.

draft writes recipe-SITE.prompt.md, the repair prompt (pipeline/tickets/prompts/recipe-repair.md, with the draft's
schema) and its question: the site's recipe, each festival's latest failed read and its faults (layout_fault); and of
those stated, the tickets of its latest read with rows, the statement, and what of its page a draft needs (needed): the
part that holds the tickets stated, found by code, and never the whole page. A part that is not found is left out and
said to be; the snapshot has the page. recipe-SITE.asked.json is what it asked (records.Drafted): the hosts of the
site's pages, and the prompt, archived. fill writes recipe-SITE.json, the draft, once it passes.

ask has the pages stated by models, as state does, then puts draft's question to MODEL (extract/ask.py, called), which
gives its draft by calling a tool, checked as fill checks one; the errors go back to it as the call's result, for CALLS
requests at most, and the check of its last draft is recorded as propose does. Each draft it gives is kept as
recipe-SITE.given.json until one is proposed. All its requests, the readers' and the drafter's, share one cap,
MOST_USD: none is made that could take what asking costs past it, by its tokens as Claude's API counts them, all
written to its cache, and the longest reply it may give. Whatever ends an asking that was paid for is recorded: a page
no two readers say the same of is a disputed repair, and nothing is drafted; anything else that leaves no draft to
check, a no_verdict one, the tickets' part found on no page among them. A site with no snapshot of a page opened in a
browser is not asked about: there is no text to read. Nor is one with a repair that waits for a person, nor, but with
--again, one whose recipe, as it stands, models were asked about by the same prompts (not_again). A statement two
models made is not asked for again while the page's text is as it was.

The check (judged) reads each festival's snapshot again by the draft's recipe (tickets_reading.Kept: no network),
through the same reading as a live read, in a process of its own that is killed when it takes too long
(tickets_replay.py), stated or not, and refuses the draft, for each reason a repair_refusal state, one of them each
thing it reads of a page otherwise than the page is stated to show (disagreements); or lists what it changes, each a
repair_change state: every setting that differs from the recipe it repairs but where its rows and fields are, every
field of a ticket that differs from the festival's latest read, and the amounts of money in a ticket's text that none of
its fields explains, which is what tells a fee both readers missed. A read says something of the draft only when its
page answered (JUDGES): a page its snapshot does not hold (the draft reads another address than the snapshot's read
did), or that refused or did not answer, stops the check with nothing recorded, until recipe snapshot reads each
festival on the site by the draft and keeps them. A read that broke its recipe keeps its snapshot (tickets read, the
monthly run).

propose records the check's outcome (a repair state) in the site's repairs (tickets/repairs/SITE.jsonl, each line a
records.RepairEntry, with the statements it was held to): refused, a repair that waits for a person still waits;
proposed, its recipe waits in tickets/proposed/SITE.json; unreadable, its answer waits in the repair. Either stands in
place of the repair before it (tickets_store.standing). While one waits, the site's festivals that wait for its recipe,
or its fix, wait for recipe_review instead (tickets_state.reviewed). accept reads each festival on the site live by the
proposal, one read each, and checks those reads the same way: when they pass, it writes the proposal as the site's
recipe (tickets/sites/SITE.json, the version its reads name), logs the reads and records the repair accepted; else it
records it rejected, logging nothing. A page that did not answer, or no festival left to read, records nothing. An
unreadable answer is settled by a site claim for the site's hosts (pipeline/claims.py), which accept says how to write,
or rejected. Only write() writes the repairs and the proposals, and what the site's festivals wait for with them; only
accept makes an accepted repair, and only for who may accept it (for_the_admin): the admin any repair, an agent or a
model only one whose live reads change nothing and are as two readers say the pages show; else it records nothing, and
the proposal waits for the admin.

fill, propose and accept print each festival the candidate was checked on (compared): its title, id and ticket page,
where its snapshot keeps its page's text, what the candidate changes of it, and for each ticket the text of its row,
what it is stated to be and by whom, what the candidate reads and what its latest read with rows had.
"""

import json
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice, zip_longest
from pathlib import Path
from types import MappingProxyType
from typing import Literal, NamedTuple, NoReturn

from pydantic import TypeAdapter, ValidationError

from pipeline import claims, data, files, states, tickets_part, tickets_replay, tickets_statement
from pipeline import db as sqlite_db
from pipeline import prompt as prompts
from pipeline.calls import Declined, why
from pipeline.enums import LayoutFault, Model, Point, Repair, RepairChange, RepairRefusal, Status
from pipeline.extract import ask
from pipeline.extract.prices import money_in, numbers_in, readings
from pipeline.read_page import Archive
from pipeline.records import (
    JSON,
    Accepted,
    ApiDraft,
    ByPerson,
    Change,
    Checked,
    ClosedMatches,
    Disagrees,
    Disputed,
    Drafted,
    Failed,
    FieldChanged,
    HostsDropped,
    HostsTaken,
    Invalid,
    Json,
    KeysAllNew,
    ListsNone,
    LogEntry,
    Maker,
    Money,
    MoneyUnread,
    Name,
    NewSite,
    NewTickets,
    NoRecipe,
    NotRead,
    NoVerdict,
    OtherSite,
    PageDraft,
    PageShows,
    PriceUnquoted,
    Proposed,
    QuestionTicket,
    QuoteAbsent,
    Read,
    Recipe,
    RecipeDraft,
    Record,
    RecordError,
    Refusal,
    Refused,
    Rejected,
    RepairEntry,
    RepairFestival,
    RepairPage,
    RepairQuestion,
    Row,
    RowField,
    SalesClosed,
    SettingChanged,
    SoldOutDropped,
    Spent,
    StatedPage,
    StatedTicket,
    StatementQuestion,
    SymbolsChanged,
    TicketChanged,
    TicketsGone,
    TicketsListed,
    TooLong,
    Unread,
    drafted_recipe,
    dumped_recipe,
    errors,
    now,
    recipe_version,
    today,
)
from pipeline.tickets_reading import FREE
from pipeline.tickets_replay import Look, NotKept, TimedOut, kept_texts
from pipeline.tickets_state import Festival, festivals, status
from pipeline.tickets_statement import called, collapsed, stated
from pipeline.tickets_store import (
    DRAFTS,
    PROPOSED,
    RECIPE,
    SITES,
    SNAPSHOTS,
    STANDING,
    Site,
    append,
    append_repair,
    host,
    latest_read,
    repairs,
    shown,
    sites,
    snapshot,
    standing,
    version,
)

type Settled = Proposed | Accepted | Refused | Rejected | Unread  # an outcome that says something of a draft
MODEL = Model.CLAUDE_OPUS_5_5  # the model recipe ask has draft
SHOWN = 3  # the most festivals whose pages are stated, and shown to whoever drafts
CALLS = 3  # the most requests for a draft: the first, and one for each draft's errors
MOST_USD = 0.99  # the most recipe ask may cost, the readers' requests and the drafter's together
# the most tokens a drafter's reply may take, its thinking included: a recipe is under 2,000
OUTPUT_TOKENS = 16_000
FOUND_BY = frozenset({'row', 'api', 'fields'})  # what of a recipe says where a ticket and its fields are found
# whether a read says anything of the recipe it was made by: a page that answered does, a refusal or no answer does not
JUDGES = states.total(
    'page_read',
    {
        Status.READ: True,
        Status.EMPTY: True,
        Status.CLOSED: True,
        Status.LAYOUT_BROKEN: True,
        Status.REFUSED: False,
        Status.UNREACHABLE: False,
    },
    'tickets_repair.JUDGES',
)


def draft_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.json'


def asked_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.asked.json'


def given_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.given.json'


def prompt_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.prompt.md'


def state_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.state.md'


def proposal_path(site: str) -> Path:
    return data(PROPOSED) / f'{site}.json'


# ---- what a repair is of


@dataclass(frozen=True)
class Subject:
    """A site to repair: its name, its recipe as it stands (None for a new site) and the hosts its pages are on."""

    site: str
    current: Site | None
    hosts: tuple[str, ...]

    @property
    def broken(self) -> str | None:
        return self.current.version if self.current else None


def subject(site: str, hosts: Sequence[str] = ()) -> Subject:
    """The site by its name: its recipe's hosts, and any more named; a new site has the hosts named."""
    current = sites().get(site)
    named = tuple(dict.fromkeys([*(current.recipe.hosts if current else ()), *hosts]))
    if not named:
        sys.exit(f'{site}: no recipe in tickets/sites/; name the hosts of its pages: --host H')
    return Subject(site, current, named)


def pages(fs: Sequence[Festival], hosts: Sequence[str]) -> list[tuple[Festival, str]]:
    """The festivals whose known ticket page is on one of the hosts, each with that page."""
    return [(f, f.page.url) for f in fs if f.page and host(f.page.url) in hosts]


def on_site(fs: Sequence[Festival], hosts: Sequence[str]) -> list[Festival]:
    return [f for f, _ in pages(fs, hosts)]


def with_rows(entries: Sequence[LogEntry]) -> Read | None:
    """The latest read with rows of a log."""
    return next((e for e in reversed(entries) if isinstance(e, Read) and e.rows), None)


def last_failure(f: Festival) -> Failed | None:
    return next((e for e in reversed(f.log) if isinstance(e, Failed)), None)


class Opened(NamedTuple):
    """A festival's page as its snapshot's browser opened it: the address it read, its files, and the HTML its widget
    is looked for in: the festival's page as a plain request got it, or else as the browser did."""

    url: str
    files: Archive
    linked: Path


def opened(event_id: int) -> Opened | None:
    """The festival's page as its snapshot's browser opened it; None when it has no snapshot, or one that opened
    none."""
    if not (kept := snapshot(event_id)):
        return None
    snap, folder = kept
    a = Archive(folder)
    if snap.address is None or not a.html.exists():
        return None
    return Opened(snap.address, a, next((folder / f.file for f in snap.fetched if f.url == snap.page), a.html))


def to_show(fs: Sequence[Festival]) -> dict[int, Opened]:
    """The pages to state, and to show whoever drafts, by festival: of the festivals whose snapshot holds one, the
    SHOWN whose latest failure is the most recent, any that never failed last."""

    def recent(f: Festival) -> tuple[bool, float, int]:
        failed = last_failure(f)
        return failed is None, -failed.at.timestamp() if failed else 0, f.id

    found = ((f.id, page) for f in sorted(fs, key=recent) if (page := opened(f.id)))
    return dict(islice(found, SHOWN))


def to_state(fs: Sequence[Festival]) -> tuple[int, ...]:
    """The festivals whose pages a recipe is held to: those shown (to_show), or, where no browser opened a page (a site
    read with plain requests), the SHOWN first ones with a snapshot."""
    return tuple(to_show(fs)) or tuple(islice((f.id for f in fs if snapshot(f.id)), SHOWN))


def needed(page: Opened, shows: PageShows, hosts: Sequence[str], keys: Sequence[str]) -> RepairPage:
    """What of a page whoever drafts needs (pipeline/tickets_part.py): the part that holds the tickets stated, and what
    the recipe says beside its rows; keys: those of the tickets its latest read had."""
    source = tickets_part.Page(page.files.html.read_text(encoding='utf-8'))
    tickets = shows.tickets if isinstance(shows, TicketsListed) else ()
    part = tickets_part.part(source, tickets) if tickets else None
    return RepairPage(
        url=page.url,
        inside=part.inside if part else (),
        html=part.html if part else None,
        left_out=part.left_out if part else 0,
        controls=tickets_part.controls(source, part.elements if part else ()),
        addresses=tickets_part.addresses(page.linked.read_text(encoding='utf-8'), hosts),
        scripts=tickets_part.scripts(source, (*(t.name for t in tickets), *keys)),
    )


def question(s: Subject, fs: Sequence[Festival], pages_stated: Mapping[int, StatedPage]) -> RepairQuestion:
    """The repair's question: the site's recipe and, for each festival on it, its latest failure, whether or not its
    page is stated (the check reads them all, and a refusal names any of them); for each of those stated, or for all
    when none is, the tickets of its latest read with rows; and what its page is stated to show, and the part of it
    that does."""
    showing = to_show(on_site(fs, s.hosts))

    def asked(f: Festival, page: str) -> RepairFestival:
        rows = r.rows if (r := with_rows(f.log)) and (f.id in pages_stated or not pages_stated) else ()
        mine = pages_stated.get(f.id)
        return RepairFestival(
            event_id=f.id,
            page=page,
            failure=last_failure(f),
            tickets=tuple(QuestionTicket(key=r.key, name=r.name, price=r.price, sold_out=r.sold_out) for r in rows),
            stated=mine.shows if mine else None,
            shown=needed(showing[f.id], mine.shows, s.hosts, [r.key for r in rows])
            if mine and f.id in showing
            else None,
        )

    return RepairQuestion(
        site=s.site,
        hosts=s.hosts,
        recipe=s.current.recipe if s.current else None,
        festivals=tuple(asked(f, page) for f, page in pages(fs, s.hosts)),
    )


# ---- the check


class Verdict(NamedTuple):
    """What a check found: the reads it checked, and why it refuses the answer, or what the answer changes."""

    checked: tuple[Checked, ...]
    refusals: tuple[Refusal, ...]
    changes: tuple[Change, ...]


def recipe_refusals(candidate: Recipe, s: Subject, fs: Sequence[Festival]) -> list[Refusal]:
    """Why a candidate recipe is refused by what it says, whatever it reads: another site; a host of the recipe it
    repairs dropped, or one added that another site's recipe or a site claim has; its sold-out field dropped; or its
    currency symbols settled otherwise where no read failed on one."""
    out: list[Refusal] = []
    if candidate.site != s.site:
        out.append(OtherSite(refusal=RepairRefusal.OTHER_SITE, site=candidate.site))
    if dropped := tuple(h for h in s.hosts if h not in candidate.hosts):
        out.append(HostsDropped(refusal=RepairRefusal.HOSTS_DROPPED, hosts=dropped))
    others = {h for name, other in sites().items() if name != s.site for h in other.recipe.hosts} | set(claims.sites())
    had = s.current.recipe.hosts if s.current else ()
    if taken := tuple(h for h in candidate.hosts if h not in had and h in others):
        out.append(HostsTaken(refusal=RepairRefusal.HOSTS_TAKEN, hosts=taken))
    if s.current is None:
        return out
    old = s.current.recipe
    if old.fields.sold_out is not None and candidate.fields.sold_out is None:
        out.append(SoldOutDropped(refusal=RepairRefusal.SOLD_OUT_DROPPED))
    unsettled = any(
        fault.fault == LayoutFault.SYMBOL_UNSETTLED
        for f in on_site(fs, s.hosts)
        if (failed := last_failure(f)) and failed.recipe == s.broken
        for fault in failed.faults
    )
    if candidate.symbols != old.symbols and not unsettled:
        out.append(SymbolsChanged(refusal=RepairRefusal.SYMBOLS_CHANGED))
    return out


SETTINGS: TypeAdapter[dict[str, Json]] = TypeAdapter(dict[str, Json])


def settings(recipe: Recipe) -> dict[str, Json]:
    """What a recipe says but where its tickets and their fields are found (FOUND_BY)."""
    return SETTINGS.validate_python(recipe.model_dump(mode='json', by_alias=True, exclude=set(FOUND_BY)))


def recipe_changes(candidate: Recipe, s: Subject) -> list[Change]:
    """What a candidate changes of the recipe it repairs that its reads do not show: each setting (settings) that
    differs; all of it, for a new site."""
    if s.current is None:
        return [NewSite(change=RepairChange.NEW_SITE)]
    old, new = settings(s.current.recipe), settings(candidate)
    return [
        SettingChanged(change=RepairChange.SETTING_CHANGED, setting=k, before=old[k], after=new[k])
        for k in new
        if old[k] != new[k]
    ]


def quoted(row: Row) -> bool:
    """Whether a row's amount is a number its price shows, before or after the fee the site adds, or a free ticket's
    word."""
    shown = numbers_in(row.price)
    if row.amount == 0 and FREE.fullmatch(row.price):
        return True
    return any(round(a, 2) in shown for a in (row.amount, row.amount - (row.fee or 0)))


def read_refusals(event_id: int, look: Look) -> list[Refusal]:
    """Why a festival's read by a candidate, one that JUDGES it, refuses it: no rows, nor a page that lists none or is
    closed; a closed pattern that a page with tickets matches; or an amount its price does not show."""
    entry = look.entry
    if isinstance(entry, Failed):
        return [NotRead(refusal=RepairRefusal.NOT_READ, event_id=event_id, faults=entry.faults)]
    out: list[Refusal] = []
    if look.closed is not None:
        out.append(ClosedMatches(refusal=RepairRefusal.CLOSED_MATCHES, event_id=event_id, words=look.closed))
    return out + [
        PriceUnquoted(
            refusal=RepairRefusal.PRICE_UNQUOTED, event_id=event_id, key=r.key, amount=r.amount, price=r.price
        )
        for r in entry.rows
        if not quoted(r)
    ]


def read_changes(event_id: int, entry: Read, before: Read | None) -> list[Change]:
    """What a festival's read by a candidate shows otherwise than its latest read: no tickets, where that one did not
    say so in the same words; none of its tickets; or each ticket of which any field differs, tickets gone and new
    ones."""
    if not entry.rows:
        if before and (before.status, before.notice) == (entry.status, entry.notice):
            return []
        status = Status.CLOSED if entry.status == Status.CLOSED else Status.EMPTY
        return [ListsNone(change=RepairChange.LISTS_NONE, event_id=event_id, status=status, notice=entry.notice)]
    old, new = {r.key: r for r in before.rows} if before else {}, {r.key: r for r in entry.rows}
    if old and not old.keys() & new.keys():
        return [KeysAllNew(change=RepairChange.KEYS_ALL_NEW, event_id=event_id, gone=tuple(old), keys=tuple(new))]
    out: list[Change] = [
        TicketChanged(change=RepairChange.TICKET_CHANGED, event_id=event_id, key=key, fields=fields)
        for key in new
        if key in old and (fields := differing(old[key], new[key]))
    ]
    if gone := tuple(k for k in old if k not in new):
        out.append(TicketsGone(change=RepairChange.TICKETS_GONE, event_id=event_id, keys=gone))
    if added := tuple(k for k in new if k not in old):
        out.append(NewTickets(change=RepairChange.NEW_TICKETS, event_id=event_id, keys=added))
    return out


ROW: TypeAdapter[dict[RowField, str | float | bool | None]] = TypeAdapter(dict[RowField, str | float | bool | None])


def differing(old: Row, new: Row) -> tuple[FieldChanged, ...]:
    """Each field of a ticket's row, whichever it has, that differs between two reads."""
    a, b = (ROW.validate_python(r.model_dump(mode='json')) for r in (old, new))
    return tuple(FieldChanged(field=k, before=a[k], after=b[k]) for k in b if a[k] != b[k])


def money_unread(event_id: int, look: Look) -> list[Change]:
    """The amounts of money each row's text shows that its fields do not say: neither its price, its fee, the two
    together, which a buyer pays, nor its second price; 0 is none. A fee neither read nor stated is one of them. (An
    API's tickets have no text.)"""
    out: list[Change] = []
    if not isinstance(look.entry, Read) or not look.texts:
        return out
    for r, text in zip(look.entry.rows, look.texts, strict=True):  # a read keeps each row the page has, or is broken
        fee = r.fee or 0
        known = {round(x, 2) for x in (0.0, r.amount, r.amount - fee, fee, r.alt_amount or 0)}
        if unread := tuple(m for m in money_in(text) if not known & readings(m)):
            out.append(
                MoneyUnread(change=RepairChange.MONEY_UNREAD, event_id=event_id, key=r.key, name=r.name, amounts=unread)
            )
    return out


type Field = Literal['name', 'price', 'fee', 'pays', 'second', 'sold_out']
type Said = dict[Field, str | None]  # what is said of a ticket, in words; None where nothing is


def money(m: Money) -> str:
    return f'{m.amount:.2f} {m.currency}'


def stated_as(t: StatedTicket) -> Said:
    """What a ticket is stated to be."""
    return {
        'name': collapsed(t.name),
        'price': None if t.price == 'not_shown' else collapsed(t.price),
        'fee': None if t.fee == 'not_shown' else f'{t.fee:.2f}',
        'pays': None if t.pays == 'not_shown' else money(t.pays),
        'second': None if t.second == 'not_shown' else money(t.second),
        'sold_out': None if t.sold_out == 'not_shown' else collapsed(t.sold_out),
    }


def read_as(r: Row) -> Said:
    """What a recipe reads a ticket to be."""
    return {
        'name': r.name,
        'price': r.price,
        'fee': None if r.fee is None else f'{r.fee:.2f}',
        'pays': money(Money(amount=r.amount, currency=r.currency)),
        'second': money(Money(amount=r.alt_amount, currency=r.alt_currency))
        if r.alt_amount is not None and r.alt_currency is not None
        else None,
        'sold_out': 'sold out' if r.sold_out else None,
    }


def same(field: Field, expected: str | None, read: str | None) -> bool:
    """Whether a recipe reads a ticket's field as it is stated: its name alike (tickets_statement.called); its price in
    the words stated, or more or fewer of the same line; that it is sold out, when words say it is, where none say
    nothing; anything else equal."""
    match field:
        case 'sold_out':
            return expected is None or read is not None
        case 'name':
            return called(expected or '') == called(read or '')
        case 'price' if expected and read:
            a, b = expected.casefold(), read.casefold()
            return a in b or b in a
        case _:
            return expected == read


def alongside(tickets: Sequence[StatedTicket], rows: Sequence[Row]) -> list[tuple[StatedTicket | None, Row | None]]:
    """Each ticket stated beside the row that is it: the first left with its name, then those left of each side in the
    page's order, one side running out first."""
    left = list(rows)
    out: list[tuple[StatedTicket | None, Row | None]] = []
    unnamed: list[StatedTicket] = []
    for t in tickets:
        if row := next((r for r in left if called(r.name) == called(t.name)), None):
            left.remove(row)
            out.append((t, row))
        else:
            unnamed.append(t)
    return out + list(zip_longest(unnamed, left))


def shows(entry: Read) -> Literal['tickets', 'closed', 'nothing_listed']:
    """What a read says its page shows, in a statement's words."""
    match entry.status:
        case Status.READ:
            return 'tickets'
        case Status.CLOSED:
            return 'closed'
        case Status.EMPTY:
            return 'nothing_listed'


def disagreements(page: StatedPage, entry: Read) -> list[Refusal]:
    """What a candidate reads of a festival's page otherwise than it is stated to show: whether it lists tickets; a
    ticket only one of the two has, but one stated with no price, which no recipe can read; or each field that
    differs."""

    def differs(
        field: Literal['shows', 'ticket'] | Field, ticket: str | None, expected: str | None, read: str | None
    ) -> Disagrees:
        return Disagrees(
            refusal=RepairRefusal.DISAGREES,
            event_id=page.event_id,
            ticket=ticket,
            field=field,
            expected=expected,
            read=read,
        )

    if (read := shows(entry)) != page.shows.shows:
        return [differs('shows', None, page.shows.shows, read)]
    out: list[Refusal] = []
    for t, r in alongside(page.shows.tickets if isinstance(page.shows, TicketsListed) else (), entry.rows):
        match t, r:
            case StatedTicket(), Row():
                a, b = stated_as(t), read_as(r)
                out += [differs(k, t.name, a[k], b[k]) for k in a if not same(k, a[k], b[k])]
            case StatedTicket(), None if t.price != 'not_shown':
                out.append(differs('ticket', t.name, collapsed(t.name), None))
            case None, Row():
                out.append(differs('ticket', r.name, None, r.name))
            case _:
                pass
    return out


def misread(pages_stated: Iterable[StatedPage], looks: Mapping[int, Look]) -> list[Refusal]:
    """What a candidate reads of the pages stated otherwise than they are stated to show."""
    return [
        x
        for p in pages_stated
        if p.event_id in looks and isinstance(e := looks[p.event_id].entry, Read)
        for x in disagreements(p, e)
    ]


def check(candidate: Recipe, s: Subject, fs: Sequence[Festival], looks: Mapping[int, Look]) -> Verdict:
    """The check of a candidate recipe on the reads made by it of the site's festivals' pages, by festival, each one
    that JUDGES it (answered()). A new site's reads have none to be compared with (new_site)."""
    by_id = {f.id: f for f in fs}
    refusals = recipe_refusals(candidate, s, fs)
    changes = recipe_changes(candidate, s)
    for event_id, look in looks.items():
        refusals += read_refusals(event_id, look)
        if isinstance(look.entry, Read) and s.current is not None:
            changes += read_changes(event_id, look.entry, latest_read(by_id[event_id].log))
        changes += money_unread(event_id, look)
    checked = tuple(Checked(event_id=i, at=look.entry.at) for i, look in looks.items())
    return Verdict(checked, tuple(refusals), tuple(changes))


def unreadable_verdict(answer: NoRecipe, fs: Sequence[Festival]) -> Verdict:
    """The check of an answer that no recipe can read the site: its quote is on a page of a festival's snapshot."""
    latest = [(f.id, kept) for f in fs if (kept := snapshot(f.id))]
    checked = tuple(Checked(event_id=i, at=snap.at) for i, (snap, _) in latest)
    found = any(
        collapsed(answer.quote) in collapsed(t)
        for _, (snap, folder) in latest
        for t in kept_texts(folder, snap.fetched)
    )
    return Verdict(checked, () if found else (QuoteAbsent(refusal=RepairRefusal.QUOTE_ABSENT),), ())


class Unanswered(NamedTuple):
    """Festivals whose page could not answer a candidate's read, which says nothing of the candidate, by id: why."""

    why: dict[int, str]

    def told(self, site: str, then: str) -> str:
        return '\n'.join([*(f'{i}: {why}' for i, why in self.why.items()), f'{site}: nothing recorded; {then}'])


class Answered(NamedTuple):
    """The looks at the site's festivals' pages by a candidate that JUDGE it, by festival; those whose pages could not
    answer; and the festival a read by it had to be stopped on, after which none is read."""

    looks: dict[int, Look]
    unanswered: Unanswered
    stopped: TooLong | None = None


def answered(seen: Iterable[tuple[int, Look | NotKept | Declined | TimedOut]]) -> Answered:
    """The looks that JUDGE their recipe, and why each other one does not: a refused or unreached page, or one its
    snapshot does not hold. No read can be made here when one is Declined, which stops the command."""
    looks: dict[int, Look] = {}
    why: dict[int, str] = {}
    for i, look in seen:
        match look:
            case Declined():
                sys.exit(f'{i}: {look.why}')
            case TimedOut(seconds):
                stopped = TooLong(refusal=RepairRefusal.TOO_LONG, event_id=i, seconds=seconds)
                return Answered(looks, Unanswered(why), stopped)
            case NotKept():
                why[i] = f'{look.why}: its snapshot does not hold what the draft reads'
            case Look(entry=Failed() as e) if not JUDGES[e.status]:
                why[i] = f'{e.status}: {e.why}'
            case _:
                looks[i] = look
    return Answered(looks, Unanswered(why))


def replayed(candidate: Recipe, fs: Sequence[Festival]) -> Answered:
    """Each festival's read by the candidate of its snapshot, made when the snapshot was; one with none is left
    out."""
    kept = ((f.id, found) for f in fs if (found := snapshot(f.id)))
    return answered((i, tickets_replay.replay(candidate, *found)) for i, found in kept)


# ---- the draft


class Asking(NamedTuple):
    """A repair to ask for: the site, the question, and the prompt that asks it."""

    subject: Subject
    question: RepairQuestion
    prompt: prompts.Prompt


def undrafted(site: str, hosts: Sequence[str], fs: Sequence[Festival]) -> Subject:
    """The site to repair, when it has no draft yet and a festival to come on it."""
    s = subject(site, hosts)
    if (path := draft_path(site)).exists():
        sys.exit(f'{shown(path)} exists; propose it, or delete it to start the draft again')
    if not on_site(fs, s.hosts):
        sys.exit(f'{site}: no festival to come has its ticket page on {", ".join(s.hosts)}')
    return s


def asking(s: Subject, fs: Sequence[Festival], pages_stated: Mapping[int, StatedPage]) -> Asking:
    """The site's repair to ask for, of the pages stated."""
    return Asking(s, question(s, fs, pages_stated), prompts.current('recipe_repair'))


def message(prompt: prompts.Prompt, *questions: Record) -> str:
    """A prompt and the messages that ask its questions, as a file for an agent to follow."""
    return '\n'.join([prompt.text, *(f'======== the message ========\n\n{prompt.message(q)}\n' for q in questions)])


def save_question(a: Asking) -> Drafted:
    """Write the site's question, with the prompt that asks it (recipe-SITE.prompt.md), and what it asked
    (recipe-SITE.asked.json: the hosts, and the prompt, archived), which it gives."""
    site, prompt = a.subject.site, a.prompt
    asked = Drafted(site=site, hosts=a.subject.hosts, prompt=prompt.archive().hash)
    files.write(prompt_path(site), message(prompt, a.question))
    files.write(asked_path(site), asked.dumped())
    return asked


def asked_of(site: str) -> Drafted:
    """The question the site's draft answers."""
    if not (path := asked_path(site)).exists():
        sys.exit(f'{site}: no question to draft from; run: mise run tickets -- recipe draft {site}')
    return Drafted.model_validate_json(path.read_bytes())


class Given(NamedTuple):
    """A draft that is a recipe, and the recipe it makes."""

    draft: PageDraft | ApiDraft
    recipe: Recipe


class Unfit(NamedTuple):
    """A draft its record refuses: its refusal (invalid), and each error in words."""

    refused: Refused
    errors: tuple[str, ...]


def given(text: str | bytes) -> Given | NoRecipe | Unfit:
    """What a draft's JSON gives: a recipe, or that none can read the site; or why its record, or the recipe's it
    makes, refuses it."""
    try:
        match RecipeDraft.model_validate_json(text).draft:
            case NoRecipe() as none:
                return none
            case draft:
                return Given(draft, drafted_recipe(draft))
    except ValidationError as e:
        found = tuple(RecordError(loc=tuple(x['loc']), type=x['type']) for x in e.errors())
        return Unfit(
            Refused(
                repair=Repair.REFUSED, candidate=None, reasons=(Invalid(refusal=RepairRefusal.INVALID, errors=found),)
            ),
            tuple(errors(e, 'draft')),
        )


class Outcome(NamedTuple):
    """A draft's checked outcome: of which site, the reads it was checked on, the recipe that waits when it is
    proposed, its looks at the festivals' snapshots, by festival (none for an answer that no recipe can read the site),
    what their pages are stated to show, and what its record says of an invalid one."""

    subject: Subject
    outcome: Proposed | Refused | Unread
    checked: tuple[Checked, ...]
    recipe: Recipe | None = None
    looks: Mapping[int, Look] = MappingProxyType({})
    stated: tuple[StatedPage, ...] = ()
    errors: tuple[str, ...] = ()


def judged(asked: Drafted, text: str | bytes, fs: Sequence[Festival]) -> Outcome | Unanswered:
    """The check of a draft, as the JSON its drafter gave, on the snapshots of its site's festivals' pages, whoever
    drafted it (fill, ask, propose); the festivals whose snapshots cannot answer it, when some cannot."""
    match given(text):
        case Unfit(refused, found):
            return Outcome(subject(asked.site, asked.hosts), refused, (), errors=found)
        case NoRecipe() as answer:
            s = subject(asked.site, asked.hosts)
            v = unreadable_verdict(answer, on_site(fs, s.hosts))
            if v.refusals:
                return Outcome(s, Refused(repair=Repair.REFUSED, candidate=None, reasons=v.refusals), v.checked)
            return Outcome(s, Unread(repair=Repair.UNREADABLE, reason=answer.reason, quote=answer.quote), v.checked)
        case Given() as g:
            return judged_recipe(g, asked, fs)


def judged_recipe(g: Given, asked: Drafted, fs: Sequence[Festival]) -> Outcome | Unanswered:
    """The check of a drafted recipe: what it reads, held to the recipe it repairs (check) and to what its pages are
    stated to show (misread); refused at the first read that had to be stopped."""
    recipe = g.recipe
    s = subject_of(asked, recipe)
    here = on_site(fs, s.hosts)
    looks, unanswered, stopped = replayed(recipe, here)
    if not stopped and unanswered.why:
        return unanswered
    if not stopped and not looks:
        return Unanswered({f.id: 'no snapshot of its page' for f in here})
    pages_stated = held_to(asked.site, here)
    v = check(recipe, s, fs, looks)
    refusals = (stopped,) if stopped else (*v.refusals, *misread(pages_stated, looks))
    version = recipe_version(recipe)
    if refusals:
        refused = Refused(repair=Repair.REFUSED, candidate=version, reasons=refusals)
        return Outcome(s, refused, v.checked, looks=looks, stated=pages_stated)
    proposed = Proposed(repair=Repair.PROPOSED, candidate=version, changes=v.changes)
    return Outcome(s, proposed, v.checked, recipe, looks, pages_stated)


def held_to(site: str, fs: Sequence[Festival]) -> tuple[StatedPage, ...]:
    """What the pages a recipe of the site is held to (to_state) are stated to show, once each is."""
    have = stated(site)
    if missing := [f for f in fs if f.id in to_state(fs) and f.id not in have]:
        sys.exit(f'{site}: {state_first(site, missing)}')
    return tuple(have[i] for i in to_state(fs))


def state_first(site: str, fs: Sequence[Festival]) -> str:
    """What to do about pages not stated yet, writing the prompt an agent states one by (recipe-SITE.state.md)."""
    questions = [StatementQuestion(festival=f.title, text=tickets_statement.page_text(f.id) or '') for f in fs]
    files.write(state_path(site), message(prompts.current('page_statement'), *questions))
    ids = ', '.join(str(f.id) for f in fs)
    return (
        f'what the pages of {ids} show is not stated, as they are kept now, so no recipe can be held to it. Have two '
        f'models read them: {COMMAND} state {site}; or state each yourself, as {shown(state_path(site))} asks: '
        f'{COMMAND} state {site} --festival {fs[0].id} < STATEMENT. Only the admin accepts a recipe held to your own'
    )


def subject_of(asked: Drafted, recipe: Recipe) -> Subject:
    """The site a draft's recipe repairs: the hosts it was asked for, and any more the recipe names."""
    return subject(asked.site, (*asked.hosts, *recipe.hosts))


# ---- a model's draft


def request_of(a: Asking, cap: ask.Cap) -> ask.Request:
    """The repair's question, as MODEL is asked it."""
    return ask.Request(
        MODEL,
        a.prompt,
        a.prompt.message(a.question),
        f'{a.subject.site} recipe_repair',
        'recipe_repair',
        most_out=OUTPUT_TOKENS,
        cap=cap,
    )


ASKS: tuple[Name, ...] = ('page_statement', 'recipe_repair')  # the prompts ask puts to models


def not_again(s: Subject, asks: Sequence[Name], *, again: bool = False) -> str | None:
    """Why models may not be asked about the recipe as it stands: a repair of it waits for a person, or, unless a person
    says to ask again, a repair of it is recorded that models were asked for by one of these prompts as it is now,
    whatever came of it. None when they may."""
    site, broken = s.site, s.broken
    if (w := standing(site)) and STANDING[w.outcome.repair].waits and w.broken == broken:
        return (
            f'a repair waits for a person ({w.outcome.repair}, {w.at:%Y-%m-%d}); nothing asked: settle it '
            f'first: {COMMAND} accept {site} --by admin, or recipe refuse {site} --by admin'
        )
    hashes = {prompts.current(n).hash for n in asks}
    before = [e for e in repairs(site) if isinstance(e.by, Model) and e.broken == broken and e.prompt in hashes]
    if before and not again:
        return (
            f'models were asked about this recipe by this prompt on {before[-1].at:%Y-%m-%d}: '
            f'{before[-1].outcome.repair}; nothing asked: draft it ({COMMAND} draft {site}), or, to pay for another '
            'answer, add --again'
        )
    return None


def ask_once(s: Subject, asks: Sequence[Name], *, again: bool) -> None:
    """Stop, before anything is spent, when models may not be asked (not_again)."""
    if why_not := not_again(s, asks, again=again):
        sys.exit(f'{s.site}: {why_not}')


def model_draft(client: ask.Client, a: Asking, fs: Sequence[Festival], cap: ask.Cap) -> Outcome | Unanswered | Declined:
    """The check of the first draft of MODEL's that passes, or of its last one, after CALLS requests or when no more is
    made (its reply cut short, a call that failed, the cap or the month's budget reached), each it gives kept
    (recipe-SITE.given.json) with the question it answers (save_question); a refused one's errors, and what it read, go
    back to it. Or why it gave none."""
    refused: list[Outcome] = []

    def run(text: str) -> Outcome | Unanswered | list[str]:
        asked = save_question(a)
        files.write(given_path(asked.site), text + '\n')
        got = judged(asked, text, fs)
        if isinstance(got, Unanswered) or not isinstance(got.outcome, Refused):
            return got
        refused.append(got)
        return [*findings(got), 'Call the tool again with the whole corrected draft.']

    match ask.called(client, request_of(a, cap), run, CALLS):
        case Declined() as d if refused:
            print(f'{a.subject.site}: no more drafts asked for: {d.cause}: {d.why}')
            return refused[-1]
        case got:
            return got


# ---- what the pages show, by models


def state_pages(
    client: ask.Client, s: Subject, fs: Sequence[Festival], cap: ask.Cap
) -> dict[int, StatedPage] | Disputed | Declined:
    """What two models say each page to show whoever drafts (to_show) shows, each kept (tickets_statement.keep) and
    printed as it is made; one they stated before is not asked about. Or the first page no two of them read alike, or
    why fewer than two read one: no further page is asked about."""
    here = on_site(fs, s.hosts)
    have = {i: p for i, p in stated(s.site).items() if p.by != 'agent'}
    out: dict[int, StatedPage] = {}
    for f in (f for f in here if f.id in to_show(here)):
        if f.id not in have:
            text = tickets_statement.page_text(f.id) or ''
            print(f'{f.id}: what its page shows is asked, of {len(text):,} characters of text')

            def told(model: Model, page_shows: PageShows, event_id: int = f.id) -> None:
                print('\n'.join(f'{event_id}: {model} says: {x}' for x in shown_words(page_shows)))

            q = StatementQuestion(festival=f.title, text=text)
            match tickets_statement.ask_readers(client, f.id, q, cap, told):
                case StatedPage() as page:
                    tickets_statement.keep(s.site, page)
                    have[f.id] = page
                case other:
                    return other
        out[f.id] = have[f.id]
        print('\n'.join(f'{f.id}: {said_by(have[f.id])}: {x}' for x in shown_words(have[f.id].shows)))
    return out


# ---- writing


class From(NamedTuple):
    """Where a repair comes from: who made its candidate, or settles it; the prompt that answered, archived; and what
    the site's pages are stated to show, which it is held to."""

    by: Maker
    prompt: str
    stated: tuple[StatedPage, ...] = ()


def entry_of(s: Subject, outcome: Settled | NoVerdict | Disputed, checked: Sequence[Checked], of: From) -> RepairEntry:
    """A repair of the site, on the reads it was checked on."""
    return RepairEntry(
        at=now(),
        site=s.site,
        hosts=s.hosts,
        broken=s.broken,
        prompt=of.prompt,
        by=of.by,
        stated=of.stated,
        checked=tuple(checked),
        outcome=outcome,
    )


def write(db: sqlite_db.Reader, entry: RepairEntry, proposal: Recipe | None = None) -> None:
    """Record a repair: its entry in the site's repairs; the recipe that waits for a person when it is proposed, or
    none when another repair stands in its place (a draft the check refused leaves it waiting); and what the site's
    festivals wait for (tickets/status.csv)."""
    if (proposal is None) != (entry.outcome.repair != Repair.PROPOSED):
        raise ValueError(f'a {entry.outcome.repair} repair {"has no" if proposal else "needs its"} proposal')
    append_repair(entry)
    path = proposal_path(entry.site)
    if proposal is not None:
        files.write(path, dumped_recipe(proposal))
    elif STANDING[entry.outcome.repair].stands:
        path.unlink(missing_ok=True)
    _ = status(db)


def waiting_repair(s: Subject) -> RepairEntry:
    """The site's repair that stands, while it waits for a person and its recipe stands as it repaired it."""
    if not (last := standing(s.site)) or not STANDING[last.outcome.repair].waits:
        sys.exit(f'{s.site}: no repair waits for a person')
    if last.broken != s.broken:
        sys.exit(f'{s.site}: its recipe changed since its repair was proposed; draft it again')
    return last


def proposal(s: Subject, entry: RepairEntry) -> Recipe:
    """The recipe the repair proposed, as its file holds it, which must be that version."""
    path = proposal_path(s.site)
    if not path.exists():
        sys.exit(f'{shown(path)}: missing, though {s.site} has a proposed repair')
    recipe = RECIPE.validate_json(raw := path.read_bytes())
    if not isinstance(entry.outcome, Proposed) or version(recipe, raw) != entry.outcome.candidate:
        sys.exit(f'{shown(path)}: not the recipe its repair proposed; refuse it and propose again')
    return recipe


# ---- who may accept


def for_the_admin(
    by: Maker, changes: Sequence[Change], pages_stated: Sequence[StatedPage], looks: Mapping[int, Look]
) -> str | None:
    """Why only the admin may accept a repair, on its live reads; None when who accepts it may. The admin accepts any;
    an agent or a model, one that changes nothing and is held to what two readers say its pages show, none of its
    drafter's word, which they still show."""
    match by:
        case 'admin':
            return None
        case 'agent' | Model():
            if changes:
                return 'it changes what the site reads'
            if not pages_stated or any(p.by == 'agent' for p in pages_stated):
                return 'no two readers say what its pages show'
            if misread(pages_stated, looks):
                return 'a page reads otherwise live than its readers say'
            return None


# ---- what a person sees


COMMAND = 'mise run tickets -- recipe'
FILL = f'{COMMAND} fill'
# who reads, in what a person sees
DRAFT = 'the draft'
PROPOSAL = 'the proposal'
LIVE = f'{PROPOSAL}, live,'


def no_tickets(entry: LogEntry) -> str:
    """What a read of a page that gave no tickets says."""
    match entry:
        case Failed():
            return f'{entry.status}: {entry.why}'
        case Read(status=Status.CLOSED):
            return f'closed: {entry.notice!r}'
        case Read():
            return 'no tickets listed'


def kept_page(event_id: int) -> str:
    """Where the festival's snapshot keeps its page's text, or what it keeps instead."""
    if not (kept := snapshot(event_id)):
        return 'none kept'
    _, folder = kept
    text = Archive(folder).text
    return str(shown(text)) if text.exists() else f'{shown(folder)} (no page.txt: its pages were fetched, not opened)'


def in_words(x: Said) -> str:
    """A ticket as it is stated or read, in a line."""
    if x['pays'] is None:
        cost = 'no price shown'
    else:
        cost = f'price {x["price"]!r}, fee {x["fee"] or "none"}, a buyer pays {x["pays"]}'
    second = f', or {x["second"]}' if x['second'] else ''
    return f'{x["name"]!r}: {cost}{second}' + (f', sold out ({x["sold_out"]!r})' if x['sold_out'] else '')


def shown_words(x: PageShows) -> list[str]:
    """What a page is stated to show, a line for each ticket."""
    match x:
        case TicketsListed():
            return [in_words(stated_as(t)) for t in x.tickets]
        case SalesClosed():
            return [f'its sales are closed: {x.quote!r}']
        case _:
            return ['it lists nothing']


def said_by(page: StatedPage) -> str:
    return 'an agent says' if page.by == 'agent' else f'{" and ".join(page.by)} say'


def each_ticket(look: Look, page: StatedPage | None, before: Read | None, by: str) -> list[str]:
    """Each ticket of a festival a candidate read, or that is stated: the text of its row, what it is stated to be,
    what the candidate reads, and what the latest read with rows had by its key."""
    entry = look.entry
    old = {r.key: r for r in before.rows} if before else {}
    rows = entry.rows if isinstance(entry, Read) else ()
    texts = {r.key: collapsed(t) for r, t in zip(rows, look.texts, strict=False)}
    listed = page.shows.tickets if page and isinstance(page.shows, TicketsListed) else ()
    out: list[str] = []
    for t, r in alongside(listed, rows):
        out += ['', f'  {r.name if r else collapsed(t.name) if t else ""}']
        if r and r.key in texts:
            out.append(f'    on the page: {texts[r.key]}')
        if page:
            out.append(f'    {said_by(page)}: {in_words(stated_as(t)) if t else "no such ticket"}')
        out.append(f'    {by} reads: {in_words(read_as(r)) if r else "no such ticket"}')
        if r and r.sold_out and t and t.sold_out == 'not_shown':
            out.append("    the page's text has no words for it being sold out")
        if before:
            had = in_words(read_as(old[r.key])) if r and r.key in old else 'no ticket by its key'
            out.append(f'    latest read, {before.at:%Y-%m-%d}: {had}')
    gone = [r for k, r in old.items() if k not in {r.key for r in rows}]
    return out + (['', '  no longer read:', *(f'    {in_words(read_as(r))}' for r in gone)] if gone else [])


def compared(
    fs: Sequence[Festival],
    looks: Mapping[int, Look],
    pages_stated: Sequence[StatedPage],
    o: Settled,
    by: str,
) -> list[str]:
    """Each festival a candidate was checked on, as a person deciding on it sees it: its title, id and ticket page,
    where its snapshot keeps its page, what the candidate changes of it, what its page is stated to show and by whom
    when it lists no ticket or reads as none, and each of its tickets (each_ticket; by: the candidate, and what it
    read)."""
    by_id = {f.id: f for f in fs}
    said_of = {p.event_id: p for p in pages_stated}
    changes = o.changes if isinstance(o, Proposed | Accepted) else ()
    out: list[str] = []
    for event_id, look in looks.items():
        f, entry, page = by_id[event_id], look.entry, said_of.get(event_id)
        out += [
            '',
            f'{f.title} ({event_id})',
            f'  ticket page: {f.page.url if f.page else entry.page}',
            f'  snapshot: {kept_page(event_id)}',
            *(f'  {said("repair_change", c.change, c)}' for c in changes if of_festival(c) == event_id),
        ]
        if page is None:
            out.append('  what its page shows is not stated')
        elif not isinstance(page.shows, TicketsListed):
            out.append(f'  {said_by(page)}: {shown_words(page.shows)[0]}')
        if isinstance(entry, Failed) or not entry.rows:
            out.append(f'  {by} reads: {no_tickets(entry)}')
        out += each_ticket(look, page, with_rows(f.log), by)
    return out


# ---- commands


def of_festival(c: Change) -> int | None:
    """The festival whose read shows a change; None for a change of the recipe itself."""
    match c:
        case SettingChanged() | NewSite():
            return None
        case _:
            return c.event_id


def printed(o: Settled) -> list[str]:
    """An outcome's lines: each reason it is refused, or how many changes it makes and those of the recipe itself
    (compared() shows each festival's)."""
    match o:
        case Refused() | Rejected():
            return [f'{o.repair}: {said("repair_refusal", x.refusal, x)}' for x in o.reasons]
        case Unread():
            return [f'unreadable: {o.reason}, {o.quote!r}']
        case Proposed() | Accepted():
            own = [f'  {said("repair_change", x.change, x)}' for x in o.changes if of_festival(x) is None]
            n = len(o.changes)
            return [f'passes, {f"with {n} change{'s' * (n > 1)}, each below:" if n else "changing nothing"}', *own]


def read_lines(looks: Mapping[int, Look]) -> list[str]:
    """Each ticket a candidate read of each festival, or what it read instead."""
    return [
        f'{i}: read {x}'
        for i, look in looks.items()
        for x in (
            [in_words(read_as(r)) for r in look.entry.rows]
            if isinstance(look.entry, Read) and look.entry.rows
            else [no_tickets(look.entry)]
        )
    ]


def findings(o: Outcome) -> list[str]:
    """What a check says of a draft to whoever drafted it: each ticket read, then each error, or that it passes."""
    return [*read_lines(o.looks), *printed(o.outcome), *o.errors]


def told(site: str, o: Settled, festivals_: list[str]) -> None:
    """Print an outcome, then each festival it was checked on (compared)."""
    print('\n'.join([*(f'{site}: {x}' for x in printed(o)), *festivals_]))


def said(point: Point, key: str, x: Refusal | Change) -> str:
    """A reason or a change: its state, what its criterion says, and its record's other fields."""
    fields = JSON.validate_python(x.model_dump(mode='json', exclude={'refusal', 'change'}))
    return f'{key} ({states.state(point, key).criterion})' + (
        f': {json.dumps(fields, ensure_ascii=False)}' if fields else ''
    )


MAKER: TypeAdapter[Maker] = TypeAdapter(Maker)


def maker(by: str) -> Maker:
    """Who --by names: agent, admin, or a model."""
    try:
        return MAKER.validate_python(by)
    except ValidationError:
        sys.exit(f'--by {by}: agent, admin, or one of the models: {", ".join(Model)}')


def cmd_state(db: sqlite_db.Reader, site: str, hosts: Sequence[str], event_id: int, text: str) -> None:
    """Keep what an agent says a festival's page shows, given as JSON (records.Statement), once the page bears it out;
    print each error, exiting 1 with nothing written, when it has any."""
    s = subject(site, hosts)
    if event_id not in {f.id for f in on_site(festivals(db, today()), s.hosts)}:
        sys.exit(f'{event_id}: no festival to come with its ticket page on {", ".join(s.hosts)}')
    if (page := tickets_statement.page_text(event_id)) is None:
        sys.exit(f'{event_id}: no snapshot of its page to hold a statement to: {COMMAND} snapshot {site} < DRAFT')
    match tickets_statement.given(text, page):
        case list() as found:
            sys.exit('\n'.join([*(f'{event_id}: {x}' for x in found), f'{event_id}: nothing written; correct it']))
        case page_shows:
            tickets_statement.keep(site, mine := tickets_statement.of_page(event_id, page, page_shows, 'agent'))
    print('\n'.join(f'{event_id}: {said_by(mine)}: {x}' for x in shown_words(mine.shows)))
    print(f"{event_id}: kept; a recipe is held to it, and only the admin accepts one held to an agent's word")


def cmd_draft(db: sqlite_db.Reader, site: str, hosts: Sequence[str]) -> None:
    """The site's question, to draft its recipe from (save_question), once the pages it shows are stated."""
    fs = festivals(db, today())
    s = undrafted(site, hosts, fs)
    here = on_site(fs, s.hosts)
    have = stated(site)
    if missing := [f for f in here if f.id in to_show(here) and f.id not in have]:
        sys.exit(f'{site}: {state_first(site, missing)}')
    a = asking(s, fs, {i: p for i, p in have.items() if i in to_state(here)})
    _ = save_question(a)
    unseen = [f.id for f in here if not opened(f.id)]
    unshown = [f.event_id for f in a.question.festivals if f.shown is None and f.event_id not in unseen]
    print(
        f'Draft {site}, as {shown(prompt_path(site))} asks: a recipe, or that none can read it'
        + (
            f'; it shows the pages of {SHOWN} festivals, and the check also reads those of '
            f'{", ".join(map(str, unshown))}, in {shown(data(SNAPSHOTS))}/<id>/'
            if unshown
            else ''
        )
        + (
            f'; {", ".join(map(str, unseen))} have no snapshot of a page opened in a browser: once the draft is a '
            f'recipe, keep their pages: mise run tickets -- recipe snapshot {site} < DRAFT'
            if unseen
            else ''
        )
        + f'; then give it, as JSON on standard input: {FILL} {site} < DRAFT'
    )


def cmd_fill(db: sqlite_db.Reader, site: str, text: str) -> None:
    """Check a draft of the site, given as JSON, and keep it as the site's when it passes, to be proposed; print each
    ticket it reads, and each error, exiting 1 with nothing written when it has any."""
    fs = festivals(db, today())
    o = judged(asked_of(site), text, fs)
    if isinstance(o, Unanswered):
        unanswerable(site, o, 'DRAFT', f'recipe fill {site} < DRAFT')
    print('\n'.join(f'{site}: {x}' for x in findings(o)))
    if isinstance(o.outcome, Refused):
        sys.exit(f'{site}: nothing written; correct the draft and fill it again')
    print('\n'.join(compared(fs, o.looks, o.stated, o.outcome, DRAFT)))
    files.write(draft_path(site), RecipeDraft.model_validate_json(text).dumped())
    print(f'{site}: kept as {shown(draft_path(site))}; then: mise run tickets -- recipe propose {site}')


def cmd_snapshot(db: sqlite_db.Reader, site: str, text: str) -> None:
    """Read each festival on the site live by a draft's recipe, given as JSON, keeping each page as its snapshot;
    nothing is logged, and nothing compared. What each page shows is then to be stated, unless its text is as it was."""
    asked = asked_of(site)
    match given(text):
        case Given(_, recipe):
            s = subject_of(asked, recipe)
        case Unfit(_, found):
            sys.exit('\n'.join([*(f'{site}: {x}' for x in found), f'{site}: nothing read']))
        case NoRecipe():
            sys.exit(f'{site}: the draft is no recipe to read by')
    here = pages(festivals(db, today()), s.hosts)
    for f, page in here:
        match tickets_replay.live(recipe, f.id, page, 'always'):
            case Declined() as d:
                sys.exit(f'{f.id}: {d.why}')
            case TimedOut(seconds):
                sys.exit(f'{f.id}: stopped, as reading its page by the draft took more than {seconds} s; nothing kept')
            case Look(entry, kept=kept):
                said = entry.why if isinstance(entry, Failed) else f'{len(entry.rows)} rows'
                print(f'{f.id}: {entry.status} ({said}), kept in {shown(kept) if kept else "no snapshot"}')
    have = stated(site)
    if missing := [f for f, _ in here if f.id in to_state([f for f, _ in here]) and f.id not in have]:
        print(f'{site}: {state_first(site, missing)}')


def unanswerable(site: str, unanswered: Unanswered, draft: str, then: str) -> NoReturn:
    """Stop at pages kept that cannot answer a draft (the file, draft), saying how to keep them again, then what to
    run."""
    sys.exit(
        unanswered.told(
            site,
            f'read their pages by the draft, keeping them: mise run tickets -- recipe snapshot {site} < {draft}; '
            f'then: mise run tickets -- {then}',
        )
    )


def cmd_propose(db: sqlite_db.Reader, site: str, by: Maker) -> None:
    """Record the check of the site's draft (settle)."""
    if not (path := draft_path(site)).exists():
        sys.exit(f'{site}: no draft that passes; give one: {FILL} {site} < DRAFT')
    asked = asked_of(site)
    fs = festivals(db, today())
    o = judged(asked, path.read_bytes(), fs)
    if isinstance(o, Unanswered):
        unanswerable(site, o, str(shown(path)), f'recipe propose {site} --by {by}')
    settle(db, fs, o, asked.prompt, by)


def cmd_ask(db: sqlite_db.Reader, site: str, hosts: Sequence[str], client: ask.Client, *, again: bool = False) -> None:
    """Ask models for the site's repair: two readers what its pages show, a third where they differ (states_by_models),
    then MODEL for a draft held to that, whose check is recorded as propose does (settle). Whatever ends it once it cost
    something is recorded: a page no two read alike (disputed), or that no draft could be checked (no_verdict). Nothing
    is asked, or recorded, when it may not be asked again (not_again)."""
    fs = festivals(db, today())
    s = undrafted(site, hosts, fs)
    ask_once(s, ASKS, again=again)
    if not to_show(on_site(fs, s.hosts)):
        sys.exit(
            f'{site}: none of its snapshots holds a page opened in a browser, to show the models; draft its recipe: '
            f'{COMMAND} draft {site}'
        )
    given_path(site).unlink(missing_ok=True)
    print(f'{site}: asking models costs ${MOST_USD:.2f} at most in all')
    a = Paid(db, s, ask.Cap(MOST_USD))
    pages_stated = states_by_models(a, fs, client)
    a.stated = tuple(pages_stated.values())
    asked = asking(s, fs, pages_stated)
    q = asked.question
    if not any((f.shown and f.shown.html) or isinstance(f.stated, SalesClosed) for f in q.festivals):
        why_not = 'no part of a page holds the tickets stated, or the pages list none'
        a.bill()
        sys.exit(f'{site}: nothing to draft from: {why_not}; {a.unsettled("page_statement", why_not)}')
    part = sum(len(f.shown.html or '') for f in q.festivals if f.shown)
    print(f'{site}: a draft is asked of {MODEL}, by {len(q.model_dump_json()):,} characters, {part:,} of them of pages')
    o = a.recorded('recipe_repair', lambda: model_draft(client, asked, fs, a.cap))
    a.bill()
    path = shown(given_path(site))
    match o:
        case Declined():
            recorded = a.unsettled('recipe_repair', f'{o.cause}: {o.why}')
            sys.exit(f'{site}: {MODEL} gave no draft to check: {o.cause}: {o.why}; {recorded}')
        case Unanswered():
            print(f'{site}: {a.unsettled("recipe_repair", "; ".join(o.why.values()))}')
            unanswerable(site, o, str(path), f'recipe fill {site} < {path}, and recipe propose {site} --by {MODEL}')
        case Outcome():
            settle(db, fs, o, asked.prompt.hash, MODEL)


def cmd_state_by_models(
    db: sqlite_db.Reader, site: str, hosts: Sequence[str], client: ask.Client, *, again: bool = False
) -> None:
    """Ask two readers what the site's pages show, a third where they differ, and keep it for a draft to be held
    to."""
    fs = festivals(db, today())
    s = subject(site, hosts)
    ask_once(s, ('page_statement',), again=again)
    if not to_show(on_site(fs, s.hosts)):
        sys.exit(f'{site}: none of its snapshots holds a page opened in a browser, for a model to read its text')
    a = Paid(db, s, ask.Cap(MOST_USD))
    _ = states_by_models(a, fs, client)
    a.bill()
    print(f'{site}: kept in {shown(tickets_statement.stated_path(site))}; then: {COMMAND} draft {site}')


@dataclass
class Paid:
    """An asking of models about a site, all its requests under one cap, and what is recorded once it was paid for."""

    db: sqlite_db.Reader
    subject: Subject
    cap: ask.Cap
    stated: tuple[StatedPage, ...] = ()
    before: int = field(default_factory=lambda: len(Spent.read()))  # the ledger's lines before it

    def bill(self) -> None:
        """Print what each request cost, by the ledger, and all of them."""
        site = self.subject.site
        for r in Spent.read()[self.before :]:
            print(f'{site}: {r.step}, {r.model}: {r.input_tokens:,} tokens in, {r.output_tokens:,} out, ${r.usd:.4f}')
        print(f'{site}: ${self.cap.spent:.2f} spent asking models')

    def record(self, prompt: Name, outcome: NoVerdict | Disputed) -> str:
        """Record how it ended, when it was paid for: what was recorded."""
        if not self.cap.spent:
            return 'nothing recorded'
        hash_ = prompts.current(prompt).archive().hash
        write(self.db, entry_of(self.subject, outcome, (), From(MODEL, hash_, self.stated)))
        return f'recorded {outcome.repair}'

    def unsettled(self, prompt: Name, why: str) -> str:
        return self.record(prompt, NoVerdict(repair=Repair.NO_VERDICT, why=why))

    def recorded[R](self, prompt: Name, do: Callable[[], R]) -> R:
        """What doing it gives; whatever stops it, a person at the keyboard included, is recorded."""
        try:
            return do()
        except BaseException as e:
            _ = self.unsettled(prompt, why(e))
            raise


def states_by_models(a: Paid, fs: Sequence[Festival], client: ask.Client) -> dict[int, StatedPage]:
    """What two models say the site's pages show (state_pages); stopped where there is none, recorded once paid for."""
    site = a.subject.site
    match a.recorded('page_statement', lambda: state_pages(client, a.subject, fs, a.cap)):
        case Declined() as d:
            a.bill()
            recorded = a.unsettled('page_statement', f'{d.cause}: {d.why}')
            sys.exit(f'{site}: no two models read its pages: {d.cause}: {d.why}; {recorded}')
        case Disputed() as d:
            a.bill()
            recorded = a.record('page_statement', d)
            sys.exit(
                f'{site}: no two models say the same of what the page of {d.event_id} shows; nothing drafted; '
                f'{recorded}; state it yourself: {COMMAND} state {site} --festival {d.event_id} < STATEMENT'
            )
        case pages_stated:
            return pages_stated


def settle(db: sqlite_db.Reader, fs: Sequence[Festival], o: Outcome, prompt: str, by: Maker) -> None:
    """Record the check of a site's draft, which answered prompt: refused (a repair that waits still waits), or proposed
    or unreadable (the draft goes, and its proposal waits for a person, in place of any that did)."""
    site = o.subject.site
    write(db, entry_of(o.subject, o.outcome, o.checked, From(by, prompt, o.stated)), o.recipe)
    told(site, o.outcome, [*(f'{site}: {x}' for x in o.errors), *compared(fs, o.looks, o.stated, o.outcome, DRAFT)])
    if isinstance(o.outcome, Refused):
        waits = (w := standing(site)) is not None and STANDING[w.outcome.repair].waits
        last = f' (its last one is {shown(p)})' if (p := given_path(site)).exists() else ''
        sys.exit(
            f'{site}: refused; correct the draft{last} and fill it again: {FILL} {site} < DRAFT'
            + ('; the repair that waits for a person still waits' if waits else '')
        )
    stated_path = tickets_statement.stated_path(site)
    for path in (
        draft_path(site),
        asked_path(site),
        prompt_path(site),
        given_path(site),
        state_path(site),
        stated_path,
    ):
        path.unlink(missing_ok=True)
    print(f'then: mise run tickets -- recipe accept {site}, or recipe refuse {site}')


def cmd_accept(db: sqlite_db.Reader, site: str, by: Maker) -> None:
    """Read each festival on the site live by the proposal, and write it as the site's recipe when those reads pass
    the check, else record it rejected; when a page could not answer, or no festival is left to read, record
    nothing."""
    s = subject(site, pending_hosts(site))
    entry = waiting_repair(s)
    if isinstance(entry.outcome, Unread):
        sys.exit(
            f'{site}: its answer is that no recipe can read it ({entry.outcome.reason}: {entry.outcome.quote!r}); '
            f'accept it by writing a site claim for {", ".join(s.hosts)} (docs/concepts/claims.md), which settles '
            f'it, or refuse it: mise run tickets -- recipe refuse {site}'
        )
    candidate = proposal(s, entry)
    s = subject(site, candidate.hosts)
    fs = on_site(festivals(db, today()), s.hosts)  # as they were before these reads
    if not fs:
        sys.exit(
            f'{site}: no festival to come has its ticket page on {", ".join(s.hosts)}, to read by the proposal; '
            f'nothing recorded: refuse it, or accept it once one has: mise run tickets -- recipe refuse {site}'
        )
    on, of = Site(candidate, recipe_version(candidate)), From(by, entry.prompt, entry.stated)
    seen = answered((f.id, tickets_replay.live(candidate, f.id, page, 'broken')) for f, page in pages(fs, s.hosts))
    looks, unanswered, stopped = seen
    if unanswered.why and not stopped:
        sys.exit(unanswered.told(site, 'the proposal still waits: accept it again later, or refuse it'))
    v = check(candidate, s, fs, looks)
    if refusals := (*([stopped] if stopped else []), *v.refusals):
        rejected = Rejected(repair=Repair.REJECTED, candidate=on.version, reasons=refusals)
        write(db, entry_of(s, rejected, v.checked, of))
        told(site, rejected, compared(fs, looks, entry.stated, rejected, LIVE))
        sys.exit(f'{site}: its live reads reject the proposal; nothing else written')
    accepted = Accepted(  # the one place a repair is accepted
        repair=Repair.ACCEPTED, recipe=on.version, changes=v.changes, reads=tuple(c.at for c in v.checked)
    )
    if why_not := for_the_admin(by, accepted.changes, entry.stated, looks):
        told(site, accepted, compared(fs, looks, entry.stated, accepted, LIVE))
        sys.exit(
            f'{site}: this waits for the admin: {why_not}; nothing recorded, the proposal still waits: '
            f'mise run tickets -- recipe accept {site} --by admin, or recipe refuse {site} --by admin'
        )
    done = entry_of(s, accepted, v.checked, of)
    files.write(data(SITES) / f'{site}.json', proposal_path(site).read_bytes())
    for event_id, look in looks.items():
        append(event_id, look.entry)
    write(db, done)
    print(f'{site}: accepted as {on.version}')
    told(site, accepted, compared(fs, looks, entry.stated, accepted, LIVE))
    print('Then: mise run tickets -- record ID for each festival whose first read the changes leave behind')


def pending_hosts(site: str) -> tuple[str, ...]:
    return last.hosts if (last := standing(site)) else ()


def cmd_refuse(db: sqlite_db.Reader, site: str, by: Maker) -> None:
    """Refuse the site's repair that waits for a person."""
    s = subject(site, pending_hosts(site))
    entry = waiting_repair(s)
    candidate = entry.outcome.candidate if isinstance(entry.outcome, Proposed) else None
    rejected = Rejected(repair=Repair.REJECTED, candidate=candidate, reasons=(ByPerson(refusal=RepairRefusal.PERSON),))
    write(db, entry_of(s, rejected, (), From(by, entry.prompt, entry.stated)))
    print(f'{site}: rejected')
