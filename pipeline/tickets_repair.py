"""Repairing a ticket site's recipe, or writing one for a new site (pipeline/tickets.py, recipe), by an agent or a
model and a person, so that the recipe that reads the site's pages is one a check passed and a person accepted:

    mise run tickets -- recipe draft SITE [--host H]  # the question (tickets/drafts/)
    mise run tickets -- recipe snapshot SITE < DRAFT  # read the site's pages by a draft, keeping each as its snapshot
    mise run tickets -- recipe fill SITE < DRAFT      # check a draft, and keep it as the site's when it passes
    mise run tickets -- recipe ask SITE [--host H]    # the same question, asked of a model, and its draft proposed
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
hosts of the site's pages, and the prompt, archived. fill writes recipe-SITE.json, the draft, once it passes.

ask puts that question to MODEL (extract/ask.py, called), which gives its draft by calling a tool, checked as fill
checks one; the errors go back to it as the call's result, for CALLS requests at most, and the check of its last draft
is recorded as propose does. Each draft it gives is kept as recipe-SITE.given.json until one is proposed. A site with no
snapshot of a page opened in a browser is not asked about: its question would show the model none of its pages. Nor is
one whose first request would cost more than MOST_USD, by its tokens as Claude's API counts them and OUTPUT_TOKENS of
answer.

The check (judged) reads each festival's snapshot again by the draft's recipe (tickets_reading.Kept: no network),
through the same reading as a live read, shown to its drafter or not, and refuses the draft, for each reason a
repair_refusal state, one of them each ticket it reads otherwise than its drafter states it; or lists what it changes,
each a repair_change state, against the recipe it repairs and each festival's latest read with rows. It catches a
recipe that disagrees with its drafter, not a drafter who misreads the page. A read says something of the draft only
when its page answered (JUDGES): a page its snapshot does not hold (the draft reads another address than the snapshot's
read did), or that refused or did not answer, stops the check with nothing recorded, until recipe snapshot reads each
festival on the site by the draft and keeps them. A read that broke its recipe keeps its snapshot (tickets read, the
monthly run).

propose records the check's outcome (a repair state) in the site's repairs (tickets/repairs/SITE.jsonl, each line a
records.RepairEntry): refused, a repair that waits for a person still waits; proposed,
its recipe waits in tickets/proposed/SITE.json; unreadable, its answer waits in the repair. Either stands in place of
the repair before it (tickets_store.standing). While one waits, the site's festivals that wait for its recipe, or its
fix, wait for recipe_review instead (tickets_state.reviewed). accept reads each festival on the site live by the
proposal, one read each, and checks those reads the same way: when they pass, it writes the proposal as the site's
recipe (tickets/sites/SITE.json, the version its reads name), logs the reads and records the repair accepted; else it
records it rejected, logging nothing. A page that did not answer, or no festival left to read, records nothing. An
unreadable answer is settled by a site claim for the site's hosts (pipeline/claims.py), which accept says how to write,
or rejected. Only write() writes the repairs and the proposals, and what the site's festivals wait for with them; only
accept makes an accepted repair, and only when may_accept lets who accepts it: the admin any repair, an agent or a
model only one whose live reads change nothing; else it records nothing, and the proposal waits for the admin.

fill, propose and accept print each festival the candidate was checked on side by side (compared): its title, id and
ticket page, where its snapshot keeps its page's text, what the candidate changes of it, and the tickets of its latest
read with rows beside the candidate's.
"""

import json
import re
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from itertools import islice, zip_longest
from pathlib import Path
from types import MappingProxyType
from typing import Literal, NamedTuple, NoReturn

from pydantic import TypeAdapter, ValidationError

from pipeline import data, files, spend, states
from pipeline import db as sqlite_db
from pipeline import prompt as prompts
from pipeline.calls import Declined
from pipeline.enums import CallCause, LayoutFault, Model, Point, Repair, RepairChange, RepairRefusal, Status
from pipeline.extract import ask
from pipeline.extract.prices import numbers_in
from pipeline.read_page import Archive, Browsers
from pipeline.records import (
    JSON,
    Accepted,
    ApiDraft,
    ApiRecipe,
    ByPerson,
    Change,
    Checked,
    ClosedPage,
    Disagrees,
    Drafted,
    Failed,
    FestivalsMisstated,
    HostsDropped,
    Invalid,
    KeysAllNew,
    LogEntry,
    Maker,
    Money,
    NamesChanged,
    NewSite,
    NewTickets,
    NoRecipe,
    NotRead,
    OtherSite,
    PageDraft,
    PageRecipe,
    PricesChanged,
    PriceUnquoted,
    Proposed,
    QuestionTicket,
    QuoteAbsent,
    Read,
    RecipeDraft,
    RecordError,
    Refusal,
    Refused,
    Rejected,
    RepairEntry,
    RepairFestival,
    RepairPage,
    RepairQuestion,
    ResellerChanged,
    Row,
    SeenFestival,
    SeenTicket,
    SoldOutDropped,
    SymbolsChanged,
    TicketsGone,
    Unread,
    VisibleChanged,
    WaitChanged,
    drafted_recipe,
    dumped_recipe,
    errors,
    now,
    recipe_version,
    today,
)
from pipeline.tickets_reading import FREE, Kept, NotKeptError, attempt, html_text, recording, snapshotted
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
    shown,
    sites,
    snapshot,
    standing,
    version,
)

type Recipe = PageRecipe | ApiRecipe
MODEL = Model.CLAUDE_OPUS_5_5  # the model recipe ask asks
SHOWN = 3  # the most festivals whose pages a repair's question shows
CALLS = 3  # the most requests recipe ask makes: the first, and one for each draft's errors
MOST_USD = 3.0  # the most recipe ask's first request may cost, as estimated (estimate)
# the tokens the estimate allows an answer and its thinking: a recipe is under 2,000, and ask.MAX_TOKENS, which a reply
# may take, would be $1.28 of the $3 for an answer that never comes near it
OUTPUT_TOKENS = 16_000
# what of a page's HTML a repair's question leaves out: its scripts, but the JSON they hold, its styles and comments
UNASKED = re.compile(
    r'(?is)<script\b(?![^>]*\btype\s*=\s*["\']?application/(?:ld\+)?json)[^>]*>.*?</script\s*>'
    r'|<style\b.*?</style\s*>|<!--.*?-->'
)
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
    """Why a candidate recipe is refused by what it says, whatever it reads: another site, a host or the sold-out field
    of the recipe it repairs dropped, or its currency symbols settled otherwise where no read failed on one."""
    out: list[Refusal] = []
    if candidate.site != s.site:
        out.append(OtherSite(refusal=RepairRefusal.OTHER_SITE, site=candidate.site))
    if dropped := tuple(h for h in s.hosts if h not in candidate.hosts):
        out.append(HostsDropped(refusal=RepairRefusal.HOSTS_DROPPED, hosts=dropped))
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


def recipe_changes(candidate: Recipe, s: Subject) -> list[Change]:
    """What a candidate changes of the recipe it repairs that its reads do not show: all of it, for a new site."""
    if s.current is None:
        return [NewSite(change=RepairChange.NEW_SITE)]
    old = s.current.recipe
    out: list[Change] = []
    if candidate.visible != old.visible:
        out.append(VisibleChanged(change=RepairChange.VISIBLE_CHANGED, visible=candidate.visible))
    if candidate.wait != old.wait:
        out.append(WaitChanged(change=RepairChange.WAIT_CHANGED, wait=candidate.wait))
    if candidate.reseller != old.reseller:
        out.append(ResellerChanged(change=RepairChange.RESELLER_CHANGED, reseller=candidate.reseller))
    return out


def quoted(row: Row) -> bool:
    """Whether a row's amount is a number its price shows, before or after the fee the site adds, or a free ticket's
    word."""
    shown = numbers_in(row.price)
    if row.amount == 0 and FREE.fullmatch(row.price):
        return True
    return any(round(a, 2) in shown for a in (row.amount, row.amount - (row.fee or 0)))


def read_refusals(event_id: int, entry: LogEntry) -> list[Refusal]:
    """Why a festival's read by a candidate, one that JUDGES it, refuses it: no rows, nor a page that lists none or is
    closed; or an amount its price does not show."""
    if isinstance(entry, Failed):
        return [NotRead(refusal=RepairRefusal.NOT_READ, event_id=event_id, faults=entry.faults)]
    return [
        PriceUnquoted(
            refusal=RepairRefusal.PRICE_UNQUOTED, event_id=event_id, key=r.key, amount=r.amount, price=r.price
        )
        for r in entry.rows
        if not quoted(r)
    ]


def read_changes(event_id: int, entry: Read, before: Read | None) -> list[Change]:
    """What a festival's read by a candidate shows otherwise than its latest read with rows: a closed page; none of
    its tickets; or prices, names, tickets gone and new ones."""
    if entry.status == Status.CLOSED:
        return [ClosedPage(change=RepairChange.CLOSED_PAGE, event_id=event_id, notice=entry.notice or '')]
    if before is None:
        return []
    old, new = {r.key: r for r in before.rows}, {r.key: r for r in entry.rows}
    if new and not old.keys() & new.keys():
        return [KeysAllNew(change=RepairChange.KEYS_ALL_NEW, event_id=event_id, gone=tuple(old), keys=tuple(new))]
    out: list[Change] = []
    for key in (k for k in new if k in old):
        a, b = old[key], new[key]
        if (a.amount, a.currency) != (b.amount, b.currency):
            out.append(
                PricesChanged(
                    change=RepairChange.PRICES_CHANGED,
                    event_id=event_id,
                    key=key,
                    before=Money(amount=a.amount, currency=a.currency),
                    after=Money(amount=b.amount, currency=b.currency),
                )
            )
        if a.name != b.name:
            out.append(
                NamesChanged(change=RepairChange.NAMES_CHANGED, event_id=event_id, key=key, before=a.name, after=b.name)
            )
    if gone := tuple(k for k in old if k not in new):
        out.append(TicketsGone(change=RepairChange.TICKETS_GONE, event_id=event_id, keys=gone))
    if added := tuple(k for k in new if k not in old):
        out.append(NewTickets(change=RepairChange.NEW_TICKETS, event_id=event_id, keys=added))
    return out


def to_state(fs: Sequence[Festival]) -> tuple[int, ...]:
    """The festivals whose tickets a draft states: those its question shows; where it shows none (a site read with
    plain requests), the SHOWN first ones whose snapshot its drafter reads."""
    return tuple(to_show(fs)) or tuple([f.id for f in fs if snapshot(f.id)][:SHOWN])


def misstated(sees: Sequence[SeenFestival], fs: Sequence[Festival], read: Collection[int]) -> list[Refusal]:
    """Whether a draft states the tickets of each festival it is to (to_state), and of none with no page kept."""
    stated = {f.event_id for f in sees}
    missing = tuple(i for i in to_state(fs) if i not in stated)
    unread = tuple(sorted(stated - set(read)))
    if not missing and not unread:
        return []
    return [FestivalsMisstated(refusal=RepairRefusal.FESTIVALS_MISSTATED, missing=missing, unread=unread)]


type Said = dict[Literal['ticket', 'name', 'price', 'fee', 'pays'], str | None]


def stated_as(t: SeenTicket) -> Said:
    """What a drafter states of a ticket, as disagreements() compares it."""
    return {
        'name': collapsed(t.name),
        'price': collapsed(t.price),
        'fee': None if t.fee == 'not_shown' else f'{t.fee:.2f}',
        'pays': f'{t.pays.amount:.2f} {t.pays.currency}',
    }


def read_as(r: Row) -> Said:
    """What a recipe reads of a ticket, as disagreements() compares it."""
    return {
        'name': r.name,
        'price': r.price,
        'fee': None if r.fee is None else f'{r.fee:.2f}',
        'pays': f'{r.amount:.2f} {r.currency}',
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


def check(candidate: Recipe, s: Subject, fs: Sequence[Festival], reads: Mapping[int, LogEntry]) -> Verdict:
    """The check of a candidate recipe on the reads made by it of the site's festivals' pages, by festival, each one
    that JUDGES it (answered())."""
    by_id = {f.id: f for f in fs}
    refusals = recipe_refusals(candidate, s, fs)
    changes = recipe_changes(candidate, s)
    for event_id, entry in reads.items():
        before = with_rows(by_id[event_id].log)
        refusals += read_refusals(event_id, entry)
        if isinstance(entry, Read):
            changes += read_changes(event_id, entry, before)
    checked = tuple(Checked(event_id=i, at=e.at) for i, e in reads.items())
    return Verdict(checked, tuple(refusals), tuple(changes))


def collapsed(text: str) -> str:
    return ' '.join(text.split())


def kept_texts(folder: Path) -> list[str]:
    """The texts of a snapshot: its browser's page's, and each page it fetched, as a browser would show it."""
    a = Archive(folder)
    texts = [a.text.read_text(encoding='utf-8')] if a.text.exists() else []
    return texts + [html_text(p.read_text(encoding='utf-8')) for p in sorted(folder.glob('fetched-*.html'))]


def unreadable_verdict(answer: NoRecipe, fs: Sequence[Festival]) -> Verdict:
    """The check of an answer that no recipe can read the site: its quote is on a page of a festival's snapshot."""
    latest = [(f.id, kept) for f in fs if (kept := snapshot(f.id))]
    checked = tuple(Checked(event_id=i, at=snap.at) for i, (snap, _) in latest)
    found = any(collapsed(answer.quote) in collapsed(t) for _, (_, folder) in latest for t in kept_texts(folder))
    return Verdict(checked, () if found else (QuoteAbsent(refusal=RepairRefusal.QUOTE_ABSENT),), ())


class Unanswered(NamedTuple):
    """Festivals whose page could not answer a candidate's read, which says nothing of the candidate, by id: why."""

    why: dict[int, str]

    def told(self, site: str, then: str) -> str:
        return '\n'.join([*(f'{i}: {why}' for i, why in self.why.items()), f'{site}: nothing recorded; {then}'])


class Answered(NamedTuple):
    """The reads by a candidate of the site's festivals' pages that JUDGES it, by festival, and those whose pages
    could not answer."""

    reads: dict[int, LogEntry]
    unanswered: Unanswered


def answered(entries: Mapping[int, LogEntry | NotKeptError]) -> Answered:
    """The reads that JUDGE their recipe, and why each other one does not: a refused or unreached page, or one its
    snapshot does not hold."""
    reads: dict[int, LogEntry] = {}
    why: dict[int, str] = {}
    for i, e in entries.items():
        match e:
            case NotKeptError():
                why[i] = f'{e}: its snapshot does not hold what the draft reads'
            case Failed() if not JUDGES[e.status]:
                why[i] = f'{e.status}: {e.why}'
            case _:
                reads[i] = e
    return Answered(reads, Unanswered(why))


def replayed(candidate: Recipe, fs: Sequence[Festival], browsers: Browsers) -> Answered:
    """Each festival's read by the candidate of its snapshot, made when the snapshot was; one with none is left
    out."""
    site = Site(candidate, recipe_version(candidate))
    out: dict[int, LogEntry | NotKeptError] = {}
    for f in fs:
        if not (kept := snapshot(f.id)):
            continue
        snap, folder = kept
        try:
            got = attempt(snap.page, site, Kept(snap, folder, browsers), at=snap.at)
        except NotKeptError as e:
            out[f.id] = e
            continue
        if isinstance(got, Declined):
            sys.exit(f'{f.id}: {got.why}')
        out[f.id] = got
    return answered(out)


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
    (recipe-SITE.asked.json: the hosts, and the prompt, archived), which it gives."""
    site, prompt = a.subject.site, a.prompt
    asked = Drafted(site=site, hosts=a.subject.hosts, prompt=prompt.archive().hash)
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


def judged(asked: Drafted, text: str | bytes, fs: Sequence[Festival], browsers: Browsers) -> Outcome | Unanswered:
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
            return judged_recipe(g, subject_of(asked, g.recipe), fs, browsers)


def judged_recipe(g: Given, s: Subject, fs: Sequence[Festival], browsers: Browsers) -> Outcome | Unanswered:
    """The check of a drafted recipe: what it reads, held to the recipe it repairs (check) and to what its drafter sees
    (misstated, disagreements)."""
    draft, recipe = g
    here = on_site(fs, s.hosts)
    reads, unanswered = replayed(recipe, here, browsers)
    if unanswered.why:
        return unanswered
    if not reads:
        return Unanswered({f.id: 'no snapshot of its page' for f in here})
    v = check(recipe, s, fs, reads)
    refusals = (
        *v.refusals,
        *misstated(draft.sees, here, reads),
        *(x for seen in draft.sees if isinstance(e := reads.get(seen.event_id), Read) for x in disagreements(seen, e)),
    )
    version = recipe_version(recipe)
    if refusals:
        return Outcome(s, Refused(repair=Repair.REFUSED, candidate=version, reasons=refusals), v.checked, None, reads)
    return Outcome(s, Proposed(repair=Repair.PROPOSED, candidate=version, changes=v.changes), v.checked, recipe, reads)


def subject_of(asked: Drafted, recipe: Recipe) -> Subject:
    """The site a draft's recipe repairs: the hosts it was asked for, and any more the recipe names."""
    return subject(asked.site, (*asked.hosts, *recipe.hosts))


# ---- a model's draft


def request_of(a: Asking) -> ask.Request:
    """The repair's question, as MODEL is asked it."""
    return ask.Request(
        MODEL, a.prompt, a.prompt.message(a.question), f'{a.subject.site} recipe_repair', 'recipe_repair'
    )


class Estimate(NamedTuple):
    """What a repair's first request would cost: its tokens in, as Claude's API counts them, and in dollars, with
    OUTPUT_TOKENS of answer; its tokens in are written to the prompt cache, for the requests after it to read."""

    tokens: int
    usd: float

    def __str__(self) -> str:
        return f'about ${self.usd:.2f} ({self.tokens:,} tokens in, {OUTPUT_TOKENS:,} allowed out)'


def estimate(client: ask.Client, request: ask.Request) -> Estimate | Declined:
    match ask.tokens_in(client, request):
        case Declined() as d:
            return d
        case tokens:
            return Estimate(tokens, spend.usd(request.model, spend.Used(0, OUTPUT_TOKENS, written=tokens)))


def model_draft(
    client: ask.Client, a: Asking, fs: Sequence[Festival], browsers: Browsers
) -> Outcome | Unanswered | Declined:
    """The check of the first draft of MODEL's that passes, or of its last one after CALLS requests, each it gives kept
    (recipe-SITE.given.json) with the question it answers (save_question); a refused one's errors, and what it read, go
    back to it. Or why it gave none."""
    refused: list[Outcome] = []

    def run(text: str) -> Outcome | Unanswered | list[str]:
        asked = save_question(a)
        files.write(given_path(asked.site), text + '\n')
        got = judged(asked, text, fs, browsers)
        if isinstance(got, Unanswered) or not isinstance(got.outcome, Refused):
            return got
        refused.append(got)
        return [*findings(got), 'Call the tool again with the whole corrected draft.']

    match ask.called(client, request_of(a), run, CALLS):
        case Declined(cause=CallCause.CHECKER) if refused:
            return refused[-1]
        case got:
            return got


# ---- writing


def entry_of(
    s: Subject,
    outcome: Proposed | Accepted | Refused | Rejected | Unread,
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
FILL = 'mise run tickets -- recipe fill'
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
    o: Proposed | Accepted | Refused | Rejected | Unread,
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
        case PricesChanged() | NamesChanged() | TicketsGone() | NewTickets() | KeysAllNew() | ClosedPage():
            return c.event_id
        case VisibleChanged() | WaitChanged() | ResellerChanged() | NewSite():
            return None


def printed(o: Proposed | Accepted | Refused | Rejected | Unread) -> list[str]:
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
                f'{read_as(r)["pays"]}{", sold out" if r.sold_out else ""}'
                for r in entry.rows
            ]
        else:
            out += [f'{event_id}: read {x}' for x in tickets_of(entry)]
    return out


def findings(o: Outcome) -> list[str]:
    """What a check says of a draft to whoever drafted it: each ticket read, then each error, or that it passes."""
    return [*read_lines(o.reads), *printed(o.outcome), *o.errors]


def told(site: str, o: Proposed | Accepted | Refused | Rejected | Unread, side_by_side: list[str]) -> None:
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
    with Browsers() as browsers:
        o = judged(asked_of(site), text, fs, browsers)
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
    nothing is logged, and what the draft says its drafter sees is not compared."""
    match given(text):
        case Given(_, candidate):
            s = subject_of(asked_of(site), candidate)
        case Unfit(_, found):
            sys.exit('\n'.join([*(f'{site}: {x}' for x in found), f'{site}: nothing read']))
        case NoRecipe():
            sys.exit(f'{site}: the draft is no recipe to read by')
    on = Site(candidate, recipe_version(candidate))
    with Browsers() as browsers:
        for f, page in pages(festivals(db, today()), s.hosts):
            with recording(browsers) as live:
                match attempt(page, on, live):
                    case Declined() as d:
                        sys.exit(f'{f.id}: {d.why}')
                    case entry:
                        kept = live.kept(f.id, entry)
            said = entry.why if isinstance(entry, Failed) else f'{len(entry.rows)} rows'
            print(f'{f.id}: {entry.status} ({said}), kept in {shown(kept)}')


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
    with Browsers() as browsers:
        o = judged(asked, path.read_bytes(), fs, browsers)
    if isinstance(o, Unanswered):
        unanswerable(site, o, str(shown(path)), f'recipe propose {site} --by {by}')
    settle(db, fs, o, asked.prompt, by)


def cmd_ask(db: sqlite_db.Reader, site: str, hosts: Sequence[str], client: ask.Client) -> None:
    """Ask MODEL for the site's repair, and record the check of its answer as propose does (settle); when it gives
    none, or its first request would cost more than MOST_USD, record nothing."""
    fs = festivals(db, today())
    a = asking(site, hosts, fs)
    if all(f.shown is None for f in a.question.festivals):
        sys.exit(
            f'{site}: none of its snapshots holds a page opened in a browser, to show the model; draft its recipe: '
            f'mise run tickets -- recipe draft {site}'
        )
    match estimate(client, request_of(a)):
        case Declined() as d:
            sys.exit(f'{site}: the tokens of its question were not counted: {d.cause}: {d.why}; nothing recorded')
        case cost if cost.usd > MOST_USD:
            sys.exit(
                f'{site}: asking {MODEL} would cost {cost} for its first request, more than the ${MOST_USD:.2f} it '
                f'may; nothing asked or recorded; draft its recipe: mise run tickets -- recipe draft {site}'
            )
        case cost:
            print(f'{site}: asking {MODEL}, {cost} for the first of {CALLS} requests at most')
    before = spend.month_usd()
    given_path(site).unlink(missing_ok=True)
    with Browsers() as browsers:
        o = model_draft(client, a, fs, browsers)
    print(f'{site}: ${spend.month_usd() - before:.2f} spent asking {MODEL}')
    path = shown(given_path(site))
    match o:
        case Declined():
            kept = f'; its last draft, refused, is {path}' if given_path(site).exists() else ''
            sys.exit(f'{site}: {MODEL} gave no draft that passes: {o.cause}: {o.why}; nothing recorded{kept}')
        case Unanswered():
            unanswerable(site, o, str(path), f'recipe fill {site} < {path}, and recipe propose {site} --by {MODEL}')
        case Outcome():
            settle(db, fs, o, a.prompt.hash, MODEL)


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
    made: dict[int, LogEntry] = {}
    with Browsers() as browsers:
        for f, page in pages(fs, s.hosts):
            match snapshotted(f.id, page, on, browsers)[0]:
                case Declined() as d:
                    sys.exit(f'{f.id}: {d.why}; nothing recorded')
                case read:
                    made[f.id] = read
    reads, unanswered = answered(made)
    if unanswered.why:
        sys.exit(unanswered.told(site, 'the proposal still waits: accept it again later, or refuse it'))
    v = check(candidate, s, fs, reads)
    if v.refusals:
        rejected = Rejected(repair=Repair.REJECTED, candidate=on.version, reasons=v.refusals)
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
