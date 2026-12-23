"""Repairing a ticket site's recipe, or writing one for a new site (pipeline/tickets.py, recipe), by an agent or a
model and a person, so that the recipe that reads the site's pages is one a check passed and a person accepted:

    mise run tickets -- recipe draft SITE [--host H]  # the question (tickets/drafts/)
    mise run tickets -- recipe snapshot SITE < DRAFT  # read the site's pages by a draft, keeping each as its snapshot
    mise run tickets -- recipe fill SITE < DRAFT      # check a draft, and keep it as the site's when it passes
    mise run tickets -- recipe ask SITE [--host H] [--again]  # the same question, asked of a model, its draft proposed
    mise run tickets -- recipe propose SITE   # record the draft's check: proposed, refused or unreadable
    mise run tickets -- recipe accept SITE    # read the site's pages by the proposal, and write it if they pass
                                              # and who accepts may (may_accept)
    mise run tickets -- recipe refuse SITE    # reject the proposal

A draft is a records.RecipeDraft, JSON on the command's standard input or a model's tool input: how each field of a
ticket is read or that the page shows none, the recipe's other settings, and the tickets its drafter sees on the pages
(sees); or that no recipe can read the site, why (an unreadable state) and words of its page that show it. Every field
is given: a left out one is an error naming it. drafted_recipe makes the site's recipe of it, so no drafter writes a
recipe's file.

draft writes recipe-SITE.prompt.md, the repair prompt (pipeline/tickets/prompts/recipe-repair.md, with the draft's
schema) and its question: the site's recipe, and for each festival on the site, its latest failed read and its faults
(layout_fault) and the tickets of its latest read with rows; and, for SHOWN of them at most, those that failed last,
its page as its snapshot holds it, without its scripts. recipe-SITE.asked.json is what it asked (records.Drafted): the
hosts of the site's pages, the festivals whose tickets the draft states, as the question shows their pages, and the
prompt, archived. fill writes recipe-SITE.json, the draft, once it passes.

ask puts that question to MODEL (extract/ask.py, called), which gives its draft by calling a tool, checked as fill
checks one; the errors go back to it as the call's result, for CALLS requests at most, and the check of its last draft
is recorded as propose does; when it was paid for and gave none that could be checked, a no_verdict repair is. Each
draft it gives is kept as recipe-SITE.given.json until one is proposed. No request is made that could take what asking
costs past MOST_USD: the first by its tokens as Claude's API counts them, each written to its cache, and OUTPUT_TOKENS
of answer, a reply's ceiling, those after it by what was spent and the same of theirs. A site with no snapshot of a page
opened in a browser is not asked about: its question would show the model none of its pages. Nor is one with a repair
that waits for a person, nor, but with --again, one whose recipe, as it stands, MODEL was asked to repair by the same
prompt (not_again).

The check (judged) reads each festival's snapshot again by the draft's recipe (tickets_reading.Kept: no network),
through the same reading as a live read, in a process of its own that is killed when it takes too long
(tickets_replay.py), shown to its drafter or not, and refuses the draft, for each reason a repair_refusal state, one of
them each ticket it reads otherwise than its drafter states it; or lists what it changes, each a repair_change state:
every setting that differs from the recipe it repairs but where its rows and fields are, every field of a ticket that
differs from the festival's latest read, and the amounts of money in a ticket's text that none of its fields explains.
It catches a recipe that disagrees with its drafter, not a drafter who misreads the page. A read says something of the
draft only when its page answered (JUDGES): a page its snapshot does not hold (the draft reads another address than the
snapshot's read did), or that refused or did not answer, stops the check with nothing recorded, until recipe snapshot
reads each festival on the site by the draft and keeps them. A read that broke its recipe keeps its snapshot (tickets
read, the monthly run).

propose records the check's outcome (a repair state) in the site's repairs (tickets/repairs/SITE.jsonl, each line a
records.RepairEntry): refused, a repair that waits for a person still waits; proposed, its recipe waits in
tickets/proposed/SITE.json; unreadable, its answer waits in the repair. Either stands in place of the repair before it
(tickets_store.standing). While one waits, the site's festivals that wait for its recipe, or its fix, wait for
recipe_review instead (tickets_state.reviewed). accept reads each festival on the site live by the proposal, one read
each, and checks those reads the same way: when they pass, it writes the proposal as the site's recipe
(tickets/sites/SITE.json, the version its reads name), logs the reads and records the repair accepted; else it records
it rejected, logging nothing. A page that did not answer, or no festival left to read, records nothing. An unreadable
answer is settled by a site claim for the site's hosts (pipeline/claims.py), which accept says how to write, or
rejected. Only write() writes the repairs and the proposals, and what the site's festivals wait for with them; only
accept makes an accepted repair, and only when may_accept lets who accepts it: the admin any repair, an agent or a model
only one whose live reads change nothing; else it records nothing, and the proposal waits for the admin.

fill, propose and accept print each festival the candidate was checked on side by side (compared): its title, id and
ticket page, where its snapshot keeps its page's text, what the candidate changes of it, and the tickets of its latest
read with rows beside the candidate's.
"""

import datetime as dt
import json
import re
import sys
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import islice, zip_longest
from pathlib import Path
from types import MappingProxyType
from typing import Literal, NamedTuple, NoReturn

from pydantic import TypeAdapter, ValidationError

from pipeline import claims, data, files, states, tickets_replay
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
    Drafted,
    Failed,
    FestivalsMisstated,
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
    NewSite,
    NewTickets,
    NoRecipe,
    NotRead,
    NoVerdict,
    OtherSite,
    PageDraft,
    PriceUnquoted,
    Proposed,
    QuestionTicket,
    QuoteAbsent,
    Read,
    Recipe,
    RecipeDraft,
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
    SeenFestival,
    SeenTicket,
    SettingChanged,
    SoldOutDropped,
    Spent,
    SymbolsChanged,
    TicketChanged,
    TicketsGone,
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
MODEL = Model.CLAUDE_OPUS_5_5  # the model recipe ask asks
SHOWN = 3  # the most festivals whose pages a repair's question shows
CALLS = 3  # the most requests recipe ask makes: the first, and one for each draft's errors
MOST_USD = 3.0  # the most recipe ask may cost, all its requests together
# the most tokens a reply may take, its thinking included: a recipe is under 2,000, and ask.MAX_TOKENS would be $1.28 of
# the $3 a request is allowed at its worst for an answer that never comes near it
OUTPUT_TOKENS = 16_000
# what of a page's HTML a repair's question leaves out: its scripts, but the JSON they hold, its styles and comments
UNASKED = re.compile(
    r'(?is)<script\b(?![^>]*\btype\s*=\s*["\']?application/(?:ld\+)?json)[^>]*>.*?</script\s*>'
    r'|<style\b.*?</style\s*>|<!--.*?-->'
)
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
    """A festival's page as its snapshot's browser opened it: the address it read, and its files."""

    url: str
    files: Archive

    def shown(self) -> RepairPage:
        """The page as a question shows it, its HTML without what UNASKED leaves out."""
        return RepairPage(
            url=self.url,
            text=self.files.text.read_text(encoding='utf-8'),
            html=UNASKED.sub('', self.files.html.read_text(encoding='utf-8')),
        )


def opened(event_id: int) -> Opened | None:
    """The festival's page as its snapshot's browser opened it; None when it has no snapshot, or one that opened
    none."""
    if not (kept := snapshot(event_id)):
        return None
    snap, folder = kept
    a = Archive(folder)
    return Opened(snap.address, a) if snap.address is not None and a.html.exists() else None


def to_show(fs: Sequence[Festival]) -> dict[int, Opened]:
    """The pages a question shows, by festival: of the festivals whose snapshot holds one, the SHOWN whose latest
    failure is the most recent, any that never failed last."""

    def recent(f: Festival) -> tuple[bool, float, int]:
        failed = last_failure(f)
        return failed is None, -failed.at.timestamp() if failed else 0, f.id

    found = ((f.id, page) for f in sorted(fs, key=recent) if (page := opened(f.id)))
    return dict(islice(found, SHOWN))


def question(s: Subject, fs: Sequence[Festival]) -> RepairQuestion:
    """The repair's question: the site's recipe and, for each festival on it, its latest failure and the tickets
    of its latest read with rows, whether or not its page is among those shown (to_show): the check reads them all, and
    a refusal names any of them."""
    showing = to_show(on_site(fs, s.hosts))

    def asked(f: Festival, page: str) -> RepairFestival:
        rows = with_rows(f.log)
        return RepairFestival(
            event_id=f.id,
            page=page,
            failure=last_failure(f),
            tickets=tuple(QuestionTicket(key=r.key, name=r.name, price=r.price, sold_out=r.sold_out) for r in rows.rows)
            if rows
            else (),
            shown=showing[f.id].shown() if f.id in showing else None,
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


def first_kept(event_ids: Iterable[int]) -> tuple[int, ...]:
    """The festivals whose tickets a draft states where its question shows no page (a site read with plain requests, or
    a new one): the SHOWN first ones with a snapshot, which its drafter reads."""
    return tuple(islice((i for i in event_ids if snapshot(i)), SHOWN))


def misstated(sees: Sequence[SeenFestival], shown: Sequence[int], read: Collection[int]) -> list[Refusal]:
    """Whether a draft states the tickets of each festival shown its drafter (Drafted.shown), and of no other with no
    page kept."""
    stated = {f.event_id for f in sees}
    missing = tuple(i for i in shown if i not in stated)
    unread = tuple(sorted(stated - set(read) - set(shown)))
    if not missing and not unread:
        return []
    return [FestivalsMisstated(refusal=RepairRefusal.FESTIVALS_MISSTATED, missing=missing, unread=unread)]


type Said = dict[Literal['ticket', 'name', 'price', 'fee', 'pays', 'second', 'sold_out'], str | None]


def money(m: Money) -> str:
    return f'{m.amount:.2f} {m.currency}'


def stated_as(t: SeenTicket) -> Said:
    """What a drafter states of a ticket, as disagreements() compares it."""
    return {
        'name': collapsed(t.name),
        'price': collapsed(t.price),
        'fee': None if t.fee == 'not_shown' else f'{t.fee:.2f}',
        'pays': money(t.pays),
        'second': None if t.second == 'not_shown' else money(t.second),
        'sold_out': 'yes' if t.sold_out else 'no',
    }


def read_as(r: Row) -> Said:
    """What a recipe reads of a ticket, as disagreements() compares it."""
    return {
        'name': r.name,
        'price': r.price,
        'fee': None if r.fee is None else f'{r.fee:.2f}',
        'pays': money(Money(amount=r.amount, currency=r.currency)),
        'second': money(Money(amount=r.alt_amount, currency=r.alt_currency))
        if r.alt_amount is not None and r.alt_currency is not None
        else None,
        'sold_out': 'yes' if r.sold_out else 'no',
    }


def alongside(seen: Sequence[SeenTicket], rows: Sequence[Row]) -> list[tuple[SeenTicket | None, Row | None]]:
    """Each ticket stated beside the row that is it: the first left with its name, whatever its case (a style may write
    a name in capitals), then those left of each side in the page's order, one side running out first."""
    left = list(rows)
    out: list[tuple[SeenTicket | None, Row | None]] = []
    unnamed: list[SeenTicket] = []
    for t in seen:
        if row := next((r for r in left if r.name.casefold() == collapsed(t.name).casefold()), None):
            left.remove(row)
            out.append((t, row))
        else:
            unnamed.append(t)
    return out + list(zip_longest(unnamed, left))


def disagreements(seen: SeenFestival, entry: Read) -> list[Refusal]:
    """Each ticket of a festival that a candidate reads otherwise than its drafter states it: the ticket, when only one
    of the two has it, else each field that differs."""

    def differs(ticket: str, expected: Said, read: Said) -> list[Refusal]:
        return [
            Disagrees(
                refusal=RepairRefusal.DISAGREES,
                event_id=seen.event_id,
                ticket=ticket,
                field=k,
                expected=expected[k],
                read=read[k],
            )
            for k in expected
            if (expected[k] or '').casefold() != (read[k] or '').casefold()
        ]

    out: list[Refusal] = []
    for t, r in alongside(seen.tickets, entry.rows):
        match t, r:
            case SeenTicket(), Row():
                out += differs(t.name, stated_as(t), read_as(r))
            case SeenTicket(), None:
                out += differs(t.name, {'ticket': collapsed(t.name)}, {'ticket': None})
            case _, Row():
                out += differs(r.name, {'ticket': None}, {'ticket': r.name})
            case _:
                pass
    return out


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


def collapsed(text: str) -> str:
    return ' '.join(text.split())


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

    @property
    def reads(self) -> dict[int, LogEntry]:
        return {i: look.entry for i, look in self.looks.items()}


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


def asking(site: str, hosts: Sequence[str], fs: Sequence[Festival]) -> Asking:
    """The site's repair to ask for, when it has no draft yet and a festival to come on it."""
    s = subject(site, hosts)
    if (path := draft_path(site)).exists():
        sys.exit(f'{shown(path)} exists; propose it, or delete it to start the draft again')
    asked = question(s, fs)
    if not asked.festivals:
        sys.exit(f'{site}: no festival to come has its ticket page on {", ".join(s.hosts)}')
    return Asking(s, asked, prompts.current('recipe_repair'))


def save_question(a: Asking) -> Drafted:
    """Write the site's question, with the prompt that asks it (recipe-SITE.prompt.md), and what it asked
    (recipe-SITE.asked.json: the hosts, the festivals whose pages it shows, and the prompt, archived), which it
    gives."""
    site, prompt, of = a.subject.site, a.prompt, a.question.festivals
    pages_shown = tuple(f.event_id for f in of if f.shown) or first_kept(f.event_id for f in of)
    asked = Drafted(site=site, hosts=a.subject.hosts, shown=pages_shown, prompt=prompt.archive().hash)
    files.write(
        prompt_path(site), prompt.text + '\n======== the message ========\n\n' + prompt.message(a.question) + '\n'
    )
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
    proposed, the reads by it of the festivals' snapshots, by festival (none for an answer that no recipe can read the
    site), and what its record says of an invalid one."""

    subject: Subject
    outcome: Proposed | Refused | Unread
    checked: tuple[Checked, ...]
    recipe: Recipe | None = None
    reads: Mapping[int, LogEntry] = MappingProxyType({})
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
    """The check of a drafted recipe: what it reads, held to the recipe it repairs (check) and to what its drafter sees
    (misstated, disagreements); refused at the first read that had to be stopped."""
    draft, recipe = g
    s = subject_of(asked, recipe)
    here = on_site(fs, s.hosts)
    seen = replayed(recipe, here)
    looks, unanswered, stopped = seen
    if not stopped and unanswered.why:
        return unanswered
    if not stopped and not looks:
        return Unanswered({f.id: 'no snapshot of its page' for f in here})
    v = check(recipe, s, fs, looks)
    refusals = (
        (stopped,)
        if stopped
        else (
            *v.refusals,
            *misstated(draft.sees, asked.shown, looks),
            *(
                x
                for f in draft.sees
                if f.event_id in looks and isinstance(e := looks[f.event_id].entry, Read)
                for x in disagreements(f, e)
            ),
        )
    )
    version = recipe_version(recipe)
    if refusals:
        refused = Refused(repair=Repair.REFUSED, candidate=version, reasons=refusals)
        return Outcome(s, refused, v.checked, None, seen.reads)
    proposed = Proposed(repair=Repair.PROPOSED, candidate=version, changes=v.changes)
    return Outcome(s, proposed, v.checked, recipe, seen.reads)


def subject_of(asked: Drafted, recipe: Recipe) -> Subject:
    """The site a draft's recipe repairs: the hosts it was asked for, and any more the recipe names."""
    return subject(asked.site, (*asked.hosts, *recipe.hosts))


# ---- a model's draft


def request_of(a: Asking) -> ask.Request:
    """The repair's question, as MODEL is asked it."""
    return ask.Request(
        MODEL,
        a.prompt,
        a.prompt.message(a.question),
        f'{a.subject.site} recipe_repair',
        'recipe_repair',
        most_out=OUTPUT_TOKENS,
    )


def not_again(a: Asking, *, again: bool) -> None:
    """Stop, before anything is spent, when a repair of the recipe as it stands waits for a person, or, unless a person
    says to ask again, when a model answered this prompt about it before, whatever came of it."""
    site, broken = a.subject.site, a.subject.broken
    if (w := standing(site)) and STANDING[w.outcome.repair].waits and w.broken == broken:
        sys.exit(
            f'{site}: a repair waits for a person ({w.outcome.repair}, {w.at:%Y-%m-%d}); nothing asked: settle it '
            f'first: {COMMAND} accept {site} --by admin, or recipe refuse {site} --by admin'
        )
    before = [e for e in repairs(site) if isinstance(e.by, Model) and (e.broken, e.prompt) == (broken, a.prompt.hash)]
    if before and not again:
        sys.exit(
            f'{site}: {before[-1].by} was asked to repair this recipe by this prompt on {before[-1].at:%Y-%m-%d}: '
            f'{before[-1].outcome.repair}; nothing asked: draft it ({COMMAND} draft {site}), or, to pay for another '
            f'answer: {COMMAND} ask {site} --again'
        )


def model_draft(client: ask.Client, a: Asking, fs: Sequence[Festival]) -> Outcome | Unanswered | Declined:
    """The check of the first draft of MODEL's that passes, or of its last one, after CALLS requests or when no more is
    made (its reply cut short, a call that failed, MOST_USD or the month's budget reached), each it gives kept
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

    match ask.called(client, request_of(a), run, CALLS, MOST_USD):
        case Declined() as d if refused:
            print(f'{a.subject.site}: no more drafts asked for: {d.cause}: {d.why}')
            return refused[-1]
        case got:
            return got


# ---- writing


def entry_of(
    s: Subject,
    outcome: Settled | NoVerdict,
    checked: Sequence[Checked],
    by: Maker,
    prompt: str,
) -> RepairEntry:
    """A repair of the site, of the candidate that answered prompt (archived as its draft was made)."""
    return RepairEntry(
        at=now(),
        site=s.site,
        hosts=s.hosts,
        broken=s.broken,
        prompt=prompt,
        by=by,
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


def may_accept(by: Maker, changes: Sequence[Change]) -> bool:
    """Whether who accepts a repair may accept it with the changes its live reads show: the admin, whatever they are;
    an agent or a model, only a repair that changes nothing."""
    match by:
        case 'admin':
            return True
        case 'agent' | Model():
            return not changes


# ---- what a person sees


WIDTH = 46  # the width of a column of tickets
DRAFT = "the draft, on the snapshot's page"
COMMAND = 'mise run tickets -- recipe'
FILL = f'{COMMAND} fill'
LIVE = 'the proposal, read live'


def ticket(r: Row) -> str:
    return f'{r.name}  {r.amount:.2f} {r.currency}' + (' (sold out)' if r.sold_out else '')


def tickets_of(entry: LogEntry) -> list[str]:
    """A read's tickets, one a line, or what it read instead."""
    match entry:
        case Failed():
            return [f'{entry.status}: {entry.why}']
        case Read(status=Status.CLOSED):
            return [f'closed: {entry.notice}']
        case Read(rows=()):
            return ['no tickets listed']
        case Read():
            return [ticket(r) for r in entry.rows]


def paired(before: Read | None, after: LogEntry) -> list[tuple[str, str]]:
    """The tickets of a festival's latest read with rows beside those of the candidate's read: the same key on a line,
    in the latest read's order, then the new ones; in order when they share no key."""
    if before is None:
        return list(zip_longest(['no read with rows'], tickets_of(after), fillvalue=''))
    if not isinstance(after, Read) or not after.rows or not {r.key for r in before.rows} & {r.key for r in after.rows}:
        return list(zip_longest(tickets_of(before), tickets_of(after), fillvalue=''))
    new = {r.key: r for r in after.rows}
    old = {r.key for r in before.rows}
    return [(ticket(r), ticket(new[r.key]) if r.key in new else '') for r in before.rows] + [
        ('', ticket(r)) for r in after.rows if r.key not in old
    ]


def column(text: str) -> str:
    return (text if len(text) <= WIDTH else text[: WIDTH - 1] + '…').ljust(WIDTH)


def kept_page(event_id: int) -> str:
    """Where the festival's snapshot keeps its page's text, or what it keeps instead."""
    if not (kept := snapshot(event_id)):
        return 'none kept'
    _, folder = kept
    text = Archive(folder).text
    return str(shown(text)) if text.exists() else f'{shown(folder)} (no page.txt: its pages were fetched, not opened)'


def compared(
    fs: Sequence[Festival],
    reads: Mapping[int, LogEntry],
    o: Settled,
    by: str,
) -> list[str]:
    """Each festival a candidate was checked on, as a person deciding on it sees it: its title, id and ticket page,
    where its snapshot keeps its page, what the candidate changes of it, and the tickets of its latest read with rows
    beside those of the candidate's read (by: how the candidate read it)."""
    by_id = {f.id: f for f in fs}
    changes = o.changes if isinstance(o, Proposed | Accepted) else ()
    out: list[str] = []
    for event_id, entry in reads.items():
        f = by_id[event_id]
        before = with_rows(f.log)
        mine = [c for c in changes if of_festival(c) == event_id]
        out += [
            '',
            f'{f.title} ({event_id})',
            f'  ticket page: {f.page.url if f.page else entry.page}',
            f'  snapshot: {kept_page(event_id)}',
            *(f'  {said("repair_change", c.change, c)}' for c in mine),
            '  '
            + column(f'latest read with rows{f", {before.at:%Y-%m-%d}" if before else ""}')
            + f' | {by}, {entry.at:%Y-%m-%d}',
            *(f'  {column(a)} | {b}'.rstrip() for a, b in paired(before, entry)),
        ]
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


def read_lines(reads: Mapping[int, LogEntry]) -> list[str]:
    """Each ticket a candidate read of each festival, its price, fee and what a buyer pays apart, or what it read
    instead."""
    out: list[str] = []
    for event_id, entry in reads.items():
        if isinstance(entry, Read) and entry.rows:
            out += [
                f'{event_id}: read {r.name!r}: price {r.price!r}, fee {read_as(r)["fee"] or "none"}, a buyer pays '
                f'{read_as(r)["pays"]}{f", or {second}" if (second := read_as(r)["second"]) else ""}'
                f'{", sold out" if r.sold_out else ""}'
                for r in entry.rows
            ]
        else:
            out += [f'{event_id}: read {x}' for x in tickets_of(entry)]
    return out


def findings(o: Outcome) -> list[str]:
    """What a check says of a draft to whoever drafted it: each ticket read, then each error, or that it passes."""
    return [*read_lines(o.reads), *printed(o.outcome), *o.errors]


def told(site: str, o: Settled, side_by_side: list[str]) -> None:
    """Print an outcome, then each festival it was checked on side by side."""
    print('\n'.join([*(f'{site}: {x}' for x in printed(o)), *side_by_side]))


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


def cmd_draft(db: sqlite_db.Reader, site: str, hosts: Sequence[str]) -> None:
    """The site's question, to draft its recipe from (save_question)."""
    a = asking(site, hosts, festivals(db, today()))
    _ = save_question(a)
    unseen = [f.event_id for f in a.question.festivals if not opened(f.event_id)]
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
    print('\n'.join(compared(fs, o.reads, o.outcome, DRAFT)))
    files.write(draft_path(site), RecipeDraft.model_validate_json(text).dumped())
    print(f'{site}: kept as {shown(draft_path(site))}; then: mise run tickets -- recipe propose {site}')


def cmd_snapshot(db: sqlite_db.Reader, site: str, text: str) -> None:
    """Read each festival on the site live by a draft's recipe, given as JSON, keeping each page as its snapshot;
    nothing is logged, and what the draft says its drafter sees is not compared. Where the question showed no page, the
    drafter states the tickets of the first of these."""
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
    if not asked.shown and (states_ := first_kept(f.id for f, _ in here)):
        files.write(asked_path(site), asked.model_copy(update={'shown': states_}).dumped())
        print(f'{site}: state in sees the tickets of {", ".join(map(str, states_))}, as their pages show them')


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
    """Ask MODEL for the site's repair, and record the check of its answer as propose does (settle), or that none could
    be checked (no_verdict), whatever ended the asking, once it cost something. Nothing is asked, or recorded, when it
    may not be asked again (not_again) or its first request could cost more than MOST_USD."""
    fs = festivals(db, today())
    a = asking(site, hosts, fs)
    not_again(a, again=again)
    if all(f.shown is None for f in a.question.festivals):
        sys.exit(
            f'{site}: none of its snapshots holds a page opened in a browser, to show the model; draft its recipe: '
            f'{COMMAND} draft {site}'
        )
    match ask.estimate(client, request_of(a)):
        case Declined() as d:
            sys.exit(f'{site}: the tokens of its question were not counted: {d.cause}: {d.why}; nothing recorded')
        case cost if cost.usd > MOST_USD:
            sys.exit(
                f"{site}: {MODEL}'s first request could cost {cost}, more than the ${MOST_USD:.2f} asking it may; "
                f'nothing asked or recorded; draft its recipe: {COMMAND} draft {site}'
            )
        case cost:
            print(
                f'{site}: asking {MODEL}: its first request costs {cost}; {CALLS} requests at most, '
                f'${MOST_USD:.2f} at most in all'
            )
    started = now()
    given_path(site).unlink(missing_ok=True)
    try:
        o = model_draft(client, a, fs)
    except BaseException as e:  # whatever stopped it, a person at the keyboard included, what was paid for is recorded
        _ = unsettled(db, a, why(e), started)
        raise
    print(f'{site}: ${spent_since(started):.2f} spent asking {MODEL}')
    path = shown(given_path(site))
    match o:
        case Declined():
            recorded = unsettled(db, a, f'{o.cause}: {o.why}', started)
            sys.exit(f'{site}: {MODEL} gave no draft to check: {o.cause}: {o.why}; {recorded}')
        case Unanswered():
            print(f'{site}: {unsettled(db, a, "; ".join(o.why.values()), started)}')
            unanswerable(site, o, str(path), f'recipe fill {site} < {path}, and recipe propose {site} --by {MODEL}')
        case Outcome():
            settle(db, fs, o, a.prompt.hash, MODEL)


def spent_since(at: dt.datetime) -> float:
    """What asking for repairs has cost since then, in dollars, by the ledger."""
    return sum(r.usd for r in Spent.read() if r.step == 'recipe_repair' and r.at >= at)


def unsettled(db: sqlite_db.Reader, a: Asking, why: str, started: dt.datetime) -> str:
    """Record that MODEL, asked since then, gave no draft that could be checked, when it was paid for: what was
    recorded."""
    if not spent_since(started):
        return 'nothing recorded'
    _ = save_question(a)
    write(db, entry_of(a.subject, NoVerdict(repair=Repair.NO_VERDICT, why=why), (), MODEL, a.prompt.hash))
    return f'recorded {Repair.NO_VERDICT}'


def settle(db: sqlite_db.Reader, fs: Sequence[Festival], o: Outcome, prompt: str, by: Maker) -> None:
    """Record the check of a site's draft, which answered prompt: refused (a repair that waits still waits), or proposed
    or unreadable (the draft goes, and its proposal waits for a person, in place of any that did)."""
    site = o.subject.site
    write(db, entry_of(o.subject, o.outcome, o.checked, by, prompt), o.recipe)
    told(site, o.outcome, [*(f'{site}: {x}' for x in o.errors), *compared(fs, o.reads, o.outcome, DRAFT)])
    if isinstance(o.outcome, Refused):
        waits = (w := standing(site)) is not None and STANDING[w.outcome.repair].waits
        last = f' (its last one is {shown(p)})' if (p := given_path(site)).exists() else ''
        sys.exit(
            f'{site}: refused; correct the draft{last} and fill it again: {FILL} {site} < DRAFT'
            + ('; the repair that waits for a person still waits' if waits else '')
        )
    for path in (draft_path(site), asked_path(site), prompt_path(site), given_path(site)):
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
    on = Site(candidate, recipe_version(candidate))
    seen = answered((f.id, tickets_replay.live(candidate, f.id, page, 'broken')) for f, page in pages(fs, s.hosts))
    looks, unanswered, stopped = seen
    if unanswered.why and not stopped:
        sys.exit(unanswered.told(site, 'the proposal still waits: accept it again later, or refuse it'))
    reads = seen.reads
    v = check(candidate, s, fs, looks)
    if refusals := (*([stopped] if stopped else []), *v.refusals):
        rejected = Rejected(repair=Repair.REJECTED, candidate=on.version, reasons=refusals)
        write(db, entry_of(s, rejected, v.checked, by, entry.prompt))
        told(site, rejected, compared(fs, reads, rejected, LIVE))
        sys.exit(f'{site}: its live reads reject the proposal; nothing else written')
    accepted = Accepted(  # the one place a repair is accepted
        repair=Repair.ACCEPTED, recipe=on.version, changes=v.changes, reads=tuple(c.at for c in v.checked)
    )
    if not may_accept(by, accepted.changes):
        told(site, accepted, compared(fs, reads, accepted, LIVE))
        sys.exit(
            f'{site}: this change waits for the admin; nothing recorded, the proposal still waits: '
            f'mise run tickets -- recipe accept {site} --by admin, or recipe refuse {site} --by admin'
        )
    done = entry_of(s, accepted, v.checked, by, entry.prompt)
    files.write(data(SITES) / f'{site}.json', proposal_path(site).read_bytes())
    for event_id, read in reads.items():
        append(event_id, read)
    write(db, done)
    print(f'{site}: accepted as {on.version}')
    told(site, accepted, compared(fs, reads, accepted, LIVE))
    print('Then: mise run tickets -- record ID for each festival whose first read the changes leave behind')


def pending_hosts(site: str) -> tuple[str, ...]:
    return last.hosts if (last := standing(site)) else ()


def cmd_refuse(db: sqlite_db.Reader, site: str, by: Maker) -> None:
    """Refuse the site's repair that waits for a person."""
    s = subject(site, pending_hosts(site))
    entry = waiting_repair(s)
    candidate = entry.outcome.candidate if isinstance(entry.outcome, Proposed) else None
    rejected = Rejected(repair=Repair.REJECTED, candidate=candidate, reasons=(ByPerson(refusal=RepairRefusal.PERSON),))
    write(db, entry_of(s, rejected, (), by, entry.prompt))
    print(f'{site}: rejected')
