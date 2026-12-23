"""The part of a festival's ticket page that a recipe's draft is made from (pipeline/tickets_repair.py): found by code
in the page's rendered HTML, by the names and prices the page is stated to show (pipeline/tickets_statement.py), so that
whoever drafts gets the tickets' own elements and not the page.

part() gives the smallest element that holds every ticket stated, all of them when a page holds the same tickets twice
(once for a narrow screen, say), and the opening tags of those around it; when that is longer than MOST_PART, each
ticket's own element, as many as fit, and how many do not. It is written again from what was parsed: without scripts,
styles, comments and style attributes, an svg empty, a long attribute cut, its whitespace collapsed. None when no
element holds them all, or not one ticket fits: then there is nothing to draft from, and nobody is asked to.

What a recipe says beside its rows is on no ticket, so it comes along, each a list that ends at a most: the page's
buttons and the like outside that part (Page.controls: the recipe's open), the addresses the festival's page gives on
the site's hosts (addresses: its widget), and what the page's scripts say around a ticket's name or its key (scripts: a
field read on the whole page). A sold-out mark is on the ticket, whose element is there; a closed page's words are its
statement's."""

import html
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from itertools import islice
from typing import NamedTuple, override

from pipeline.records import StatedTicket
from pipeline.tickets_statement import JOIN

MOST_PART = 30_000  # characters of a page's part, about 10,000 tokens
MOST_INSIDE = 20  # the opening tags around it, the innermost ones
MOST_ATTR = 200  # characters of an attribute: a class list or an address, not a picture
MOST_CONTROLS, MOST_CONTROL = 15, 300  # the controls, and the characters of each
MOST_ADDRESSES, MOST_ADDRESS = 25, 200
MOST_SCRIPTS, AROUND = 3, 400  # the places in scripts, and the characters on each side of the name
VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'})
UNSHOWN = frozenset({'script', 'style', 'template', 'noscript'})  # what a page does not show
CONTROLS = frozenset({'button', 'summary'})
OPENS = frozenset({'aria-expanded', 'aria-controls', 'data-toggle', 'data-bs-toggle'})  # what marks one that is neither


def squeezed(text: str) -> str:
    """A text to look for or in: without whitespace, which elements part a page's text by as they like, nor case."""
    return ''.join(text.split()).casefold()


@dataclass(eq=False)
class Element:
    """An element of a page: its tag and attributes, what it holds in order, and where its text is in the page's,
    squeezed (Page.text)."""

    tag: str
    attrs: Sequence[tuple[str, str | None]]
    parent: 'Element | None'
    start: int = 0
    end: int = 0
    children: 'list[Element | str]' = field(default_factory=list)

    def around(self) -> 'Iterator[Element]':
        """The elements around it, the innermost first."""
        at = self.parent
        while at is not None and at.tag:
            yield at
            at = at.parent

    def opening(self) -> str:
        """Its opening tag, without its style."""
        said = [
            f' {k}' + ('' if v is None else f'="{html.escape(v if len(v) <= MOST_ATTR else v[:MOST_ATTR] + "…")}"')
            for k, v in self.attrs
            if k != 'style'
        ]
        return f'<{self.tag}{"".join(said)}>'

    def written(self) -> str:
        """Its HTML, without what a drafter has no use for."""
        if self.tag in UNSHOWN:
            return ''
        inner = '' if self.tag == 'svg' else ''.join(self.inner())
        return self.opening() + inner + ('' if self.tag in VOID else f'</{self.tag}>')

    def inner(self) -> Iterator[str]:
        for c in self.children:
            yield re.sub(r'\s+', ' ', html.escape(c, quote=False)) if isinstance(c, str) else c.written()


class Page(HTMLParser):
    """A page's HTML as a browser wrote it (its snapshot's page.html), parsed: every element shown, in order, its text
    squeezed, and its scripts."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element('', (), None)
        self.at = self.root
        self.elements: list[Element] = []
        self.scripts: list[str] = []
        self.said: list[str] = []
        self.length = 0
        self.feed(source)
        self.close()
        self.text = ''.join(self.said)
        for e in (self.at, *self.at.around()):
            e.end = self.length

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        e = Element(tag, attrs, self.at, self.length, self.length)
        self.at.children.append(e)
        self.elements.append(e)
        if tag not in VOID:
            self.at = e

    @override
    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    @override
    def handle_endtag(self, tag: str) -> None:
        """Close the element, and any left open in it; an end of none that is open is nothing."""
        closing = next((e for e in (self.at, *self.at.around()) if e.tag == tag), None)
        while closing is not None and self.at is not closing.parent:
            self.at.end = self.length
            self.at = self.at.parent or self.root

    @override
    def handle_data(self, data: str) -> None:
        if self.at.tag == 'script':
            self.scripts.append(data)
        if any(e.tag in UNSHOWN for e in (self.at, *self.at.around())):
            return
        self.at.children.append(data)
        self.said.append(said := squeezed(data))
        self.length += len(said)

    def of(self, e: Element) -> str:
        """An element's text, squeezed."""
        return self.text[e.start : e.end]


class Sought(NamedTuple):
    """A ticket as its page's text is searched for it: each part of its name, and its price, when it has one."""

    words: tuple[str, ...]

    @classmethod
    def of(cls, t: StatedTicket) -> 'Sought':
        price = () if t.price == 'not_shown' else (t.price,)
        return cls(tuple(w for x in (*t.name.split(JOIN), *price) if (w := squeezed(x))))

    def within(self, text: str) -> bool:
        return all(w in text for w in self.words)


def smallest(page: Page, holds: Callable[[str], bool]) -> list[Element]:
    """The elements whose text holds something that none of the elements in them holds, in the page's order."""
    found = [e for e in page.elements if holds(page.of(e))]
    outer = {id(a) for e in found for a in e.around()}
    return [e for e in found if id(e) not in outer]


def all_of(tickets: Sequence[Sought]) -> Callable[[str], bool]:
    """Whether a text holds every ticket: each word as often as tickets say it, one whose name is in another's ("Full
    pass" in "Full pass VIP") included."""
    words = {w for t in tickets for w in t.words}
    least = {w: sum(any(w in x for x in t.words) for t in tickets) for w in words}
    return lambda text: all(text.count(w) >= n for w, n in least.items())


def own(page: Page, t: Sought, others: Sequence[Sought], region: Element) -> Element | None:
    """A ticket's element in a region: the largest around its words that holds no other ticket."""
    for e in smallest(page, t.within):
        if region not in e.around() or any(o.within(page.of(e)) and not set(o.words) <= set(t.words) for o in others):
            continue
        around = [a for a in e.around() if region in a.around()]
        return next((a for a in reversed(around) if not any(o.within(page.of(a)) for o in others)), e)
    return None


class Part(NamedTuple):
    """The part of a page that holds the tickets stated: the opening tags around it, its HTML, and how many of the
    tickets are not in it."""

    inside: tuple[str, ...]
    html: str
    left_out: int
    elements: tuple[Element, ...]


def part(page: Page, tickets: Sequence[StatedTicket]) -> Part | None:
    """The part of the page that holds these tickets; None when no element holds them all, or none of their own
    fits."""
    sought = [Sought.of(t) for t in tickets]
    regions = smallest(page, all_of(sought))
    if not regions:
        return None
    inside = tuple(reversed([e.opening() for e in islice(regions[0].around(), MOST_INSIDE)]))
    whole = [e.written() for e in regions]
    if sum(map(len, whole)) <= MOST_PART:
        return Part(inside, '\n'.join(whole), 0, tuple(regions))
    if len(whole[0]) <= MOST_PART:
        return Part(inside, whole[0], 0, (regions[0],))
    shown: list[Element] = []
    room = MOST_PART
    for i, t in enumerate(sought):
        e = own(page, t, [o for j, o in enumerate(sought) if j != i], regions[0])
        if e is None or e in shown or (size := len(e.written())) > room:
            continue
        shown.append(e)
        room -= size
    if not shown:
        return None
    return Part(
        (*inside, regions[0].opening()), '\n'.join(e.written() for e in shown), len(sought) - len(shown), tuple(shown)
    )


def at_most[T](found: Iterable[T], most: int) -> tuple[T, ...]:
    """The first of these, each once."""
    return tuple(islice(dict.fromkeys(found), most))


def controls(page: Page, but: Sequence[Element]) -> tuple[str, ...]:
    """The page's buttons and the like outside these elements, those written nearest the first of them first."""

    def opens(e: Element) -> bool:
        said = dict(e.attrs)
        return e.tag in CONTROLS or not OPENS.isdisjoint(said) or said.get('role') in {'button', 'tab'}

    at = page.elements.index(but[0]) if but else 0
    near = sorted(enumerate(page.elements), key=lambda found: abs(found[0] - at))
    out = (e.written() for _, e in near if opens(e) and not any(b is e or b in e.around() for b in but))
    return at_most((w if len(w) <= MOST_CONTROL else w[:MOST_CONTROL] + '…' for w in out), MOST_CONTROLS)


def addresses(source: str, hosts: Iterable[str]) -> tuple[str, ...]:
    """The addresses a page gives on these hosts, as it writes them, but its pictures, styles and scripts."""
    on = '|'.join(re.escape(h) for h in hosts)
    found = (m[0] for m in re.finditer(rf'(?i)https?:(?:\\?/){{2}}(?:{on})(?![\w.-])[^\s"\'<>`]*', source))
    file = re.compile(r'(?i)\.(?:css|js|mjs|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|map)(?:[?#]|$)')
    return at_most((a for a in found if not file.search(a) and len(a) <= MOST_ADDRESS), MOST_ADDRESSES)


def scripts(page: Page, words: Iterable[str]) -> tuple[str, ...]:
    """What the page's scripts say around the first place each of these words is in them."""

    def around() -> Iterator[str]:
        for w in words:
            for s in page.scripts:
                if (i := s.find(w)) >= 0:
                    yield s[max(0, i - AROUND) : i + len(w) + AROUND]
                    break

    return at_most(around(), MOST_SCRIPTS)
