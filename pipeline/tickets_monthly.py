"""What the monthly run does about the ticket sites whose recipe is broken, and what it tells the admin of each: it
asks models for a repair, as `tickets recipe ask` does (tickets_repair.cmd_ask), and never accepts one.

    mise run tickets -- run --part repairs [--only IDS] [--limit N]   # ask, then show what waits
    mise run tickets -- broken [--only IDS]                           # what waits, by the records alone

A site is broken (broken) while a festival to come waits for its recipe's fix, its latest read having broken the recipe
as it stands, or while a repair of that recipe waits for a person. Those are what the records say, so the same sites are
named wherever they are read. Which of them are asked about is one function of the records and of the run's bounds
(unasked): not one whose repair waits, nor one whose recipe models were asked about by the same prompts, nor one with no
page kept that a browser opened; and none once the run is at its bounds: limit sites, MOST_USD_RUN dollars, RUN_S
seconds, or what is left of the month's budget. A site is begun only when all it may cost (tickets_repair.MOST_USD) and
all the time it may take (ASK_S) are left, so that what is begun can be finished; one left for a bound is named, and is
asked about by the next run, as its page is read again. The sites with the most festivals broken go first.

An asking that takes longer than ASK_S is stopped and recorded as cmd_ask records any that was paid for; a site's
failure ends no other's asking.

Each site is told in a few lines (told): what waits, or why nothing does, and the commands to run next, on any checkout.
They are the last lines printed, and the run fails while there is one. The Action's summary has them with each
proposal's side-by-side view, read again from the pages this run kept (shown_again), or what came of the asking. What
pages and models say is in it as literal text (literal), so none of it is markup there; in the log the Action's shell
turns workflow commands off (.github/plain.sh)."""

import contextlib
import os
import re
import signal
import sys
import time
import unicodedata
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import NamedTuple

from pipeline import db as sqlite_db
from pipeline import spend, states, tickets_repair
from pipeline.calls import why
from pipeline.enums import Status, Waiting
from pipeline.extract import ask
from pipeline.records import (
    Disputed,
    Failed,
    NoVerdict,
    Proposed,
    RepairEntry,
    Unread,
    today,
)
from pipeline.tickets_repair import Subject
from pipeline.tickets_state import Festival, festivals, waiting
from pipeline.tickets_store import STANDING, host, pending, repairs, sites

# the most a run's repairs may cost in all, in dollars: a site costs about 0.12, and tickets_repair.MOST_USD at most
MOST_USD_RUN = 6.0
ASK_S = 15 * 60  # the time a site's asking may take: two to five minutes, by the one measured
SHOW_S = 3 * 60  # the time showing a proposal again may take: about 13 s a page
RUN_S = 40 * 60  # the time a run's repairs may take in all: less than their step's (.github/workflows/events.yml)
MOST_BYTES = 900_000  # of a summary, which GitHub drops whole past 1 MiB a step
MOST_SITE_BYTES = 40_000  # of what a summary shows of one site
SUMMARY = 'GITHUB_STEP_SUMMARY'  # the variable naming the file an Action's step writes its summary to


# ---- which sites


@dataclass(frozen=True)
class Broken:
    """A site whose recipe is broken: the site, its festivals to come whose latest read broke the recipe as it stands,
    and the latest repair of that recipe, the one that waits for a person before any other."""

    subject: Subject
    festivals: tuple[Festival, ...]
    last: RepairEntry | None

    @property
    def site(self) -> str:
        return self.subject.site


def breaks(f: Festival) -> bool:
    """Whether the festival waits for a fix of its site's recipe as it stands, or for a review of one."""
    last = f.log[-1] if f.log else None
    if not (f.page and f.page.site and isinstance(last, Failed)):
        return False
    broke = last.status == Status.LAYOUT_BROKEN and last.recipe == f.page.site.version
    return broke and waiting(f) in {Waiting.RECIPE_FIX, Waiting.RECIPE_REVIEW}


def broken(fs: Sequence[Festival], ids: set[int] | None = None) -> list[Broken]:
    """The sites whose recipe is broken, those with the most festivals first; those of the festivals ids names, when it
    names some."""
    known = sites()
    asked = [f for f in fs if f.page and (not ids or f.id in ids)]
    named = {f.page.site.recipe.site for f in asked if f.page and f.page.site and breaks(f)}
    hosts = {host(f.page.url) for f in asked if f.page}
    review = {
        r.site: r
        for r in pending().values()
        if r.broken == (known[r.site].version if r.site in known else None) and (not ids or hosts & set(r.hosts))
    }
    out: list[Broken] = []
    for site in sorted(named | review.keys()):
        waits = review.get(site)
        s = tickets_repair.subject(site, waits.hosts if waits else ())
        here = tuple(f for f in tickets_repair.on_site(fs, s.hosts) if breaks(f))
        last = waits or next((e for e in reversed(repairs(site)) if e.broken == s.broken), None)
        out.append(Broken(s, here, last))
    return sorted(out, key=lambda b: -len(b.festivals))


@dataclass
class Bounds:
    """What a run's repairs may take: limit sites, MOST_USD_RUN and RUN_S; and what they took so far."""

    limit: int | None = None
    asked: int = 0
    spent_before: float = field(default_factory=spend.month_usd)
    started: float = field(default_factory=time.monotonic)

    @property
    def seconds(self) -> float:
        """The time left."""
        return RUN_S - (time.monotonic() - self.started)

    def reached(self) -> str | None:
        """Why no site may be begun any more; None while one may."""
        if self.limit is not None and self.asked >= self.limit:
            return f'this run asks about {self.limit} at most'
        may = f'and a site may cost ${tickets_repair.MOST_USD:.2f}'
        if (left := spend.left_usd()) < tickets_repair.MOST_USD:
            return f"the month's budget for Claude has ${max(left, 0):.2f} left, {may}"
        if (spent := spend.month_usd() - self.spent_before) + tickets_repair.MOST_USD > MOST_USD_RUN:
            return f'this run spent ${spent:.2f} of the ${MOST_USD_RUN:.2f} its repairs may cost, {may}'
        if self.seconds < ASK_S + SHOW_S:
            return f'no time is left for it of the {RUN_S // 60} minutes the repairs of a run may take'
        return None


def unasked(b: Broken, bounds: Bounds) -> str | None:
    """Why models are not asked about a site; None when they are."""
    if why_not := tickets_repair.not_again(b.subject, tickets_repair.ASKS):
        return why_not
    if not tickets_repair.to_show(b.festivals):
        return 'no page of it is kept that a browser opened, for a model to read'
    return None if (why_not := bounds.reached()) is None else f'{why_not}; a later run asks'


# ---- asking


class OutOfTimeError(BaseException):
    """What had a time at most took longer. No Exception, so that no client on the way takes it for a call that failed
    and makes the call again."""


@contextlib.contextmanager
def within(seconds: float) -> Generator[None]:
    """Stop what is done here, raising OutOfTimeError in it, once it took this long."""

    def stop(_: int, __: FrameType | None) -> None:
        raise OutOfTimeError(f'stopped after {seconds:.0f} s')

    handler = signal.signal(signal.SIGALRM, stop)
    timer = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        _ = signal.setitimer(signal.ITIMER_REAL, *timer)
        _ = signal.signal(signal.SIGALRM, handler)


# what ends one site's asking or showing and no other's: what a command exits with, its time, a page's read that ended
# with no result, a file that is not there or not what it should be
FAILURES = (SystemExit, OutOfTimeError, RuntimeError, OSError, ValueError)


def said(e: BaseException) -> str:
    return str(e.code) if isinstance(e, SystemExit) else why(e)


def asked(db: sqlite_db.Reader, b: Broken, client: ask.Client) -> str | None:
    """Ask for a site's repair (tickets_repair.cmd_ask), in the time it has: what ended it, when that was no repair
    proposed."""
    try:
        with within(ASK_S):
            tickets_repair.cmd_ask(db, b.site, (), client)
    except FAILURES as e:
        print(said(e), file=sys.stderr)
        return said(e)
    return None


# ---- what the admin sees


TICKETS = 'mise run tickets --'
CLAIMS = 'docs/concepts/claims.md'


class Told(NamedTuple):
    """What the admin is told of a site: what waits, or why nothing does, and what to run next."""

    head: str
    then: tuple[str, ...]

    @property
    def lines(self) -> list[str]:
        return [self.head, *(f'    {x}' for x in self.then)]


def drafting(b: Broken) -> tuple[str, ...]:
    """What to run where no repair waits: the page kept again, then a draft of one's own, or of a model's."""
    site = b.site
    keep = tuple(f'{TICKETS} read {f.id}' for f in b.festivals[:1])  # it breaks the recipe again, and keeps the page
    if b.last and isinstance(b.last.outcome, Disputed):
        return *keep, f'{tickets_repair.COMMAND} state {site} --festival {b.last.outcome.event_id} < STATEMENT'
    by_model = f'{tickets_repair.COMMAND} ask {site}' + (' --again' if b.last else '')
    return *keep, f'{tickets_repair.COMMAND} draft {site}', f"{by_model}   # or pay for a model's"


def told(b: Broken, note: str = "no repair of it is recorded; the run's log says why") -> Told:
    """A site, in a few lines whose words are the pipeline's own, none of a page's or a model's; note: why no repair of
    it is recorded, when none is."""
    site = b.site
    accept, refuse = (f'{tickets_repair.COMMAND} {x} {site} --by admin' for x in ('accept', 'refuse'))
    ids = ', '.join(str(f.id) for f in b.festivals)
    head = site + (f' (festival{"s" * (len(b.festivals) > 1)} {ids})' if ids else '')
    match b.last:
        case None:
            return Told(f'{head}: no repair waits: {note}', drafting(b))
        case RepairEntry(outcome=Proposed(changes=changes)) as r:
            what = f'with {len(changes)} change{"s" * (len(changes) > 1)}' if changes else 'changing nothing'
            return Told(f'{head}: a repair waits for you: by {r.by}, {r.at:%Y-%m-%d}, {what}', (accept, refuse))
        case RepairEntry(outcome=Unread(reason=reason)) as r:
            because = f'{reason}: {states.state("unreadable", reason).criterion}'
            claim = f'to accept it, write a site claim for {", ".join(b.subject.hosts)} ({CLAIMS}); to refuse it:'
            says = f'{head}: an answer waits for you: no recipe can read it ({because}), by {r.by}, {r.at:%Y-%m-%d}'
            return Told(says, (claim, refuse))
        case r:
            because = states.state('repair', r.outcome.repair).criterion.partition(';')[0]
            return Told(f'{head}: no repair waits: {r.outcome.repair}, {r.at:%Y-%m-%d} ({because})', drafting(b))


def shown_again(b: Broken, last: RepairEntry, proposed: Proposed, fs: Sequence[Festival]) -> list[str]:
    """A proposal that waits, side by side with what its pages are stated to show and what their latest read had, each
    page read again by it from its snapshot; of a page stated that is not kept here, or cannot answer, what it is stated
    to show."""
    candidate = tickets_repair.proposal(b.subject, last)
    here = tickets_repair.on_site(fs, candidate.hosts)
    looks, unanswered, _ = tickets_repair.replayed(candidate, here)
    not_read = [p for p in last.stated if p.event_id not in looks]
    return [
        *tickets_repair.printed(proposed),
        *tickets_repair.compared(fs, looks, last.stated, proposed, tickets_repair.PROPOSAL),
        *(
            f'{p.event_id}, not read again here ({unanswered.why.get(p.event_id, "its page is not kept")}): '
            f'{tickets_repair.said_by(p)}: {x}'
            for p in not_read
            for x in tickets_repair.shown_words(p.shows)
        ),
    ]


def drafted(b: Broken) -> bool:
    """Whether a repair of the site is recorded, and none waits."""
    return b.last is not None and not STANDING[b.last.outcome.repair].waits


def came_of(last: RepairEntry) -> list[str]:
    """What an asking that proposed no recipe found."""
    match last.outcome:
        case NoVerdict(why=because):
            return [because]
        case Disputed(event_id=event_id, reads=reads):
            says = [f'{model} says: {x}' for model, shows in reads.items() for x in tickets_repair.shown_words(shows)]
            return [f'what the page of {event_id} shows:', *says]
        case o:
            return tickets_repair.printed(o)


def detail(b: Broken, fs: Sequence[Festival], bounds: Bounds) -> list[str]:
    """What there is to see of a site before deciding on it, in the time left: its proposal side by side, or what came
    of its asking."""
    if b.last is None:
        return []
    if not isinstance(b.last.outcome, Proposed):
        return came_of(b.last)
    try:
        with within(min(SHOW_S, max(bounds.seconds, 1))):
            return shown_again(b, b.last, b.last.outcome, fs)
    except FAILURES as e:
        return [*tickets_repair.printed(b.last.outcome), f'its pages were not read again: {said(e)}']


def plain(text: str) -> str:
    """A text without what a reader does not see: control characters, and those that turn or hide the ones beside them.
    Its lines stay."""
    return ''.join(c for c in text if c == '\n' or unicodedata.category(c) not in {'Cc', 'Cf', 'Zl', 'Zp'})


def literal(text: str) -> str:
    """A text as Markdown shows it to the letter: a block of code whose fence is longer than any run of backticks in it,
    so that nothing in it ends the block, and no markup, link or name in it is read as one."""
    longest = max((len(m[0]) for m in re.finditer('`+', text)), default=0)
    fence = '`' * max(3, longest + 1)
    return f'{fence}text\n{text}\n{fence}\n'


def cut(text: str, most: int) -> str:
    """The text, or what of it fits in this many bytes, saying so."""
    if len(raw := text.encode()) <= most:
        return text
    return raw[:most].decode(errors='ignore') + '\n… cut here; the rest is in the log'


def section(t: Told, details: Sequence[str], most: int) -> str:
    """A site in the summary: its line, what to run, and what there is to see."""
    out = f'### {t.head}\n\n{literal("\n".join(t.then))}\n'
    return out + (literal(cut(plain('\n'.join(details)).strip('\n'), most)) if details else '')


def summarize(sections: Sequence[str]) -> None:
    """Add these to the summary of the Action's step, when it is one."""
    if sections and (path := os.environ.get(SUMMARY)):
        with Path(path).open('a', encoding='utf-8') as f:
            _ = f.write('\n'.join(['## Ticket sites whose recipe is broken\n', *sections]))


def fail(sites_told: Sequence[Told]) -> None:
    """End the run failed, its last lines each site's, when there is one."""
    if sites_told:
        sys.exit('\n'.join(['', *(line for t in sites_told for line in t.lines)]))


# ---- commands


def run(db: sqlite_db.Reader, ids: set[int] | None, limit: int | None, client: Callable[[], ask.Client]) -> None:
    """Ask for a repair of each broken site that may be asked about, then tell each that is still broken, in the log and
    the Action's summary, exiting 1 when there is one. client makes Claude's client, once a site is to be asked
    about."""
    bounds = Bounds(limit)
    notes: dict[str, str] = {}
    ended: dict[str, str] = {}
    tried: set[str] = set()
    claude: ask.Client | None = None
    for b in broken(festivals(db, today()), ids):
        if why_not := unasked(b, bounds):
            notes[b.site] = why_not
            print(f'{b.site}: not asked: {why_not}')
            continue
        bounds.asked += 1
        tried.add(b.site)
        claude = claude or client()
        recorded = len(repairs(b.site))
        if (end := asked(db, b, claude)) and len(repairs(b.site)) == recorded:
            notes[b.site], ended[b.site] = 'models were asked, and nothing came of it', end
    fs = festivals(db, today())
    left = broken(fs, ids)
    tolds = [told(b, notes[b.site]) if b.site in notes else told(b) for b in left]
    most = min(MOST_SITE_BYTES, MOST_BYTES // max(len(left), 1))
    sections: list[str] = []
    for b, t in zip(left, tolds, strict=True):
        there = [
            *([f'models not asked again: {notes[b.site]}', ''] if b.site in notes and drafted(b) else []),
            *detail(b, fs, bounds),
            *([ended[b.site]] if b.site in ended else []),
        ]
        if b.site not in tried:  # an asking says all of it as it ends
            print(plain('\n'.join([t.head, *there, ''])))
        sections.append(section(t, there, most))
    summarize(sections)
    fail(tolds)


def show(db: sqlite_db.Reader, ids: set[int] | None) -> None:
    """Tell each broken site by the records alone, exiting 1 when there is one."""
    tolds = [told(b) for b in broken(festivals(db, today()), ids)]
    summarize([section(t, (), 0) for t in tolds])
    fail(tolds)


def pages_to_hand(db: sqlite_db.Reader) -> dict[str, list[int]]:
    """Each broken site's festivals whose page a job hands the one that asks (tickets_handed.give), the latest broken
    first, as they are shown to models (tickets_repair.to_show)."""
    return {
        b.site: [f.id for f in sorted(b.festivals, key=lambda f: f.log[-1].at, reverse=True)]
        for b in broken(festivals(db, today()))
    }
