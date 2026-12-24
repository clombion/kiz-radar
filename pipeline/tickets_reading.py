"""Reading a ticket page by its site's recipe (pipeline/tickets.py): an API's JSON with plain requests, or a page in a
browser (pipeline/read_page.py); each attempt as its log entry. A page that shows no ticket rows and says, in words its
recipe's closed pattern matches, that its sales are closed or suspended is a closed read, not a broken recipe: the site
may take down a page's shop when its organiser closes it.

A read takes its page from a Source: the web (Live), which can keep what it fetched as it reads it, so that a read that
broke its recipe leaves a snapshot (records.Snapshot, tickets/snapshots/) to read again with another recipe; or such a
snapshot (Kept), read with no network, as a repair's check does (pipeline/tickets_repair.py). A layout_broken read names
its faults, each a layout_fault state."""

import contextlib
import datetime as dt
import re
import tempfile
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from html import unescape
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple, Protocol, TypedDict, cast
from urllib.parse import urlparse

from pydantic import TypeAdapter, ValidationError

from pipeline import currencies, files, states
from pipeline.calls import Declined, why
from pipeline.enums import CallCause, LayoutFault, Status
from pipeline.records import (
    JSON,
    AddressElsewhere,
    ApiRecipe,
    DuplicateKey,
    Embedded,
    Failed,
    Fault,
    Fetched,
    FromJson,
    FromPage,
    FromText,
    Json,
    LogEntry,
    NoRows,
    NotANumber,
    NoTickets,
    NoWidget,
    PageRecipe,
    Read,
    Row,
    RowField,
    RowRefused,
    SelectorError,
    Snapshot,
    SymbolUnsettled,
    errors,
    now,
)
from pipeline.tickets_store import Site, host, keep

if TYPE_CHECKING:
    from pipeline.read_page import Archive, Browsers

WHY_LENGTH = 300  # a failed read's why is cut to this many characters
HTTP_ERROR = 400  # an HTTP status from this one up is an error
FREE = re.compile(r'(?i)\s*(free|gratuit|gratis|gratuito|kostenlos)\s*')
LIST: TypeAdapter[list[Json]] = TypeAdapter(list[Json])  # an API's list of tickets
type Raw = Mapping[str, str | None]  # a ticket as read_page.rows() reads it: each recipe field's text, or None
HIDDEN = re.compile(r'(?is)<(script|style|template)\b.*?</\1\s*>|<!--.*?-->')
TAG = re.compile(r'<[^>]+>')


type Shown = tuple[int | None, str, list[dict[str, str | None]], str]  # read_page.rows(): status, title, rows, text
ROW_FIELDS: frozenset[str] = frozenset(Row.model_fields)
WHOLE = ''  # where read_page.rows() gives a row's whole text, beside its recipe's fields


class FailedAt(TypedDict):
    """What a failed read's entry says of where it got."""

    at: dt.datetime
    page: str
    recipe: str
    url: str | None
    http: int | None


class Fetch(NamedTuple):
    """What a plain request got: its HTTP status and its text."""

    status: int
    text: str


class Source(Protocol):
    """Where a read takes a page from: get() fetches an address with a plain request, rows() reads a page in a
    browser by a recipe (read_page.rows), leaving the whole text of each in texts. Each raises read_page's
    UnreachableError when nothing answered."""

    @property
    def texts(self) -> list[str]: ...

    def get(self, url: str) -> Fetch: ...

    def rows(self, url: str, recipe: PageRecipe, *, visible: bool | None) -> Shown: ...


@dataclass
class Live:
    """The web, in the run's browsers; with an archive, what it fetches is kept there as it reads it (fetched, the
    page it opened in a browser, and whether that browser was visible), for a snapshot."""

    browsers: 'Browsers'
    archive: 'Archive | None' = None
    fetched: list[Fetched] = field(default_factory=list[Fetched])
    address: str | None = None
    visible: bool = False
    texts: list[str] = field(default_factory=list[str])

    def get(self, url: str) -> Fetch:
        from curl_cffi import requests
        from curl_cffi.requests.exceptions import RequestException

        from pipeline.read_page import UnreachableError

        try:
            response = requests.get(url, impersonate='chrome', timeout=60)
        except RequestException as e:  # no HTTP answer to judge
            raise UnreachableError(why(e)) from e
        if self.archive:
            name = f'fetched-{len(self.fetched)}.html'
            files.write(self.archive.folder / name, response.text)
            self.fetched.append(Fetched(url=url, status=response.status_code, file=name))
        return Fetch(response.status_code, response.text)

    def rows(self, url: str, recipe: PageRecipe, *, visible: bool | None) -> Shown:
        self.address, self.visible = url, recipe.visible if visible is None else visible
        return noted(browsed(url, recipe, self.browsers, visible=visible, archive=self.archive), self)

    def kept(self, event_id: int, entry: LogEntry) -> Path:
        """Keep what it fetched for a read as the festival's snapshot of it (tickets_store.keep); where it is."""
        if self.archive is None:
            raise ValueError('a read from the web with no archive keeps nothing')
        snapshot = Snapshot(
            event_id=event_id,
            at=entry.at,
            page=entry.page,
            recipe=entry.recipe,
            fetched=tuple(self.fetched),
            address=self.address,
            visible=self.visible,
        )
        return keep(snapshot, self.archive.folder)


@contextlib.contextmanager
def recording(browsers: 'Browsers', stays: Path | None = None) -> Generator[Live]:
    """The web, keeping what a read fetches in a folder of its own until the read is kept (Live.kept) or left; or in
    this folder, where it stays."""
    from pipeline.read_page import Archive

    if stays:
        stays.mkdir(parents=True, exist_ok=True)
        yield Live(browsers, Archive(stays))
        return
    with tempfile.TemporaryDirectory() as folder:
        yield Live(browsers, Archive(Path(folder)))


class NotKeptError(Exception):
    """A read of a snapshot asks for an address the snapshot does not hold: an address its read did not fetch, or a
    page in the browser other than the one its read opened, or none. It says nothing of the recipe, only that the
    snapshot cannot answer it, which a read from the web can."""

    def __init__(self, url: str) -> None:
        super().__init__(f'{url}: not in the snapshot')
        self.url = url


@dataclass(frozen=True)
class Kept:
    """A snapshot of a page (tickets_store.Snapshot, in its folder), read again with no network: an address it fetched
    answers as it did, its browser's page from its archive, which aborts any request it lacks; an address it does not
    hold is a NotKeptError, never a failed read."""

    snapshot: Snapshot
    folder: Path
    browsers: 'Browsers'
    texts: list[str] = field(default_factory=list[str])

    def get(self, url: str) -> Fetch:
        f = next((f for f in self.snapshot.fetched if f.url == url), None)
        if f is None:
            raise NotKeptError(url)
        return Fetch(f.status, (self.folder / f.file).read_text(encoding='utf-8'))

    def rows(self, url: str, recipe: PageRecipe, *, visible: bool | None) -> Shown:
        from pipeline.read_page import Archive

        archive = Archive(self.folder, replay=True)
        if url != self.snapshot.address or not archive.har.exists():
            raise NotKeptError(url)
        return noted(browsed(url, recipe, self.browsers, visible=visible, archive=archive), self)


def noted(shown: Shown, source: Source) -> Shown:
    """What a browser read, the whole text of each row left in its source."""
    source.texts[:] = [r.get(WHOLE) or '' for r in shown[2]]
    return shown


def browsed(
    url: str, recipe: PageRecipe, browsers: 'Browsers', *, visible: bool | None, archive: 'Archive | None'
) -> Shown:
    """read_page.rows(), its page kept in the archive or read from it."""
    from pipeline import read_page

    return read_page.rows(url, recipe, browsers, visible=visible, archive=archive)


class ClosedError(Exception):
    """The page has no ticket widget, and says its sales are closed: the words that say so, and its HTTP status."""

    def __init__(self, notice: str, http: int) -> None:
        super().__init__(notice)
        self.notice, self.http = notice, http


class ElsewhereError(LookupError):
    """A recipe builds an address it may not read (built)."""

    def __init__(self, url: str) -> None:
        super().__init__(f"{url}: not https on one of the recipe's hosts")
        self.url = url


def built(url: str, recipe: PageRecipe | ApiRecipe) -> str:
    """An address a recipe builds from what a page says, which is https on one of the recipe's hosts: a page, or a
    pattern that matches too much, sends no read elsewhere. ElsewhereError when it is not."""
    try:
        there = urlparse(url).scheme == 'https' and host(url) in recipe.hosts
    except ValueError:  # no address
        there = False
    if not there:
        raise ElsewhereError(url)
    return url


def html_text(html: str) -> str:
    """An HTML page's text, roughly as a browser shows it: its scripts, styles and comments left out, its tags as
    spaces, its entities read."""
    return unescape(TAG.sub(' ', HIDDEN.sub(' ', html)))


def said_closed(text: str, recipe: 'PageRecipe | ApiRecipe') -> str | None:
    """The words by which a page's text, its whitespace collapsed, says its sales are closed, as its recipe's closed
    pattern matches them; None when it doesn't, or the recipe has none."""
    if not recipe.closed:
        return None
    m = re.search(recipe.closed, ' '.join(text.split()))
    return m[0] if m else None


def number(text: str | None) -> float | None:
    """'3,125.00', '1.800,00', '81.03' and '1 800' as numbers: the last separator before one or two digits is the
    decimal point, every other one separates thousands. None when it is no number."""
    s = re.sub(r"[\s’']", '', text or '')
    if not re.fullmatch(r'\d+(?:[.,]\d+)*', s):
        return None
    whole, dec = (m[1], m[2]) if (m := re.fullmatch(r'(.*)[.,](\d{1,2})', s)) else (s, '')
    return float(re.sub(r'\D', '', whole) + ('.' + dec if dec else ''))


def parsed(raw: Raw, settled: Mapping[str, str]) -> dict[str, object]:
    """A row as logged, from read_page.rows()'s strings: whitespace collapsed, numbers read, currency symbols as codes
    (pipeline/currencies.py; a symbol of several currencies as settled, its recipe's symbols for the page's host,
    says, else none), and the amount what a buyer pays: the price plus the fee the site adds to it, when it shows
    one."""
    text = {k: None if v is None else ' '.join(v.split()) for k, v in raw.items()}

    def code(t: str | None) -> str | None:
        return t and currencies.code(t, settled)

    amount, fee = number(text['amount']), number(text['fee']) or None  # a fee of 0 is none
    if amount is None and text['price'] and FREE.fullmatch(text['price']):
        amount = 0.0  # a free ticket shows a word, not a number
    return {
        'key': text['key'],
        'name': text['name'],
        'price': text['price'],
        'amount': round(amount + fee, 2) if amount is not None and fee is not None else amount,
        'fee': fee,
        'currency': code(text['currency']),
        'alt_price': text['alt_price'],
        'alt_amount': number(text['alt_amount']),
        'alt_currency': code(text['alt_currency']),
        'sold_out': bool(text['sold_out']),
    }


def widget(url: str, recipe: PageRecipe, source: Source) -> str:
    """The address that shows the tickets: the page's own, or the one its recipe's widget builds from a pattern found
    in the page's address or in its HTML ({0} the match, {1}… its groups, {host} the page's host). ClosedError when
    its HTML has none and says its sales are closed; ElsewhereError when it builds one that is not the recipe's
    (built); read_page's UnreachableError when it answers an HTTP error."""
    w = recipe.widget
    if not w:
        return url
    if w.in_ == 'address':
        m = re.search(w.pattern, url)
        return built(fill(w.address, m, url), recipe) if m else url
    if re.match(w.pattern, url):  # already the address the widget points to
        return url
    from pipeline.read_page import UnreachableError

    response = source.get(url)
    m = re.search(w.pattern, response.text)
    if not m and (said := said_closed(html_text(response.text), recipe)):
        raise ClosedError(said, response.status)
    if response.status >= HTTP_ERROR:
        raise UnreachableError(f'HTTP {response.status} on {url}')
    if m:
        return built(fill(w.address, m, url), recipe)
    raise LookupError(f'no ticket widget on {url}')


def fill(template: str, match: re.Match[str], url: str) -> str:
    return re.sub(r'\{(\w+)\}', lambda t: host(url) if t[1] == 'host' else match.group(int(t[1])), template)


def dotted(value: Json, path: str) -> Json:
    """The value at a dotted path ('' is the value itself); * is any key of a dict, its first."""
    for part in path.split('.') if path else ():
        if not isinstance(value, dict):
            return None
        value = next(iter(value.values()), None) if part == '*' else value.get(part)
    return value


def as_text(value: Json) -> str | None:
    return None if value is None else str(value).lower() if isinstance(value, bool) else str(value)


def first_group(pattern: str, text: str) -> str | None:
    """The first group of the pattern's first match in the text (all of the match when it has no group), or None."""
    return (m[1] if m.groups() else m[0]) if (m := re.search(pattern, text)) else None


def api_value(f: FromJson | FromPage | FromText | None, item: Json, html: str) -> str | None:
    """A ticket's value by an api field of its recipe, as read_page.rows() gives values: a string or None."""
    match f:
        case None:
            return None
        case FromJson():
            v = as_text(dotted(item, f.json_))
        case FromPage():
            pattern = re.sub(r'\{([A-Za-z_][\w.*-]*)\}', lambda m: re.escape(as_text(dotted(item, m[1])) or ''), f.page)
            v = None if (found := first_group(pattern, html)) is None else unescape(found)
        case FromText():
            v = re.sub(r'\{([\w.]+)\}', lambda m: as_text(dotted(item, m[1])) or '', f.text)
    return first_group(f.match, v) if v is not None and f.match else v


def api_rows(page: str, recipe: ApiRecipe, source: Source) -> tuple[int, str, list[dict[str, str | None]], str]:
    """(HTTP status, the address read, the tickets as read_page.rows() gives rows, the festival's page's text) for a
    site whose tickets come as JSON: each ticket of its API's list (the event's id from the page, then the API), or of
    the list its page embeds. ClosedError when the page has neither and says its sales are closed; ElsewhereError when
    the API's address is not the recipe's (built); read_page's UnreachableError when the page answers an HTTP error."""
    from pipeline.read_page import UnreachableError

    html = source.get(page)
    pattern = recipe.api.json_ if isinstance(recipe.api, Embedded) else recipe.api.id
    if not (m := re.search(pattern, html.text)) and (said := said_closed(html_text(html.text), recipe)):
        raise ClosedError(said, html.status)
    if html.status >= HTTP_ERROR:
        raise UnreachableError(f'HTTP {html.status} on {page}')
    if isinstance(recipe.api, Embedded):
        if not m:
            raise LookupError(f'no tickets in JSON on {page}')
        status, url, text = html.status, page, unescape(m[1])
    else:
        if not m:
            raise LookupError(f'no event id on {page}')
        url = built(recipe.api.url.replace('{id}', m[1]), recipe)
        response = source.get(url)
        if response.status >= HTTP_ERROR:
            return response.status, url, [], ''
        status, text = response.status, response.text
    return status, url, json_rows(text, recipe, html.text, url), html_text(html.text)


def json_rows(text: str, recipe: ApiRecipe, html: str, where: str) -> list[dict[str, str | None]]:
    """The tickets of a JSON text by the recipe, as read_page.rows() gives rows: each of its list, read on its own
    (html is the festival's page, which page fields read)."""
    try:
        items = LIST.validate_python(dotted(JSON.validate_json(text), recipe.api.items))
    except ValidationError as e:
        raise ValueError(f'{where}: no list of tickets at {recipe.api.items!r} in its JSON') from e
    return [{k: api_value(f, item, html) for k, f in recipe.fields.named()} for item in items]


@dataclass(frozen=True)
class Attempt:
    """A read of a ticket page under way: when, which page, by which recipe, and once it got that far, the address
    read and its HTTP status."""

    at: dt.datetime
    page: str
    recipe: str
    url: str | None = None
    http: int | None = None

    def failed(self, status: Literal[Status.REFUSED, Status.UNREACHABLE], why: str) -> Failed:
        """The log entry of a read that failed, and why."""
        return Failed(**self.reached(), status=status, why=why[:WHY_LENGTH])

    def broken(self, faults: Sequence[Fault], why: str) -> Failed:
        """The log entry of a read that broke its recipe: its faults, and why in words."""
        return Failed(**self.reached(), status=Status.LAYOUT_BROKEN, why=why[:WHY_LENGTH], faults=tuple(faults))

    def lost(self, e: LookupError | ValueError, missing: Fault) -> Failed:
        """The log entry of a read that found no address or tickets where its recipe looks (missing), or whose recipe
        builds an address it may not read."""
        at = isinstance(e, ElsewhereError)
        fault = AddressElsewhere(fault=LayoutFault.ADDRESS_ELSEWHERE, url=e.url[:WHY_LENGTH]) if at else missing
        return self.broken((fault,), why(e))

    def reached(self) -> FailedAt:
        return FailedAt(at=self.at, page=self.page, recipe=self.recipe, url=self.url, http=self.http)

    def read(self, url: str, rows: Sequence[Row], closed: str | None = None) -> Read:
        """The log entry of a read of these rows at this address: empty when there are none, closed when there are
        none and the page says its sales are closed in these words (closed), which it quotes."""
        said: dict[str, object] = (
            {'status': Status.CLOSED, 'notice': closed[:WHY_LENGTH]} if closed and not rows else {}
        )
        return Read.model_validate(
            {
                'at': self.at,
                'page': self.page,
                'recipe': self.recipe,
                'url': url,
                'http': self.http,
                'status': Status.READ if rows else Status.EMPTY,
                'rows': tuple(rows),
            }
            | said
        )


def attempt(
    page: str, site: Site, source: Source, *, visible: bool | None = None, at: dt.datetime | None = None
) -> LogEntry | Declined:
    """One read of a ticket page by its site's recipe, from the source (the web, or a snapshot of it), as its log
    entry, made at at (now, by default); or, when no read can be made here at all (no browser would start), why,
    which is no entry of the festival's log."""
    from pipeline.read_page import NoBrowserError

    started = Attempt(at or now(), page, site.version)
    recipe = site.recipe
    try:
        if isinstance(recipe, ApiRecipe):
            return api_attempt(started, recipe, source)
        return page_attempt(started, recipe, source, visible=visible)
    except re.PatternError as e:
        return started.broken(
            (SelectorError(fault=LayoutFault.SELECTOR_ERROR),), f'a pattern of the recipe is none: {e.pattern!r}: {e}'
        )
    except NoBrowserError as e:
        return Declined(CallCause.STRUCTURAL, f'no browser would start: {why(e)}')


def api_attempt(started: Attempt, recipe: ApiRecipe, source: Source) -> LogEntry:
    """A read of a site's API: its tickets, or why it failed."""
    from pipeline.read_page import UnreachableError

    try:
        status, url, raw, text = api_rows(started.page, recipe, source)
    except ClosedError as e:
        return replace(started, http=e.http).read(started.page, (), e.notice)
    except (LookupError, ValueError) as e:  # no event id, no ticket list, or no JSON
        return started.lost(e, NoTickets(fault=LayoutFault.NO_TICKETS))
    except UnreachableError as e:  # no HTTP answer to judge, or an error
        return started.failed(Status.UNREACHABLE, why(e))
    return judged(replace(started, url=url, http=status), url, raw, recipe, text)


def page_attempt(started: Attempt, recipe: PageRecipe, source: Source, *, visible: bool | None) -> LogEntry:
    """A read of a ticket page in a browser: its tickets, or why it failed."""
    from pipeline.read_page import RecipeError, UnreachableError

    try:
        url = widget(started.page, recipe, source)
    except ClosedError as e:
        return replace(started, http=e.http).read(started.page, (), e.notice)
    except LookupError as e:
        return started.lost(e, NoWidget(fault=LayoutFault.NO_WIDGET))
    except UnreachableError as e:
        return started.failed(Status.UNREACHABLE, why(e))
    reached = replace(started, url=url)
    try:
        status, title, raw, text = source.rows(url, recipe, visible=visible)
    except RecipeError as e:
        return reached.broken(
            (SelectorError(fault=LayoutFault.SELECTOR_ERROR),), f'the recipe fails on the page: {why(e)}'
        )
    except UnreachableError as e:
        return reached.failed(Status.UNREACHABLE, why(e))
    return judged(replace(reached, http=status), title, raw, recipe, text)


def judged(
    reached: Attempt, title: str, raw: Sequence[Raw], recipe: PageRecipe | ApiRecipe, text: str = ''
) -> LogEntry:
    """The log entry for a read that got an answer: closed (no rows, and the page's text says its sales are closed),
    refused (an HTTP error, and no rows), layout_broken, read with its rows, or empty when it has none and the site
    lists its tickets (an API's list) or hides the sold-out ones (a recipe with no sold_out field), so that no rows may
    be all it sells. text is the page's text, which its recipe's closed pattern is matched on when it shows no rows."""
    url = reached.url or reached.page
    if not raw and (said := said_closed(text, recipe)):
        return reached.read(url, (), said)
    # a browser check answers 4xx, then shows the page once it has passed, so the status alone decides nothing
    if not raw and reached.http and reached.http >= HTTP_ERROR:
        return reached.failed(Status.REFUSED, f'HTTP {reached.http} ({title})')
    listed = isinstance(recipe, ApiRecipe) or recipe.fields.sold_out is None
    on = host(reached.page)
    settled = recipe.settled(on)
    got: list[Row] = []
    bad: list[str] = []
    faults: list[Fault] = []
    for i, r in enumerate(raw):
        row = parsed(r, settled)
        name = str(row['name']) if row['name'] else None
        unsettled: list[tuple[Literal['currency', 'alt_currency'], str]] = [
            (k, shown)
            for k in ('currency', 'alt_currency')
            if (shown := ' '.join((r[k] or '').split())) and row[k] is None
        ]
        wordy: list[tuple[Literal['fee', 'alt_amount'], str]] = [
            (k, shown)
            for k in ('fee', 'alt_amount')
            if (shown := ' '.join((r[k] or '').split())) and number(shown) is None
        ]
        if wordy:
            bad += [f'row {i} ({row["name"] or row["key"]}): {k} {shown!r} is no number' for k, shown in wordy]
            faults += [
                NotANumber(fault=LayoutFault.NOT_A_NUMBER, row=i, name=name, field=k, shown=shown) for k, shown in wordy
            ]
        if unsettled:
            bad += [
                f'row {i} ({row["name"] or row["key"]}): {k} {shown!r} names {", ".join(currencies.meanings(shown))}: '
                f'the recipe settles none for {on} (symbols)'
                for k, shown in unsettled
            ]
            faults += [
                SymbolUnsettled(fault=LayoutFault.SYMBOL_UNSETTLED, row=i, name=name, field=k, shown=shown)
                for k, shown in unsettled
            ]
        if wordy or unsettled:
            continue
        try:
            got.append(Row.model_validate(row))
        except ValidationError as e:
            bad += errors(e, f'row {i} ({row["name"] or row["key"]})')
            faults.append(RowRefused(fault=LayoutFault.ROW_REFUSED, row=i, name=name, fields=refused_fields(e)))
    keys = [r.key for r in got]
    twice = sorted({k for k in keys if keys.count(k) > 1})
    bad += [f'two rows with key {k}' for k in twice]
    faults += [DuplicateKey(fault=LayoutFault.DUPLICATE_KEY, key=k) for k in twice]
    if bad or not (got or listed):
        return reached.broken(faults or [NoRows(fault=LayoutFault.NO_ROWS)], '; '.join(bad or ['no ticket rows']))
    return reached.read(url, got)


def told(fault: Fault) -> str:
    """A fault in a line: its state, and where it is, or what its state's criterion says."""
    match fault:
        case RowRefused():
            return f'{fault.fault}: row {fault.row} ({fault.name}): {", ".join(fault.fields) or "the row as a whole"}'
        case SymbolUnsettled() | NotANumber():
            return f'{fault.fault}: row {fault.row} ({fault.name}): {fault.field} {fault.shown!r}'
        case DuplicateKey():
            return f'{fault.fault}: {fault.key}'
        case AddressElsewhere():
            return f'{fault.fault}: {fault.url}'
        case _:
            return f'{fault.fault}: {states.state("layout_fault", fault.fault).criterion}'


def refused_fields(error: ValidationError) -> tuple[RowField, ...]:
    """The fields of a row its record refuses, in order, once each; none when it refuses the row as a whole."""
    named = [loc[0] for e in error.errors() if (loc := e['loc']) and loc[0] in ROW_FIELDS]
    return tuple(dict.fromkeys(cast('list[RowField]', named)))


def snapshotted(
    event_id: int, page: str, site: Site, browsers: 'Browsers', *, visible: bool | None = None
) -> tuple[LogEntry | Declined, Path | None]:
    """A read of the festival's page from the web, as attempt() makes it, and where its snapshot is kept when it
    broke its recipe (a layout_broken read); None when it did not. What it fetched stays in the festival's folder of the
    browsers' pages_in, when they have one."""
    with recording(browsers, browsers.pages_in and browsers.pages_in / str(event_id)) as live:
        entry = attempt(page, site, live, visible=visible)
        if isinstance(entry, Declined) or entry.status != Status.LAYOUT_BROKEN:
            return entry, None
        return entry, live.kept(event_id, entry)
