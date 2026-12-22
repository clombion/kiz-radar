"""Reading a ticket page by its site's recipe (pipeline/tickets.py): an API's JSON with plain requests, or a page in a
browser (pipeline/read_page.py); each attempt as its log entry. A page that shows no ticket rows and says, in words its
recipe's closed pattern matches, that its sales are closed or suspended is a closed read, not a broken recipe: the site
may take down a page's shop when its organiser closes it."""

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from html import unescape
from typing import TYPE_CHECKING, Literal

from pydantic import TypeAdapter, ValidationError

from pipeline import currencies
from pipeline.calls import Declined, why
from pipeline.enums import CallCause, Status
from pipeline.records import (
    JSON,
    ApiRecipe,
    Embedded,
    Failed,
    FromJson,
    FromPage,
    FromText,
    Json,
    LogEntry,
    PageRecipe,
    Read,
    Row,
    errors,
    now,
)
from pipeline.tickets_store import Site, host

if TYPE_CHECKING:
    from pipeline.read_page import Browsers

WHY_LENGTH = 300  # a failed read's why is cut to this many characters
HTTP_ERROR = 400  # an HTTP status from this one up is an error
FREE = re.compile(r'(?i)\s*(free|gratuit|gratis|gratuito|kostenlos)\s*')
LIST: TypeAdapter[list[Json]] = TypeAdapter(list[Json])  # an API's list of tickets
type Raw = Mapping[str, str | None]  # a ticket as read_page.rows() reads it: each recipe field's text, or None
HIDDEN = re.compile(r'(?is)<(script|style|template)\b.*?</\1\s*>|<!--.*?-->')
TAG = re.compile(r'<[^>]+>')


class ClosedError(Exception):
    """The page has no ticket widget, and says its sales are closed: the words that say so, and its HTTP status."""

    def __init__(self, notice: str, http: int) -> None:
        super().__init__(notice)
        self.notice, self.http = notice, http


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


def widget(url: str, recipe: PageRecipe) -> str:
    """The address that shows the tickets: the page's own, or the one its recipe's widget builds from a pattern found
    in the page's address or in its HTML ({0} the match, {1}… its groups, {host} the page's host). ClosedError when
    its HTML has none and says its sales are closed."""
    w = recipe.widget
    if not w:
        return url
    if w.in_ == 'address':
        m = re.search(w.pattern, url)
        return fill(w.address, m, url) if m else url
    if re.match(w.pattern, url):  # already the address the widget points to
        return url
    from curl_cffi import requests

    response = requests.get(url, impersonate='chrome', timeout=60)
    m = re.search(w.pattern, response.text)
    if not m and (said := said_closed(html_text(response.text), recipe)):
        raise ClosedError(said, response.status_code)
    response.raise_for_status()
    if m:
        return fill(w.address, m, url)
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


def api_rows(page: str, recipe: ApiRecipe) -> tuple[int, str, list[dict[str, str | None]], str]:
    """(HTTP status, the address read, the tickets as read_page.rows() gives rows, the festival's page's text) for a
    site whose tickets come as JSON: each ticket of its API's list (the event's id from the page, then the API), or of
    the list its page embeds. ClosedError when the page has neither and says its sales are closed."""
    from curl_cffi import requests

    html = requests.get(page, impersonate='chrome', timeout=60)
    pattern = recipe.api.json_ if isinstance(recipe.api, Embedded) else recipe.api.id
    if not (m := re.search(pattern, html.text)) and (said := said_closed(html_text(html.text), recipe)):
        raise ClosedError(said, html.status_code)
    html.raise_for_status()
    if isinstance(recipe.api, Embedded):
        if not m:
            raise LookupError(f'no tickets in JSON on {page}')
        status, url, text = html.status_code, page, unescape(m[1])
    else:
        if not m:
            raise LookupError(f'no event id on {page}')
        url = recipe.api.url.replace('{id}', m[1])
        response = requests.get(url, impersonate='chrome', timeout=60)
        if response.status_code >= HTTP_ERROR:
            return response.status_code, url, [], ''
        status, text = response.status_code, response.text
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

    def failed(self, status: Literal[Status.REFUSED, Status.UNREACHABLE, Status.LAYOUT_BROKEN], why: str) -> Failed:
        """The log entry of a read that failed, and why."""
        return Failed(
            at=self.at,
            page=self.page,
            recipe=self.recipe,
            url=self.url,
            http=self.http,
            status=status,
            why=why[:WHY_LENGTH],
        )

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


def attempt(page: str, site: Site, browsers: 'Browsers', *, visible: bool | None = None) -> LogEntry | Declined:
    """One read of a ticket page, as its log entry, in the run's browsers; or, when no read can be made here at all
    (no browser would start), why, which is no entry of the festival's log."""
    from pipeline.read_page import NoBrowserError

    started = Attempt(now(), page, site.version)
    recipe = site.recipe
    if isinstance(recipe, ApiRecipe):
        return api_attempt(started, recipe)
    try:
        return page_attempt(started, recipe, browsers, visible=visible)
    except NoBrowserError as e:
        return Declined(CallCause.STRUCTURAL, f'no browser would start: {why(e)}')


def api_attempt(started: Attempt, recipe: ApiRecipe) -> LogEntry:
    """A read of a site's API: its tickets, or why it failed."""
    from curl_cffi.requests.exceptions import RequestException

    try:
        status, url, raw, text = api_rows(started.page, recipe)
    except ClosedError as e:
        return replace(started, http=e.http).read(started.page, (), e.notice)
    except (LookupError, ValueError) as e:  # no event id, no ticket list, or no JSON
        return started.failed(Status.LAYOUT_BROKEN, why(e))
    except RequestException as e:  # the request failed: no HTTP answer to judge
        return started.failed(Status.UNREACHABLE, why(e))
    return judged(replace(started, url=url, http=status), url, raw, recipe, text)


def page_attempt(started: Attempt, recipe: PageRecipe, browsers: 'Browsers', *, visible: bool | None) -> LogEntry:
    """A read of a ticket page in a browser: its tickets, or why it failed."""
    from curl_cffi.requests.exceptions import RequestException

    from pipeline.read_page import RecipeError, UnreachableError, rows

    try:
        url = widget(started.page, recipe)
    except ClosedError as e:
        return replace(started, http=e.http).read(started.page, (), e.notice)
    except LookupError as e:
        return started.failed(Status.LAYOUT_BROKEN, why(e))
    except RequestException as e:
        return started.failed(Status.UNREACHABLE, why(e))
    reached = replace(started, url=url)
    try:
        status, title, raw, text = rows(url, recipe, browsers, visible=visible)
    except RecipeError as e:
        return reached.failed(Status.LAYOUT_BROKEN, f'the recipe fails on the page: {why(e)}')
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
    for i, r in enumerate(raw):
        row = parsed(r, settled)
        unsettled = [
            f'{k} {shown!r} names {", ".join(currencies.meanings(shown))}: the recipe settles none for {on} (symbols)'
            for k in ('currency', 'alt_currency')
            if (shown := ' '.join((r[k] or '').split())) and row[k] is None
        ]
        if unsettled:
            bad += [f'row {i} ({row["name"] or row["key"]}): {u}' for u in unsettled]
            continue
        try:
            got.append(Row.model_validate(row))
        except ValidationError as e:
            bad += errors(e, f'row {i} ({row["name"] or row["key"]})')
    keys = [r.key for r in got]
    bad += [f'two rows with key {k}' for k in sorted({k for k in keys if keys.count(k) > 1})]
    if bad or not (got or listed):
        return reached.failed(Status.LAYOUT_BROKEN, '; '.join(bad or ['no ticket rows']))
    return reached.read(url, got)
