"""Repairing a ticket site's recipe, or writing one for a new site (pipeline/tickets.py, recipe), by an agent or a
model and a person, so that the recipe that reads the site's pages is one a check passed and a person accepted:

    mise run tickets -- recipe draft SITE [--host H]  # the question, and a draft answer to fill (tickets/drafts/)
    mise run tickets -- recipe ask SITE [--host H]  # the same question, asked of a model, and its answer proposed
    mise run tickets -- recipe snapshot SITE  # read the site's pages by the draft, keeping each as its snapshot
    mise run tickets -- recipe check SITE     # what propose would record, writing nothing
    mise run tickets -- recipe propose SITE   # record the draft's check: proposed, refused or unreadable
    mise run tickets -- recipe accept SITE    # read the site's pages by the proposal, and write it if they pass
                                              # and who accepts may (may_accept)
    mise run tickets -- recipe refuse SITE    # reject the proposal

The draft (tickets/drafts/recipe-SITE.json, not committed) is a records.RepairAnswer: a recipe for the site, prefilled
with the one its pages no longer fit, or that no recipe can read it, why (an unreadable state) and words of its page
that show it. Beside it, recipe-SITE.prompt.md is the repair prompt (pipeline/tickets/prompts/recipe-repair.md) and its
question: the site's recipe, and for each festival on the site, its latest failed read and its faults (layout_fault) and
the tickets of its latest read with rows; and, for SHOWN of them at most, those that failed last, its page as its
snapshot holds it, without its scripts. The check reads every festival's snapshot, shown or not. recipe-SITE.asked.json
is what it asked (records.Drafted): the hosts of the site's pages, and the prompt, archived.

ask puts that question to MODEL (extract/ask.py, structured), whose answer is the site's draft, checked and recorded as
propose does, by the model; a refused one is asked for once more with the check's refusals. It reads no page, and
accepts nothing. A call that gives no answer (pipeline/calls.py: the month's budget spent, say) records nothing, for it
made no candidate; its requests are in the ledger (pipeline/spend.py). A site none of whose snapshots holds a page
opened in a browser is not asked about: its question would show the model none of its pages. Nor is one whose first
request would cost more than MOST_USD, by its tokens as Claude's API counts them and OUTPUT_TOKENS of answer.

The check (check) reads each festival's snapshot again by the draft (tickets_reading.Kept: no network), through the
same reading as a live read, and refuses the draft, for each reason a repair_refusal state, or lists what it changes,
each a repair_change state, against the recipe it repairs and each festival's latest read with rows. A read says
something of the draft only when its page answered (JUDGES): a page its snapshot does not hold (the draft reads
another address than the snapshot's read did), or that refused or did not answer, stops the check with nothing
recorded, until recipe snapshot reads each festival on the site by the draft and keeps them. A read that broke its
recipe keeps its snapshot (tickets read, the monthly run).

propose records the check's outcome (a repair state) in the site's repairs (tickets/repairs/SITE.jsonl, each line a
records.RepairEntry): refused, the draft stays to be fixed, and a repair that waits for a person still waits; proposed,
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

check, propose and accept print each festival the candidate was checked on side by side (compared): its title, id and
ticket page, where its snapshot keeps its page's text, what the candidate changes of it, and the tickets of its latest
read with rows beside the candidate's.
"""

import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import islice, zip_longest
from pathlib import Path
from typing import NamedTuple, NoReturn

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
    ApiRecipe,
    ByPerson,
    Change,
    Checked,
    ClosedPage,
    Drafted,
    Failed,
    HostsDropped,
    Invalid,
    KeysAllNew,
    LogEntry,
    Maker,
    Money,
    NamesChanged,
    NewSite,
    NewTickets,
    NotRead,
    OtherSite,
    PageRecipe,
    PricesChanged,
    PriceUnquoted,
    Proposed,
    QuestionTicket,
    QuoteAbsent,
    Read,
    RecordError,
    Refusal,
    Refused,
    Rejected,
    RepairAnswer,
    RepairEntry,
    RepairFestival,
    RepairPage,
    RepairQuestion,
    ResellerChanged,
    Row,
    SoldOutDropped,
    SymbolsChanged,
    TicketsGone,
    Unread,
    UnreadableAnswer,
    VisibleChanged,
    WaitChanged,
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
MOST_USD = 3.0  # the most recipe ask's first request may cost, as estimated (estimate)
# the tokens the estimate allows an answer and its thinking: a recipe is under 2,000, and ask.MAX_TOKENS, which a reply
# may take, would be $1.28 of the $3 for an answer that never comes near it
OUTPUT_TOKENS = 16_000
FENCED = re.compile(r'(?s)\s*```(?:json)?\n(.*?)```\s*')  # a reply's JSON in a code fence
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


def unreadable_verdict(answer: UnreadableAnswer, fs: Sequence[Festival]) -> Verdict:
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
        sys.exit(f'{shown(path)} exists; delete it to start the draft again')
    asked = question(s, fs)
    if not asked.festivals:
        sys.exit(f'{site}: no festival to come has its ticket page on {", ".join(s.hosts)}')
    return Asking(s, asked, prompts.current('recipe_repair'))


def save_draft(a: Asking, answer: str) -> None:
    """Write the site's draft answer, beside its question and the prompt (recipe-SITE.prompt.md) and what it asked
    (recipe-SITE.asked.json: the hosts, and the prompt, archived)."""
    site, prompt = a.subject.site, a.prompt
    files.write(
        prompt_path(site), prompt.text + '\n======== the message ========\n\n' + prompt.message(a.question) + '\n'
    )
    files.write(asked_path(site), Drafted(site=site, hosts=a.subject.hosts, prompt=prompt.archive().hash).dumped())
    files.write(draft_path(site), answer)


def draft_of(site: str) -> Drafted:
    """The question the site's draft answers."""
    path = asked_path(site)
    if not path.exists() or not draft_path(site).exists():
        sys.exit(f'{site}: no draft; run: mise run tickets -- recipe draft {site}')
    return Drafted.model_validate_json(path.read_bytes())


def drafted(site: str) -> RepairAnswer | Refused:
    """The site's draft answer, or its refusal (invalid) when its record refuses it."""
    path = draft_path(site)
    if not path.exists():
        sys.exit(f'{shown(path)}: no draft; run: mise run tickets -- recipe draft {site}')
    try:
        return RepairAnswer.model_validate_json(path.read_bytes())
    except ValidationError as e:
        found = tuple(RecordError(loc=tuple(x['loc']), type=x['type']) for x in e.errors())
        return Refused(
            repair=Repair.REFUSED, candidate=None, reasons=(Invalid(refusal=RepairRefusal.INVALID, errors=found),)
        )


class Outcome(NamedTuple):
    """A draft's checked outcome, the reads it was checked on, the recipe that waits when it is proposed, and the
    reads by it of the festivals' snapshots, by festival (none for an answer that no recipe can read the site)."""

    outcome: Proposed | Refused | Unread
    checked: tuple[Checked, ...]
    recipe: Recipe | None
    reads: Mapping[int, LogEntry]


def checked_draft(s: Subject, fs: Sequence[Festival], browsers: Browsers) -> Outcome | Unanswered:
    """The check of the site's draft on the snapshots of its festivals' pages; the festivals whose snapshots cannot
    answer it, when some cannot."""
    match drafted(s.site):
        case Refused() as refused:
            return Outcome(refused, (), None, {})
        case RepairAnswer(answer=answer):
            pass
    if isinstance(answer, UnreadableAnswer):
        v = unreadable_verdict(answer, on_site(fs, s.hosts))
        if v.refusals:
            return Outcome(Refused(repair=Repair.REFUSED, candidate=None, reasons=v.refusals), v.checked, None, {})
        return Outcome(Unread(repair=Repair.UNREADABLE, reason=answer.reason, quote=answer.quote), v.checked, None, {})
    reads, unanswered = replayed(answer, on_site(fs, s.hosts), browsers)
    if unanswered.why:
        return unanswered
    if not reads:
        sys.exit(f'{s.site}: no snapshot of its pages; run: mise run tickets -- recipe snapshot {s.site}')
    v = check(answer, s, fs, reads)
    version = recipe_version(answer)
    if v.refusals:
        return Outcome(Refused(repair=Repair.REFUSED, candidate=version, reasons=v.refusals), v.checked, None, reads)
    return Outcome(Proposed(repair=Repair.PROPOSED, candidate=version, changes=v.changes), v.checked, answer, reads)


# ---- a model's draft


def refused_lines(refused: Refused, text: str) -> list[str]:
    """What a model is told of its refused answer: each refusal, and what its record says of an invalid one."""
    try:
        _ = RepairAnswer.model_validate_json(text)
    except ValidationError as e:
        found = errors(e, 'schema')
    else:
        found = []
    return [*(said('repair_refusal', x.refusal, x) for x in refused.reasons), *found]


def request_of(a: Asking) -> ask.Request:
    """The repair's question, as MODEL is asked it."""
    return ask.Request(
        MODEL, a.prompt, a.prompt.message(a.question), f'{a.subject.site} recipe_repair', 'recipe_repair'
    )


class Estimate(NamedTuple):
    """What a repair's first request would cost: its tokens in, as Claude's API counts them, and in dollars, with
    OUTPUT_TOKENS of answer."""

    tokens: int
    usd: float

    def __str__(self) -> str:
        return f'about ${self.usd:.2f} ({self.tokens:,} tokens in, {OUTPUT_TOKENS:,} allowed out)'


def estimate(client: ask.Client, request: ask.Request) -> Estimate | Declined:
    match ask.tokens_in(client, request):
        case Declined() as d:
            return d
        case tokens:
            return Estimate(tokens, spend.usd(request.model, spend.Used(tokens, OUTPUT_TOKENS)))


def model_draft(
    client: ask.Client, a: Asking, fs: Sequence[Festival], browsers: Browsers
) -> Outcome | Unanswered | Declined:
    """The check of MODEL's answer to the repair, each answer it gives saved as the site's draft; a refused one is
    asked for once more, with its refusals. Or why it gave none."""
    site = a.subject.site
    refused: list[Outcome] = []

    def check(reply: str) -> Outcome | Unanswered | list[str]:
        text = m[1] if (m := FENCED.fullmatch(reply)) else reply
        save_draft(a, text)
        got = checked_draft(drafted_subject(site), fs, browsers)
        if isinstance(got, Unanswered) or not isinstance(got.outcome, Refused):
            return got
        refused.append(got)
        return refused_lines(got.outcome, text)

    match ask.structured(client, request_of(a), check):
        case Declined(cause=CallCause.CHECKER):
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
    """The site's question, and a draft answer to fill, prefilled with its recipe (save_draft)."""
    a = asking(site, hosts, festivals(db, today()))
    s = a.subject
    skeleton = {
        'site': site,
        'hosts': list(s.hosts),
        'reseller': None,
        'widget': None,
        'visible': False,
        'wait': 8,
        'open': None,
        'closed': None,
        'row': '',
        'api': None,
        'fields': dict.fromkeys(
            ('key', 'name', 'price', 'amount', 'currency', 'fee', 'alt_price', 'alt_amount', 'alt_currency', 'sold_out')
        ),
    }
    recipe = json.loads(dumped_recipe(s.current.recipe)) | {'hosts': list(s.hosts)} if s.current else skeleton
    save_draft(a, json.dumps({'answer': recipe}, ensure_ascii=False, indent=2) + '\n')
    unseen = [f.event_id for f in a.question.festivals if not opened(f.event_id)]
    unshown = [f.event_id for f in a.question.festivals if f.shown is None and f.event_id not in unseen]
    print(
        f'Fill {shown(draft_path(site))} following {shown(prompt_path(site))}: a recipe for {site}, or that '
        'none can read it'
        + (
            f'; it shows the pages of {SHOWN} festivals, and the check also reads those of '
            f'{", ".join(map(str, unshown))}, in {shown(data(SNAPSHOTS))}/<id>/'
            if unshown
            else ''
        )
        + (
            f'; {", ".join(map(str, unseen))} have no snapshot of a page opened in a browser: once the draft is a '
            f'recipe, run: mise run tickets -- recipe snapshot {site}'
            if unseen
            else ''
        )
        + f'; then: mise run tickets -- recipe check {site}'
    )


def cmd_snapshot(db: sqlite_db.Reader, site: str) -> None:
    """Read each festival on the site live by the draft's recipe, keeping each page as its snapshot; nothing is
    logged."""
    match drafted(site):
        case RepairAnswer(answer=PageRecipe() | ApiRecipe() as candidate):
            pass
        case _:
            sys.exit(f'{shown(draft_path(site))}: no recipe to read by')
    s = drafted_subject(site)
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


def drafted_subject(site: str) -> Subject:
    """The site its draft repairs: the hosts it was drafted for, and any more its recipe names."""
    match drafted(site):
        case RepairAnswer(answer=PageRecipe() | ApiRecipe() as r):
            named = r.hosts
        case _:
            named = ()
    return subject(site, (*draft_of(site).hosts, *named))


def unanswerable(site: str, unanswered: Unanswered, then: str) -> NoReturn:
    sys.exit(
        unanswered.told(
            site,
            f'read their pages by the draft, keeping them: mise run tickets -- recipe snapshot {site}; '
            f'then: mise run tickets -- recipe {then}',
        )
    )


def cmd_check(db: sqlite_db.Reader, site: str) -> None:
    """What propose would record of the site's draft, writing nothing."""
    fs = festivals(db, today())
    with Browsers() as browsers:
        o = checked_draft(drafted_subject(site), fs, browsers)
    if isinstance(o, Unanswered):
        unanswerable(site, o, f'check {site}')
    told(site, o.outcome, compared(fs, o.reads, o.outcome, DRAFT))
    if isinstance(o.outcome, Refused):
        sys.exit(1)


def cmd_propose(db: sqlite_db.Reader, site: str, by: Maker) -> None:
    """Record the check of the site's draft (settle)."""
    fs = festivals(db, today())
    with Browsers() as browsers:
        o = checked_draft(drafted_subject(site), fs, browsers)
    settle(db, site, fs, o, by)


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
            print(f'{site}: asking {MODEL}, {cost} a request')
    before = spend.month_usd()
    with Browsers() as browsers:
        o = model_draft(client, a, fs, browsers)
    print(f'{site}: ${spend.month_usd() - before:.2f} spent asking {MODEL}')
    if isinstance(o, Declined):
        kept = f'; its first answer, refused, is in {shown(p)}' if (p := draft_path(site)).exists() else ''
        sys.exit(f'{site}: {MODEL} gave no answer: {o.cause}: {o.why}; nothing recorded{kept}')
    settle(db, site, fs, o, MODEL)


def settle(db: sqlite_db.Reader, site: str, fs: Sequence[Festival], o: Outcome | Unanswered, by: Maker) -> None:
    """Record the check of the site's draft: refused (the draft stays, and a repair that waits still waits), proposed
    or unreadable (the draft goes, and its proposal waits for a person, in place of any that did); nothing when its
    snapshots could not answer it."""
    if isinstance(o, Unanswered):
        unanswerable(site, o, f'propose {site} --by {by}')
    write(db, entry_of(drafted_subject(site), o.outcome, o.checked, by, draft_of(site).prompt), o.recipe)
    told(site, o.outcome, compared(fs, o.reads, o.outcome, DRAFT))
    if isinstance(o.outcome, Refused):
        waits = (w := standing(site)) is not None and STANDING[w.outcome.repair].waits
        sys.exit(
            f'{site}: refused; fix {shown(draft_path(site))} and propose again'
            + ('; the repair that waits for a person still waits' if waits else '')
        )
    for path in (draft_path(site), asked_path(site), prompt_path(site)):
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
