"""How often code alone could write a ticket site's recipe: a measurement, which changes no read, recipe or price.

    mise run derive -- show             # what the measures say, by site
    mise run derive -- measure FOLDER   # the monthly Action, from the pages its reads left (tickets run --pages-in)

A site's recipe says where a page's tickets are. When a page breaks it, two models state the tickets the page shows and
a third drafts another. This asks how often the draft could be code's: from each page read well, code derives a recipe
(pipeline/derive.js) from what a statement of it would say (records.StatedTicket: each ticket's name, price, fee, what a
buyer pays, the words that say it is sold out), and is told nothing of the recipe that read it. That recipe then reads
the page, and the site's other pages of the run, as any recipe does (rows.js, tickets_reading.judged): it is right when
it gives the same tickets as the read logged. One page lets many selectors pass, so whether it is right of the others
says the most. It is derived twice: with the ids an earlier read gave the same tickets, as a repair has them, and with
none, as for a new site.

It runs once the reads are logged and their browsers closed, on copies: the HTML of each page as its read saw it, with
the styles and pictures its archive holds, no script run, in a browser that reaches nothing (read_page.OFFLINE). So it
can neither change nor lose a read, and asks nothing of a site. The site's own recipe reads the copy first: where that
does not give the tickets logged, the copy can tell nothing (copy_differs). Each page's work is a process of its own,
for PAGE_S at most, and all of it RUN_S (pipeline/bounded.py): what hangs or fails is an outcome (the derived states),
one row a page in tickets/derived.csv (records.DerivedRow).

What it cannot tell: whether two models would state the tickets as the read logged them, whether ids would be the same
on a later read, and anything of a price's words, which no comparison holds (differs). A price in a second currency is
not derived."""

import argparse
import collections
import contextlib
import os
import re
import sys
import time
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple, cast

from pydantic import TypeAdapter

from pipeline import bounded, currencies, states
from pipeline.calls import why
from pipeline.enums import Derived
from pipeline.read_page import Archive, Browsers, rows_in
from pipeline.records import (
    ApiRecipe,
    DerivedRow,
    DuplicateKey,
    Failed,
    Json,
    LogEntry,
    NotANumber,
    PageRecipe,
    Read,
    Row,
    RowField,
    RowRefused,
    SymbolUnsettled,
    dumped_recipe,
    recipe_version,
)
from pipeline.tickets_monthly import SUMMARY, literal
from pipeline.tickets_reading import WHOLE, Attempt, judged
from pipeline.tickets_replay import named
from pipeline.tickets_statement import called
from pipeline.tickets_store import log, sites

if TYPE_CHECKING:
    from patchright.sync_api import Page

PAGE_S = 60  # s: the time a page's work may take, twice: deriving from it, then reading it by the others' recipes
RUN_S = 10 * 60  # s: the time a run's may take in all: less than its step's (.github/workflows/events.yml)
SOLD_OUT = re.compile(
    r'(?i)sold[ -]?out|out of stock|agotad[oa]s?|esgotad[oa]s?|esaurit[oiae]|épuisée?s?|complet\b|ausverkauft'
    r'|uitverkocht|utsolgt|udsolgt|slutsåld?t?|wyprzedan[eay]|vyprodáno'
)  # the words a page says it in, which a statement would copy
DERIVE_JS = (Path(__file__).parent / 'derive.js').read_text(encoding='utf-8').split('export default ', 1)[1]
FOUND: TypeAdapter[dict[str, Json]] = TypeAdapter(dict[str, Json])  # what derive.js gives (derive.d.ts)
MARKS: list[Json] = [m for m, _ in currencies.MARKERS if len(m) > 1 or not m.isalpha()]  # not 60e's
RIGHT = (Derived.SAME, Derived.OTHER_ID)
type Fields = tuple[RowField, ...]
MISSING: TypeAdapter[Fields] = TypeAdapter(Fields)
type Match = Literal['right', 'but_sold_out', 'wrong']  # how a recipe read another page


# ---- one page


@dataclass(frozen=True)
class Left:
    """A festival's page as a run left it: its folder, its read as logged, the ids an earlier read gave its tickets, by
    name, and the site's own recipe, as its file holds it."""

    event_id: int
    folder: Path
    read: Read
    ids: dict[str, str]
    recipe: str


class Own(NamedTuple):
    """What came of deriving a recipe from a page: how it reads that page, the fields it misses, the same with no id
    known, and the recipe, when it reads the page's tickets."""

    outcome: Derived
    fields: Fields = ()
    no_ids: Derived | None = None
    recipe: str | None = None


@contextlib.contextmanager
def copied(left: Left, browsers: Browsers) -> Generator['Page']:
    """The copy of a page, open in a browser that reaches nothing: its HTML as the read saw it, whose scripts the
    policy it is served under refuses, and what its archive holds of the rest."""
    kept = Archive(left.folder, replay=True)
    context = browsers.get(visible=False, offline=True).new_context(locale='en-GB', service_workers='block')
    try:
        context.route_from_har(kept.har, not_found='abort')
        page = context.new_page()
        page.route(
            lambda url: url == left.read.url,
            lambda route: route.fulfill(
                body=kept.html.read_text(encoding='utf-8'),
                headers={'content-type': 'text/html; charset=utf-8', 'content-security-policy': "script-src 'none'"},
            ),
        )
        _ = page.goto(left.read.url, wait_until='load', timeout=20_000)
        yield page
    finally:
        context.close()


def read_by(page: 'Page', recipe: PageRecipe, left: Left) -> tuple[LogEntry, list[str]]:
    """What a recipe reads on the copy, as a read of it would be logged, and each row's whole text."""
    raw = rows_in(page, recipe)
    r = left.read
    return judged(Attempt(r.at, r.page, recipe_version(recipe), r.url, r.http), '', raw, recipe), [
        x[WHOLE] or '' for x in raw
    ]


def differs(entry: LogEntry, read: Read) -> Fields | None:
    """The fields in which what a recipe read is not the tickets logged, none when it is; None when it did not find
    their rows. A name in another case is the same one, and a price's words are not compared: its amount, fee and
    currency are."""
    if isinstance(entry, Failed):
        return tuple(dict.fromkeys(f for fault in entry.faults for f in faulty(fault))) or None
    if len(entry.rows) != len(read.rows):
        return None
    pairs = [(meaning(a), meaning(b)) for a, b in zip(entry.rows, read.rows, strict=True)]
    return tuple(f for f in meaning(read.rows[0]) if any(a[f] != b[f] for a, b in pairs))


def faulty(fault: object) -> Fields:
    match fault:
        case RowRefused(fields=fields):
            return fields
        case SymbolUnsettled(field=name) | NotANumber(field=name):
            return (name,)
        case DuplicateKey():
            return ('key',)
        case _:
            return ()


def meaning(row: Row) -> dict[RowField, object]:
    return {
        'key': row.key,
        'name': called(row.name),
        'amount': row.amount,
        'currency': row.currency,
        'fee': row.fee,
        'alt_amount': row.alt_amount,
        'alt_currency': row.alt_currency,
        'sold_out': row.sold_out,
    }


def stated(row: Row, text: str, key: str | None) -> Json:
    """A ticket as derive.js is told of it (derive.d.ts, Known): what a statement of its page would say. One sold out
    whose row does not say so in words is sold out, and no more is said."""
    words = m[0] if (m := SOLD_OUT.search(text)) else True
    return {
        'name': row.name,
        'base': round(row.amount - (row.fee or 0), 2),
        'fee': row.fee,
        'marks': [m for m in currencies.markers(row.currency) if m == row.currency or m in MARKS],
        'sold_out': words if row.sold_out else False,
        'second': row.alt_amount is not None,
        'key': key,
    }


def derived(page: 'Page', site: PageRecipe, left: Left, texts: Sequence[str], ids: dict[str, str]) -> Own:
    """A recipe derived from the tickets a page is known to show, and how it reads that page."""
    once = ids_of(left.read)  # an id known for a name is one ticket's, not both of two so called
    told: list[Json] = [
        stated(row, text, ids.get(name) if (name := called(row.name)) in once else None)
        for row, text in zip(left.read.rows, texts, strict=True)
    ]
    got = FOUND.validate_python(cast('object', page.evaluate(DERIVE_JS, {'tickets': told, 'marks': MARKS})))
    if got['found'] != 'row':
        return Own(Derived(str(got['found'])))
    if got['missing']:
        return Own(Derived.FIELD_MISSING, MISSING.validate_python(got['missing']))
    fields = FOUND.validate_python(got['fields'])
    recipe = PageRecipe.model_validate(
        site.model_dump(by_alias=True)
        | {'row': got['row'], 'fields': dict.fromkeys(type(site.fields).model_fields) | fields}
    )
    wrong = differs(read_by(page, recipe, left)[0], left.read)
    if wrong is None:
        return Own(Derived.NO_ROWS)
    if set(wrong) - {'key'}:
        return Own(Derived.FIELD_MISSING, wrong)
    return Own(Derived.OTHER_ID if wrong else Derived.SAME, (), None, dumped_recipe(recipe))


def own(left: Left) -> Own:
    """What comes of deriving a recipe from a page: with the ids known, then with none."""
    site = named(left.recipe).recipe
    if isinstance(site, ApiRecipe):
        return Own(Derived.NO_BROWSER)
    with Browsers() as browsers, copied(left, browsers) as page:
        entry, texts = read_by(page, site, left)
        if differs(entry, left.read) != ():
            return Own(Derived.COPY_DIFFERS)
        made = derived(page, site, left, texts, left.ids)
        return made._replace(no_ids=derived(page, site, left, texts, {}).outcome)


def matches(left: Left, recipes: Sequence[tuple[Derived, str]]) -> list[Match]:
    """How recipes derived from other pages of the site read this one, each with how it read its own page: one that
    takes the ids from another place there may here."""
    out: list[Match] = []
    with Browsers() as browsers, copied(left, browsers) as page:
        for outcome, text in recipes:
            recipe = named(text).recipe
            wrong = differs(read_by(page, recipe, left)[0], left.read) if isinstance(recipe, PageRecipe) else None
            left_out = None if wrong is None else set(wrong) - ({'key'} if outcome == Derived.OTHER_ID else set[str]())
            out.append(
                'wrong' if left_out is None or left_out - {'sold_out'} else 'but_sold_out' if left_out else 'right'
            )
    return out


# ---- a run's


@dataclass
class Clock:
    """What time is left of a run's, for a page's work in a process of its own."""

    started: float = field(default_factory=time.monotonic)

    def run[*Ts, R](self, event_id: int, fn: Callable[[*Ts], R], *args: *Ts) -> R | Derived:
        """What fn gives, or out_of_time or failed, said in the log."""
        seconds = min(PAGE_S, int(RUN_S - (time.monotonic() - self.started)))
        try:
            if seconds > 0:
                return bounded.run(fn, *args, seconds=seconds)
        except TimeoutError as e:
            print(f'{event_id}: {why(e)}', file=sys.stderr)
        except (RuntimeError, OSError) as e:  # its own error is on stderr
            print(f'{event_id}: {why(e)}', file=sys.stderr)
            return Derived.FAILED
        return Derived.OUT_OF_TIME


def left_in(folder: Path) -> list[Left]:
    """The pages a run left in the folder whose read gave tickets, by their festival's log."""
    known = {s.version: s.recipe for s in sites().values()}
    out: list[Left] = []
    for path in sorted(folder.iterdir(), key=lambda p: int(p.name)):
        *before, last = log(int(path.name)) or [None]
        if not isinstance(last, Read) or not last.rows or (recipe := known.get(last.recipe)) is None:
            continue
        if isinstance(recipe, PageRecipe) and not Archive(path).html.exists():
            continue  # no browser would start: the log's last read is an earlier run's
        earlier = next((e for e in reversed(before) if isinstance(e, Read) and e.rows and e.page == last.page), None)
        out.append(Left(int(path.name), path, last, ids_of(earlier), dumped_recipe(recipe)))
    return out


def ids_of(read: Read | None) -> dict[str, str]:
    """The ids a read gave its tickets, by the names that are one ticket's."""
    rows = read.rows if read else ()
    times = collections.Counter(called(r.name) for r in rows)
    return {n: r.key for r in rows if times[n := called(r.name)] == 1}


def site_of(left: Left) -> str:
    return left.read.recipe.partition('@')[0]


def measure(folder: Path) -> list[DerivedRow]:
    """Measure the pages a run left in the folder, site by site, each site's rows added to the file as it is done."""
    clock = Clock()
    by_site: collections.defaultdict[str, list[Left]] = collections.defaultdict(list)
    for left in left_in(folder):
        by_site[site_of(left)].append(left)
    out: list[DerivedRow] = []
    for pages in sorted(by_site.values(), key=len):  # the site with the most last, as it takes the longest
        rows = measured(pages, clock)
        for row in rows:
            row.append()
        out += rows
    return out


def measured(pages: Sequence[Left], clock: Clock) -> list[DerivedRow]:
    """A site's pages: a recipe derived from each, then each page read by the others' recipes."""
    made: dict[int, Own] = {}
    for p in pages:
        got = clock.run(p.event_id, own, p)
        made[p.event_id] = Own(got) if isinstance(got, Derived) else got
    recipes = {i: (o.outcome, o.recipe) for i, o in made.items() if o.recipe is not None}
    read: dict[int, list[Match]] = {i: [] for i in made}
    for p in pages:
        others = {i: r for i, r in recipes.items() if i != p.event_id}
        if not others or made[p.event_id].outcome in {Derived.COPY_DIFFERS, Derived.OUT_OF_TIME, Derived.FAILED}:
            continue
        got = clock.run(p.event_id, matches, p, tuple(others.values()))
        for i, m in zip(others, () if isinstance(got, Derived) else got, strict=False):
            read[i].append(m)
    return [
        DerivedRow(
            site=site_of(p),
            event_id=p.event_id,
            date=p.read.at.date(),
            recipe=p.read.recipe,
            tickets=len(p.read.rows),
            outcome=o.outcome,
            fields=o.fields,
            no_ids=o.no_ids,
            others=len(m),
            right=m.count('right'),
            but_sold_out=m.count('but_sold_out'),
        )
        for p in pages
        for o, m in [(made[p.event_id], read[p.event_id])]
    ]


# ---- what the admin reads


def counted(n: int, what: str) -> str:
    return f'{n} {what}{"" if n == 1 else "s"}'


def verdict(rows: Sequence[DerivedRow]) -> str:
    """What the measures of a site say, in the words its line begins with."""
    if all(r.outcome == Derived.NO_BROWSER for r in rows):
        return 'Not measured, as the tickets come from an API'
    good = [r for r in rows if r.outcome in RIGHT]
    if not good:
        return 'No, no page gave a recipe'
    tried = [r for r in good if r.others]
    if not tried:
        return 'Perhaps, a page gave a recipe, with no other page to try it on'
    if any(r.right == r.others for r in tried):
        return 'Yes, a recipe from one page reads every other'
    if any(r.right + r.but_sold_out == r.others for r in tried):
        return 'Nearly, a recipe from one page reads every other but for which tickets are sold out'
    return 'In part, no recipe from one page reads every other'


def told(site: str, rows: Sequence[DerivedRow]) -> list[str]:
    """A site's measures in a few lines."""
    good = [r for r in rows if r.outcome in RIGHT]
    out = [f'{site}: {counted(len(rows), "page")}; from {len(good)} code wrote a recipe that reads that page right']
    if tried := [r for r in good if r.others]:
        n, right, but = (sum(x) for x in zip(*((r.others, r.right, r.but_sold_out) for r in tried), strict=True))
        best = max(tried, key=lambda r: (r.right / r.others, r.others))
        out.append(
            f'    tried on the other pages: right {right} times of {n}'
            + (f', and {but} more but for which tickets are sold out' if but else '')
            + f'; the best was right on {best.right} of {best.others}'
        )
    for outcome, n in collections.Counter(r.outcome for r in rows if r.outcome not in RIGHT).most_common():
        fields = collections.Counter(f for r in rows if r.outcome == outcome for f in r.fields).most_common()
        which = f' ({", ".join(f"{f} {k}" for f, k in fields)})' if fields else ''
        out.append(f'    {counted(n, "page")}: {states.state("derived", outcome).criterion}{which}')
    if none := [r for r in rows if r.no_ids is not None]:
        same, other = (sum(r.no_ids == o for r in none) for o in RIGHT)
        out.append(f'    with no id known beforehand: right on {same + other} of {len(none)}, {other} by other ids')
    return out


def shown(rows: Sequence[DerivedRow]) -> str:
    """What the measures say, by site: each festival's latest."""
    latest = {(r.site, r.event_id): r for r in sorted(rows, key=lambda r: r.date)}
    if not latest:
        return 'no page is measured yet: the monthly run measures those it reads'
    by_site: collections.defaultdict[str, list[DerivedRow]] = collections.defaultdict(list)
    for r in latest.values():
        by_site[r.site].append(r)
    order = sorted(by_site.items(), key=lambda s: (-len(s[1]), s[0]))
    verdicts: collections.defaultdict[str, list[str]] = collections.defaultdict(list)
    for site, its in order:
        verdicts[verdict(its)].append(site)
    days = sorted(r.date for r in latest.values())
    return '\n'.join(
        [
            f"Could code alone write a ticket site's recipe? Each festival's latest measure, {days[0]} to {days[-1]}.",
            '',
            *(f'{v} ({counted(len(names), "site")}): {", ".join(names)}' for v, names in verdicts.items()),
            '',
            *(x for site, its in order if any(r.outcome != Derived.NO_BROWSER for r in its) for x in told(site, its)),
        ]
    )


class Args(argparse.Namespace):
    cmd: str = ''
    folder: Path = Path()


def main() -> None:
    ap = argparse.ArgumentParser(description="How often code alone could write a ticket site's recipe.")
    sub = ap.add_subparsers(dest='cmd', required=True)
    _ = sub.add_parser('show', help='what the measures say, by site')
    m = sub.add_parser('measure', help='measure the pages a run left in a folder, then show')
    _ = m.add_argument('folder', type=Path, help='where tickets run --pages-in left them')
    a = ap.parse_args(namespace=Args())
    if a.cmd == 'measure':
        for r in measure(a.folder) if a.folder.exists() else ():
            print(f'{r.event_id}: {r.outcome}{f" ({', '.join(r.fields)})" if r.fields else ""}')
    text = shown(DerivedRow.read() if DerivedRow.path().exists() else [])
    print(text)
    if a.cmd == 'measure' and (path := os.environ.get(SUMMARY)):
        with Path(path).open('a', encoding='utf-8') as f:
            _ = f.write(f"## Could code alone write a ticket site's recipe?\n\n{literal(text)}")


if __name__ == '__main__':
    main()
