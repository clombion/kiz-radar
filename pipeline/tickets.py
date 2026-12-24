"""Prices from festivals' ticket pages: judgment once, then code.

    mise run tickets -- todo           # what needs doing
    mise run tickets -- read ID [--url U]  # read the page by its recipe, log the rows
    mise run tickets -- draft ID       # a first read to fill (tickets/drafts/ID.json)
    mise run tickets -- check ID       # what record would find wrong, writing nothing
    mise run tickets -- record ID      # check the draft or first read, write ID's prices
    mise run tickets -- retry ID       # read with a visible browser, then record
    mise run tickets -- changes [ID]   # what changed between consecutive reads
    mise run tickets -- page ID URL --note N  # where a festival with no known page sells
    mise run tickets -- page ID --state S --note N  # or not_yet, offline, closed, none_found
    mise run tickets -- run            # the monthly Action, in parts: run --part pages, then models, then repairs
    mise run tickets -- broken         # the sites whose recipe is broken: what waits, and what to run
    mise run tickets -- recipe ACTION SITE  # repair a recipe or write one (tickets_repair)

A site recipe (tickets/sites/<site>.json, a records.Recipe) says where a site's ticket rows are; an agent or a model
drafts one per site, which a person accepts (recipe; pipeline/tickets_repair.py). read applies it in a browser
(read_page.rows) and appends one entry per attempt to tickets/log/<event_id>.jsonl (records.LogEntry): read (with every
row: key, name, price as shown, amount, currency, a second price when the site shows one, sold out), empty (none listed:
an API's empty list, or no rows on a site that hides its sold-out tickets), closed (no rows, and the page says its sales
are closed or suspended in words its recipe's closed pattern matches, which the entry quotes), refused (no rows and an
HTTP error), unreachable (the page could not be reached or would not load), or layout_broken (the recipe's selectors
fail, no rows on a site that shows its sold-out tickets, two rows with one key, a row without its key, name, price,
amount or currency, a fee or second price that is no number, or a currency symbol of several the recipe doesn't settle:
each a fault the entry names, and the recipe needs repairing; the page is kept as a snapshot, tickets/snapshots/, for
the repair's check). A read that can't be made here at all (no browser would start) is no entry: the run stops reading
pages, and fails.

A first read (tickets/reads/<event_id>.json, a records.FirstRead) says which pass each ticket is, by its key, from the
rows of one logged read (rows_at) and the festival's description: every ticket is in a tier or skipped, and dates and
price notes are quoted from the description or the tickets; its page is that read's. Only checked first reads are saved
there: an agent fills a draft (tickets/drafts/, not committed) that record moves there once it passes, and in the Action
Opus and Sonnet each write one, kept when they agree; when they don't, Fable writes a third, and one two of the three
agree on is kept (else tickets/disputed/<event_id>.json holds them all for an agent, until the first-read prompt
changes). A dispute is of reads made: when fewer than two models made one (a call failed, pipeline/calls.py), the
festival is read again next run, the reads made kept in tickets/partial/ so that none is paid for twice; the month's
budget spent, or a call that can never succeed as made, stops the run's first reads. Besides its record and the quotes,
the checker holds a first read to what its tickets' names say (rules_problems), so a model that misreads them answers
again with the checker's lines. A festival needs one when it is still to come and its description's prices answer to the
current prompt gives the pass a card prices (prices.card_pass) no dated price (until that answer is asked, it awaits
it), or again when its description or its ticket page changes, its page shows tickets the first read doesn't know, or
the first read follows another prompt (for a festival now past, made again from its latest logged rows). A first read to
another prompt is never written: record refuses it, and the prices leave it out until it is made again. Saving a first
read archives the prompt it names (pipeline/prompts/asked/).

A festival's prices are what its first read and the latest read rows of the same page record (tickets_store.written):
amount, currency, sold out and quote from the rows, the rest from the first read. A ticket the first read doesn't know
is counted as unread; a tier whose tickets are all gone is left out, so a page read empty or closed records no pass, and
its card says why (prices.price_state); a later read with rows records them again, by the same first read. The load
takes them from every first read and its log (tickets_store.recorded), so they are what the reads and logs say and
nothing else, and no file holds them in between: a festival whose first read no longer fits its page is left out until
it is read again. record checks a draft or a first read the same way, moving the draft to tickets/reads/ once it passes.

A festival's ticket page is known when it is the shop's page an agent chose (tickets/pages.csv: page, or read --url,
which replaces its first read's page, which then needs making again), its first read's, or its first full link to a
ticket shop (a site a recipe reads, or one a site claim says no recipe can). Each festival still to come waits for
something (enums.Waiting), or for nothing: its ticket page found (its links are cut short or go to no ticket shop;
tickets/pages.csv, written by page, records how an agent found it sells them: its shop's page, or that its sales haven't
opened, happen offline or are closed, or that a search found no page, which holds until its links change), a recipe for
its site (unless a site claim says a recipe can't read the site), its recipe fixed, a person's review of its recipe's
repair, its sales to open, or an agent when no two models agreed; one whose reads keep failing waits for a session.
tickets/status.csv holds, for every festival the source database lists, what it waits for (nothing once it is over), its
first_read state, how it sells and its known page; page, read, retry, record, run and recipe ask, propose, accept and
refuse write it again. Waiting is backlog, not a failure.

Re-reads: a dated festival (every tier on sale has an end date and none is limited to a number of tickets) once its
last date has passed; every other festival on every monthly run. A festival whose latest read failed is retried on
every run; after REFUSALS reads in a row refused or unreachable (streak), it waits for a session, where retry reads it
with a visible browser. run --limit N first-reads N festivals at most, as the Action's limit input asks.
"""

import argparse
import collections
import datetime as dt
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal, NamedTuple

import anthropic
from pydantic import ValidationError

from pipeline import calls, data, files, states
from pipeline import db as sqlite_db
from pipeline import prompt as prompts
from pipeline.calls import Declined
from pipeline.enums import FirstRead as FirstReadState
from pipeline.enums import Listing, Model, PassKind, Sales, SkipReason, Status, Style, Waiting
from pipeline.extract import ask
from pipeline.read_page import Browsers
from pipeline.records import (
    Dispute,
    Failed,
    FirstRead,
    FirstReadAnswer,
    FoundRow,
    LogEntry,
    ModelReads,
    QuestionTicket,
    Read,
    ReadFestival,
    ReadHeader,
    ReadQuestion,
    errors,
    today,
)
from pipeline.tickets_reading import snapshotted, told
from pipeline.tickets_state import Festival, KnownPage, assessed, festivals, links_hash, src_db, status, waiting
from pipeline.tickets_store import (
    DISPUTED,
    DRAFTS,
    LOG,
    PARTIAL,
    REFUSALS,
    Written,
    append,
    changes,
    checked_read,
    draft,
    first_read,
    host,
    latest_read,
    line,
    log,
    misstated,
    read_problems,
    recheck,
    record,
    recorded,
    save_draft,
    save_read,
    settle_dispute,
    shown,
    site_for,
    sites,
    stored,
    streak,
    written,
)
from pipeline.two_readers import Agreed, read_by_two

# ---- first reads by the models


def asked_of(f: Festival) -> ReadFestival:
    """The festival as a first read is asked about it, and records it."""
    return ReadFestival(
        event_id=f.id,
        title=f.title,
        start_date=f.start_date,
        end_date=f.end_date,
        country=f.country,
        styles=f.styles,
        description=f.description,
    )


def question(f: Festival, entry: Read) -> ReadQuestion:
    """The festival and its page's tickets, as a first read is asked about them."""
    tickets = tuple(QuestionTicket(key=r.key, name=r.name, price=r.price, sold_out=r.sold_out) for r in entry.rows)
    return ReadQuestion.model_validate(asked_of(f).model_dump() | {'tickets': tickets})


def joined(header: ReadHeader, answer: FirstReadAnswer) -> FirstRead:
    """The first read of a festival and a model's answer."""
    return FirstRead(
        event_id=header.event_id,
        title=header.title,
        start_date=header.start_date,
        end_date=header.end_date,
        country=header.country,
        read_by=header.read_by,
        prompt=header.prompt,
        rows_at=header.rows_at,
        styles=header.styles,
        description=header.description,
        passes=answer.passes,
        skipped=answer.skipped,
        rule_quotes=answer.rule_quotes,
    )


def ask_read(
    client: ask.Client, model: Model, f: Festival, entry: Read, entries: Sequence[LogEntry]
) -> FirstRead | Declined:
    """One model's first read, checked, with one retry on the checker's lines; or why there is none."""
    header = draft_of(f, entry, model)

    def check(text: str) -> FirstRead | list[str]:
        try:
            fr = joined(header, FirstReadAnswer.parse(text))
        except ValidationError as e:
            return errors(e, 'schema')
        return read_problems(fr, entries) or fr

    prompt = prompts.current('first_read')
    request = ask.Request(model, prompt, prompt.message(question(f, entry)), f'{f.id} {model}', 'first_read')
    return ask.structured(client, request, check)


type Meaning = tuple[
    frozenset[
        tuple[
            PassKind,
            Style | None,
            int | None,
            int | None,
            bool,
            frozenset[tuple[frozenset[str], str | None, str | None, int | None]],
        ]
    ],
    frozenset[tuple[str, SkipReason | None]],
]


def meaning(fr: FirstRead) -> Meaning:
    """What two first reads must agree on: which tickets are skipped, which share a pass and a tier, each pass's
    kind, style, people, days (a day pass is one day, whether its days say 1 or nothing) and hotel, each tier's dates
    and quantity, and why a ticket is skipped where a consumer tells its reasons apart (a skip_reason whose
    disposition is not kept). Labels and quotes may differ."""
    told = {s.key for s in states.of('skip_reason') if s.disposition != states.Disposition.KEPT}
    return frozenset(
        (
            ps.kind,
            ps.style,
            ps.group_size,
            1 if ps.kind == PassKind.DAY else ps.days,
            ps.includes_hotel,
            frozenset((frozenset(t.keys), t.from_, t.until, t.quantity) for t in ps.tiers),
        )
        for ps in fr.passes
    ), frozenset((s.key, s.reason if s.reason in told else None) for s in fr.skipped)


def kept(event_id: int, entry: Read) -> dict[Model, FirstRead]:
    """The models' reads already paid for of these rows, to the current prompt (tickets/partial/)."""
    path = data(PARTIAL) / f'{event_id}.json'
    if not path.exists():
        return {}
    found = ModelReads.model_validate_json(path.read_bytes())
    current = found.rows_at == entry.at and prompts.is_current('first_read', found.prompt)
    return dict(found.reads) if current else {}


def keep(event_id: int, entry: Read, reads: Mapping[Model, FirstRead]) -> None:
    """Keep the reads paid for until they settle, or forget them once they have (none to keep)."""
    path = data(PARTIAL) / f'{event_id}.json'
    if not reads:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    prompt = prompts.current('first_read').hash
    files.write(path, ModelReads(rows_at=entry.at, prompt=prompt, reads=dict(reads)).dumped())


def models_read(
    client: ask.Client, f: Festival, entry: Read, entries: Sequence[LogEntry]
) -> FirstRead | Dispute | Declined:
    """The first read two models agree on (two_readers), its read_by naming them. Two reads made or more and no two
    agreeing are a dispute, in tickets/disputed/ for an agent. Fewer, and the festival is read again next run: why, the
    reads made kept, so that none is paid for twice."""
    reads = kept(f.id, entry)
    match read_by_two(reads, lambda m: ask_read(client, m, f, entry, entries), meaning):
        case Declined() as d:
            keep(f.id, entry, reads)
            return d
        case Agreed(read, by):
            keep(f.id, entry, {})
            return read.model_copy(update={'read_by': ' + '.join(by)})
        case None:
            keep(f.id, entry, {})
    dispute = Dispute(rows_at=entry.at, prompt=prompts.current('first_read').hash, reads=reads)
    files.write(data(DISPUTED) / f'{f.id}.json', dispute.dumped())
    return dispute


# ---- commands

FULL_URL = re.compile(r'https?://[^\s…]+')


def full_url(url: str) -> str:
    if not FULL_URL.fullmatch(url):
        sys.exit(f'{url}: not a full address')
    return url


def draft_of(f: Festival, entry: Read, by: str) -> ReadHeader:
    header = {'read_by': by, 'prompt': prompts.current('first_read').hash, 'rows_at': entry.at}
    return ReadHeader.model_validate(asked_of(f).model_dump() | header)


def one(db: sqlite_db.Reader, event_id: int, page: str | None = None) -> Festival:
    f = next(iter(festivals(db, today(), event_id)), None)
    if f is None:
        sys.exit(f'{event_id}: no such festival, or it is cancelled or no longer listed')
    return replace(f, page=KnownPage(page, site_for(page, sites()))) if page else f


def cmd_read(db: sqlite_db.Reader, event_id: int, url: str | None = None, *, visible: bool | None = None) -> None:
    """Read the festival's known ticket page, or the one url names, which becomes its known page (tickets/pages.csv),
    so that the next run reads it too."""
    f = one(db, event_id, url and full_url(url))
    if url and f.page:
        found(
            FoundRow(
                event_id=event_id,
                event=f.title,
                state=Sales.SHOP,
                page=f.page.url,
                links=None,
                found_by='agent',
                note='read --url',
            )
        )
    if not f.page:
        sys.exit(f'{event_id}: no known ticket page; find it and pass --url')
    url, site = f.page
    if not site:
        sys.exit(
            f'{event_id}: no recipe for {host(url)}; draft one, naming its site: mise run tickets -- recipe draft SITE '
            f'--host {host(url)} (docs/guides/writing-a-recipe.md)'
        )
    with Browsers() as browsers:
        entry, kept = snapshotted(event_id, url, site, browsers, visible=visible)
    if isinstance(entry, Declined):
        sys.exit(f'{event_id}: {entry.why}')
    append(event_id, entry)
    _ = status(db)
    if isinstance(entry, Failed):
        sys.exit(
            f'{event_id}: {entry.status}: '
            + ('; '.join(map(told, entry.faults)) or entry.why)
            + (f'; try: mise run tickets -- retry {event_id}' if entry.status == Status.REFUSED else '')
            + (
                f'\nits page is kept in {shown(kept)}; repair its recipe: mise run tickets -- recipe draft '
                f'{site.recipe.site}'
                if kept
                else ''
            )
        )
    if entry.status == Status.CLOSED:
        print(f'{event_id}: its page says its sales are closed ({entry.notice}), read at {entry.at.isoformat()}')
        return
    print(f'{event_id}: {len(entry.rows)} tickets read at {entry.at.isoformat()} from {entry.url}')
    for r in entry.rows:
        print(f'  {r.key:>12}  {line(r)}{"  (sold out)" if r.sold_out else ""}')


def cmd_draft(db: sqlite_db.Reader, event_id: int) -> None:
    f, path = one(db, event_id), data(DRAFTS) / f'{event_id}.json'
    if path.exists():
        sys.exit(f'{shown(path)} exists; delete it to start the draft again')
    if not (entry := latest_read(f.log)):
        sys.exit(f'{event_id}: no read rows yet; run: mise run tickets -- read {event_id}')
    save_draft(draft_of(f, entry, 'agent'))
    asked = data(DRAFTS) / f'{event_id}.prompt.md'
    prompt = prompts.current('first_read')
    files.write(asked, prompt.text + '\n======== the message ========\n\n' + prompt.message(question(f, entry)) + '\n')
    print(
        f'Fill passes, skipped and rule_quotes in {shown(path)} following {shown(asked)}, the prompt the models '
        f'answer, with the festival and the tickets of the read at {entry.at.isoformat()}; '
        f'then run: mise run tickets -- record {event_id}'
    )


def cmd_check(event_id: int) -> None:
    """The problems record would find in the festival's draft (or first read), without writing anything."""
    text = draft(event_id)
    fr = checked_read(text) if text is not None else first_read(event_id)
    match fr:
        case None:
            sys.exit(f'{event_id}: no draft or first read')
        case list():
            sys.exit('\n'.join(f'{event_id}: {p}' for p in fr))
        case _:
            pass
    match written(event_id, fr, log(event_id), sites()):
        case Written() as w:
            print(
                f'{event_id}: passes; {len(w.tiers)} prices'
                + (f', {len(w.unread)} tickets not read' if w.unread else '')
            )
        case list() as found:
            sys.exit('\n'.join(found))


def cmd_record(db: sqlite_db.Reader, event_id: int) -> None:
    """Record the festival's draft, or check its first read, once a draft says of the festival what the export
    does."""
    if (text := draft(event_id)) is not None and isinstance(fr := checked_read(text), FirstRead):
        f = one(db, event_id)
        if (entry := latest_read(f.log)) and (wrong := misstated(fr, draft_of(f, entry, fr.read_by))):
            sys.exit('\n'.join(f'{event_id}: {w}' for w in wrong))
    if found := record(event_id):
        sys.exit('\n'.join(found))
    _ = status(db)
    print('Then: mise run load, mise run resolve and mise run build:data')


def todo_notes(f: Festival, today: dt.date) -> list[str]:
    """What todo says of a festival: when to read it again, its failed reads, and its first read."""
    notes: list[str] = []
    if f.first_read:
        kind, due, why = recheck(f.tiers, f.start_date, today)
        notes.append(f'{kind}: {"due" if due else "not due"}, {why}')
        if f.log and isinstance(last := f.log[-1], Failed):
            n = streak(f.log)
            notes.append(
                f'latest read failed ({last.status}: {last.why})'
                + (f', {n} in a row' if n > 1 else '')
                + (f'; read it in a session: mise run tickets -- retry {f.id}' if n >= REFUSALS else '')
            )
    if f.needs_read:
        w = waiting(f)
        notes.append(
            f'first read needed, {f.need}: {states.state("first_read", f.need).criterion}'
            + ('' if w == Waiting.NOTHING else f'; waits for {w} ({states.state("waits_for", w).owner})')
        )
    if f.disputed:
        notes.append(f'no two models agreed: tickets/disputed/{f.id}.json')
    return notes


def cmd_todo(db: sqlite_db.Reader) -> None:
    day = today()
    fs = festivals(db, day)
    for f in fs:
        if not f.first_read and not f.needs_read:
            continue
        print(f'{f.id}  {f.start_date}  {f.title[:50]}')
        for n in todo_notes(f, day):
            print(f'      {n}')
        for u in ([f.page.url] if f.page else list(f.links))[:3]:
            print(f'      {u}')
    counts = collections.Counter(waiting(f) for f in fs)
    print('\nwaits for: ' + '; '.join(f'{n} {w}' for w, n in counts.most_common()))


class Sold(NamedTuple):
    """How an agent found a festival sells its tickets: its shop's page (or none), the sales state, how it was found
    or why there is none, and who found it."""

    page: str | None
    state: Sales
    note: str
    by: str


def found(row: FoundRow) -> None:
    """Record how a festival sells (tickets/pages.csv), in place of what was recorded before."""
    rows = [r for r in FoundRow.read() if r.event_id != row.event_id]
    FoundRow.write(sorted([*rows, row], key=lambda r: r.event_id))


def cmd_page(db: sqlite_db.Reader, event_id: int, sold: Sold) -> None:
    """Record how a festival with no known ticket page sells its tickets: its shop's page, or that its sales haven't
    opened, happen offline, are closed, or that a search of its links and the web found no page."""
    url, state, note, by = sold
    f = one(db, event_id)
    if f.first_read:
        sys.exit(f'{event_id}: it has a first read; read a new page with: read {event_id} --url URL')
    if url:
        _ = full_url(url)
    try:
        row = FoundRow(
            event_id=event_id,
            event=f.title,
            state=state,
            page=url,
            links=links_hash(f.links) if state == Sales.NONE_FOUND else None,
            found_by=by,
            note=note,
        )
    except ValidationError as e:
        sys.exit('\n'.join(errors(e, f'{event_id}')))
    found(row)
    _ = status(db)
    print(
        f'{event_id}: {state}'
        + (f' {url}' if url else '')
        + ('' if state != Sales.SHOP or not url or site_for(url, sites()) else f'; no recipe for {host(url)} yet')
    )


def cmd_changes(event_id: int | None = None) -> None:
    for i in [event_id] if event_id is not None else sorted(int(p.stem) for p in data(LOG).glob('*.jsonl')):
        for day, text in changes(log(i)):
            print(f'{i}  {day}  {text}')


def cmd_retry(db: sqlite_db.Reader, event_id: int) -> None:
    cmd_read(db, event_id, visible=True)
    cmd_record(db, event_id)


type Part = Literal['pages', 'models', 'repairs']
PARTS: tuple[Part, ...] = ('pages', 'models', 'repairs')


class Run:
    """The monthly Action's run: the reads it makes, what it found wrong, and what stopped its calls: a page read
    that can be made nowhere here (no browser) stops the page reads; the month's budget, or a call to the models that
    cannot succeed as made, stops the first reads; limit bounds how many festivals the models read. parts are what it
    does: its page reads, which need no key, and its first reads by the models, from the rows read today, which need
    no browser; the Action makes them in jobs of their own, so that no page is read from the web where the key is. Its
    repairs are tickets_monthly.run's."""

    def __init__(
        self,
        db: sqlite_db.Reader,
        today: dt.date,
        browsers: Browsers,
        limit: int | None = None,
        parts: Sequence[Part] = PARTS,
    ) -> None:
        self.db, self.today, self.browsers, self.limit, self.parts = db, today, browsers, limit, parts
        self.client: ask.Client | None = None
        self.alarms: list[str] = []
        self.pages: Declined | None = None  # what stopped the page reads
        self.models: Declined | None = None  # what stopped the first reads
        self.unread: list[tuple[int, Declined]] = []  # the festivals the models left without a first read, and why
        self.asked = 0

    def make(self, f: Festival, entry: Read) -> None:
        """A first read of the festival by the models, saved when two agree."""
        if 'models' not in self.parts or self.models or (self.limit is not None and self.asked >= self.limit):
            return
        self.asked += 1
        self.client = self.client or anthropic.Anthropic()
        match models_read(self.client, f, entry, log(f.id)):
            case FirstRead() as new:
                save_read(new)
                settle_dispute(f.id, new)
                print(f'{f.id}: first read by {new.read_by}')
            case Dispute():
                print(f'{f.id}: first read disputed: tickets/disputed/{f.id}.json')
            case Declined() as d:
                print(f'{f.id}: no first read: {d.cause}: {d.why}', file=sys.stderr)
                self.unread.append((f.id, d))
                if d.stops:
                    self.models = d

    def read(self, f: Festival) -> LogEntry | None:
        """A new read of the festival's page, logged; None once the page reads have stopped, or when this run reads
        none."""
        if 'pages' not in self.parts or self.pages or not (f.page and f.page.site):
            return None
        match snapshotted(f.id, f.page.url, f.page.site, self.browsers)[0]:
            case Declined() as d:
                self.pages = d
                self.alarms.append(f'{d.why}: no ticket page was read from here on')
                return None
            case entry:
                append(f.id, entry)
                print(f'{f.id}: {entry.status}' + (f': {entry.why}' if isinstance(entry, Failed) else ''))
                if isinstance(entry, Failed) and entry.status == Status.LAYOUT_BROKEN:
                    self.alarms.append(
                        f'{f.id}: layout broken ({entry.why}): the recipe {entry.recipe} needs repairing; what to do: '
                        'mise run tickets -- broken'
                    )
                elif streak(log(f.id)) == REFUSALS:
                    self.alarms.append(
                        f'{f.id}: {REFUSALS} failed reads in a row; read it in a session: mise run tickets -- retry '
                        f'{f.id}'
                    )
                return entry

    def reread(self, f: Festival) -> Festival:
        """Read again a festival whose prices are due or whose latest read failed; the festival as of the new read."""
        if not f.first_read:
            return f
        if not (recheck(f.tiers, f.start_date, self.today)[1] or (f.log and isinstance(f.log[-1], Failed))):
            return f
        if self.read(f) is None:
            return f
        return assessed(replace(f, log=tuple(log(f.id))), self.today)

    def first_reads(self, f: Festival) -> None:
        """A first read for a festival that needs one, from rows read today."""
        if not (f.needs_read and f.need != FirstReadState.DISPUTED and f.page and f.page.site):
            return
        entry = latest_read(f.log)
        if entry is None or entry.at.date() != self.today:
            entry = self.read(f)
        if isinstance(entry, Read) and entry.rows:  # a page that lists nothing has nothing to read
            self.make(f, entry)

    def verdict(self) -> str | None:
        """What the run exits with: every alarm, and the festivals left without a first read."""
        unread = calls.failed('first reads', self.unread)
        return '\n'.join([*self.alarms, *([unread] if unread else [])]) or None


def unreadable(db: sqlite_db.Reader, ids: set[int]) -> str | None:
    """Why a run can read some of these festivals not at all, naming each: none in the export, cancelled, or no longer
    listed (festivals() leaves them out); None when it can read every one."""
    asked = (json.dumps(sorted(ids)),)
    found = set(db.column(int, 'select id from events where id in (select value from json_each(?))', asked))
    cancelled = db.column(
        int, 'select id from events where cancelled is 1 and id in (select value from json_each(?)) order by id', asked
    )
    gone = db.column(
        int,
        'select id from events where cancelled is not 1 and listing != ? and id in (select value from json_each(?))'
        ' order by id',
        (Listing.LISTED, *asked),
    )
    said = [('no such festival', sorted(ids - found)), ('cancelled', cancelled), ('no longer listed', gone)]
    return '; '.join(f'{why}: {", ".join(map(str, these))}' for why, these in said if these) or None


def cmd_run(
    db: sqlite_db.Reader,
    ids: set[int] | None = None,
    limit: int | None = None,
    parts: Sequence[Part] = PARTS,
    *,
    pages_in: Path | None = None,
) -> None:
    """Re-read what is due and retry failures, first-read with the models what needs it (at most limit festivals),
    and make again, from their latest logged rows, the first reads of festivals now past that follow another prompt
    (of the festivals ids names, when it names some); then ask models for a repair of each recipe that is broken
    (tickets_monthly.run); of these, the parts named (Run). Exits 1 naming each festival whose page broke its recipe,
    reached REFUSALS failures, no longer fits its first read, or got no first read from the models (pipeline/calls.py),
    and each site whose recipe is broken."""
    if ids and (why := unreadable(db, ids)):
        sys.exit(why)
    failed = read_all(db, ids, limit, parts, pages_in) if {'pages', 'models'} & set(parts) else None
    if 'repairs' in parts:
        from pipeline import tickets_monthly

        if failed:
            print(failed, file=sys.stderr)
        tickets_monthly.run(db, ids, limit, anthropic.Anthropic)
    if failed:
        sys.exit(failed)


def read_all(
    db: sqlite_db.Reader, ids: set[int] | None, limit: int | None, parts: Sequence[Part], pages_in: Path | None
) -> str | None:
    """The run's page reads and first reads (cmd_run), of the parts named: what it fails with, if anything."""
    day = today()
    with Browsers(pages_in=pages_in) as browsers:
        run = Run(db, day, browsers, limit, parts)
        for f in (f for f in festivals(db, day) if not ids or f.id in ids):
            run.first_reads(run.reread(f))
        for f in festivals(db, day, every=True):
            redo = f.over and (not ids or f.id in ids) and f.need == FirstReadState.REDO_PROMPT
            if redo and (entry := latest_read(f.log)):
                run.make(f, entry)  # its page sells nothing any more; its logged rows still say what it sold
    if 'models' in parts:  # the reads as the first reads now stand
        run.alarms += recorded(stored()).problems
    counts = status(db)
    print('waits for: ' + '; '.join(f'{n} {w}' for w, n in counts.most_common()))
    return run.verdict()


class Args(argparse.Namespace):
    cmd: str = ''
    id: int | None = None
    url: str | None = None
    state: Sales = Sales.SHOP
    note: str = ''
    by: str = 'agent'
    only: set[int] | None = None
    limit: int | None = None
    part: Part | None = None
    pages_in: Path | None = None
    file: Path = Path()
    action: str = ''
    site: str = ''
    host: list[str] | None = None
    again: bool = False
    festival: int | None = None


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Prices from festivals' ticket pages.")
    sub = ap.add_subparsers(dest='cmd', required=True)
    _ = sub.add_parser('todo', help='what needs doing')
    r = sub.add_parser('read', help="read a festival's ticket page and log its rows")
    _ = r.add_argument('id', type=int)
    _ = r.add_argument('--url', help='the ticket page to read: it becomes the known one, replacing any other')
    for name, text in (
        ('draft', 'a first read to fill, from the latest rows'),
        ('record', 'check and write the prices'),
        ('check', 'what record would find wrong, writing nothing'),
        ('retry', 'read with a visible browser, then record'),
    ):
        _ = sub.add_parser(name, help=text).add_argument('id', type=int)
    _ = sub.add_parser('changes', help='what changed between reads').add_argument('id', type=int, nargs='?')
    pg = sub.add_parser('page', help='record where a festival with no known ticket page sells its tickets')
    _ = pg.add_argument('id', type=int)
    _ = pg.add_argument('url', nargs='?', help='the ticket page')
    _ = pg.add_argument(
        '--state',
        type=Sales,
        choices=list(Sales),
        default=Sales.SHOP,
        help='shop (the default, with its page), ' + ', '.join(s for s in Sales if s != Sales.SHOP),
    )
    _ = pg.add_argument('--note', required=True, help='how it was found, or why there is none')
    _ = pg.add_argument('--by', default='agent', help='who found it')
    rc = sub.add_parser(
        'recipe',
        help="repair a site's recipe, or write one for a new site (pipeline/tickets_repair.py); state asks models what "
        'its pages show, or, with --festival, takes your own word for one on standard input, as JSON '
        '(records.Statement); snapshot and fill take the draft there (records.RecipeDraft)',
    )
    _ = rc.add_argument('action', choices=RECIPE_ACTIONS)
    _ = rc.add_argument('site', help="the site's name, its recipe's file's (tickets/sites/SITE.json)")
    _ = rc.add_argument('--host', action='append', help='a host of its pages, for a new site (state, draft, ask)')
    _ = rc.add_argument(
        '--by',
        default='agent',
        help='who made the draft, or accepts or refuses it: agent, admin, or a model (ask: always the model asked)',
    )
    _ = rc.add_argument(
        '--again',
        action='store_true',
        help='ask, state: ask models once more about a recipe they were asked about by the same prompt',
    )
    _ = rc.add_argument(
        '--festival',
        type=int,
        help="state: the festival whose page the statement on standard input, an agent's own, is of",
    )
    run = sub.add_parser('run', help='the monthly Action')
    _ = run.add_argument('--only', type=sqlite_db.festival_ids, help='only these festivals, by id: "16909,18806"')
    _ = run.add_argument(
        '--limit',
        type=sqlite_db.at_least_one,
        help='first reads by the models for this many festivals at most, and repairs for this many sites',
    )
    _ = run.add_argument(
        '--part',
        choices=PARTS,
        help='only the page reads (no key needed), the first reads by the models, or the repairs asked of them',
    )
    _ = run.add_argument(
        '--pages-in',
        type=Path,
        help='a folder where the pages read stay once the run is over, one folder a festival',
    )
    br = sub.add_parser(
        'broken',
        help='the sites whose recipe is broken: what waits for the admin, or why nothing does, and what to run',
    )
    _ = br.add_argument('--only', type=sqlite_db.festival_ids, help="only these festivals' sites, by id")
    sn = sub.add_parser(
        'snapshots', help='the pages kept of broken recipes, from one job of the Action to the next (tickets_handed)'
    )
    _ = sn.add_argument('action', choices=('give', 'take'))
    _ = sn.add_argument('file', type=Path, help='the archive that holds them')
    _ = sub.add_parser(
        'sift', help="set aside each site's repairs and proposal that arrived from the Action's other job and are none"
    )
    return ap


RECIPE_ACTIONS = ('state', 'draft', 'snapshot', 'fill', 'ask', 'propose', 'accept', 'refuse')


def given_in(what: str) -> str:
    """The draft or the statement on standard input, a record of this name."""
    if sys.stdin.isatty():
        sys.exit(f'nothing on standard input: give the JSON of a records.{what}, as < FILE')
    return sys.stdin.read()


def cmd_recipe(db: sqlite_db.Reader, a: Args) -> None:
    from pipeline import tickets_repair as repair

    by = repair.maker(a.by)
    match a.action, a.festival:
        case 'state', None:
            repair.cmd_state_by_models(db, a.site, a.host or (), anthropic.Anthropic(), again=a.again)
        case 'state', int(event_id):
            repair.cmd_state(db, a.site, a.host or (), event_id, given_in('Statement'))
        case 'draft', _:
            repair.cmd_draft(db, a.site, a.host or ())
        case 'ask', _:
            repair.cmd_ask(db, a.site, a.host or (), anthropic.Anthropic(), again=a.again)
        case 'snapshot', _:
            repair.cmd_snapshot(db, a.site, given_in('RecipeDraft'))
        case 'fill', _:
            repair.cmd_fill(db, a.site, given_in('RecipeDraft'))
        case 'propose', _:
            repair.cmd_propose(db, a.site, by)
        case 'accept', _:
            repair.cmd_accept(db, a.site, by)
        case _:
            repair.cmd_refuse(db, a.site, by)


def cmd_monthly(db: sqlite_db.Reader, a: Args) -> None:
    """What the jobs of the monthly run hand on, and what it tells the admin."""
    from pipeline import tickets_handed as handed
    from pipeline import tickets_monthly as monthly

    match a.cmd, a.action:
        case 'broken', _:
            monthly.show(db, a.only)
        case 'snapshots', 'give':
            handed.give(monthly.pages_to_hand(db), a.file)
        case 'snapshots', _:
            handed.take(a.file)
        case _:
            if found := handed.sift():
                _ = status(db)  # as the repairs now are
                sys.exit('\n'.join(['refused, and not pushed:', *found]))


def reads_pages(a: Args) -> bool:
    """Whether the command reads ticket pages from the web, where a recipe may need a visible browser."""
    match a.cmd:
        case 'read' | 'retry':
            return True
        case 'recipe':
            return a.action in {'snapshot', 'accept'}
        case 'run':
            return a.part in {None, 'pages'}
        case _:
            return False


def main() -> None:
    a = parser().parse_args(namespace=Args())
    if reads_pages(a):
        from pipeline import read_page

        read_page.on_display()
    # every command that names its festival requires its id (parser), so it is an int there, 0 included
    match a.cmd, a.id:
        case 'check', int(i):
            return cmd_check(i)
        case 'changes', i:
            return cmd_changes(i)
        case _:
            pass
    with src_db() as db:
        on_export(db, a)
    return None


def on_export(db: sqlite_db.Reader, a: Args) -> None:
    """The commands that read the export."""
    match a.cmd, a.id:
        case 'todo', _:
            cmd_todo(db)
        case 'read', int(i):
            cmd_read(db, i, a.url)
        case 'draft', int(i):
            cmd_draft(db, i)
        case 'record', int(i):
            cmd_record(db, i)
        case 'retry', int(i):
            cmd_retry(db, i)
        case 'page', int(i):
            cmd_page(db, i, Sold(a.url, a.state, a.note, a.by))
        case 'recipe', _:
            cmd_recipe(db, a)
        case 'broken' | 'snapshots' | 'sift', _:
            cmd_monthly(db, a)
        case _:
            cmd_run(db, a.only, a.limit, (a.part,) if a.part else PARTS, pages_in=a.pages_in)


if __name__ == '__main__':
    main()
