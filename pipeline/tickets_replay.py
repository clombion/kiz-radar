"""Reads by a recipe nobody has accepted yet (pipeline/tickets_repair.py): of a festival's snapshot, or of its page
live. Its patterns are its drafter's, and one that backtracks need never end, in Python or in the page, so each read
runs in a process of its own (pipeline/bounded.py) for the time a read may take, and one past it is TimedOut, its
browser killed.

A look at a page is what the check judges: the read's log entry, and what the entry does not keep of the page, the whole
text of each row and what the recipe's closed pattern matches on a page that gave rows."""

from collections.abc import Iterable
from pathlib import Path
from typing import Literal, NamedTuple

from pipeline import bounded
from pipeline.calls import Declined
from pipeline.enums import Status
from pipeline.read_page import Archive, Browsers
from pipeline.records import RECIPE, Fetched, LogEntry, Recipe, Snapshot, dumped_recipe, recipe_version
from pipeline.tickets_reading import Kept, NotKeptError, attempt, html_text, recording, said_closed
from pipeline.tickets_store import Site

type Keep = Literal['always', 'broken']  # when a page read live is kept: always, or once it broke the recipe
# s: the time a read may take beside its recipe's wait: of a snapshot, with no network, to start its browser and click
# what the recipe opens; live, the requests' own limits too (60 s for the page, 60 for its browser's)
REPLAY_S, LIVE_S = 60, 180


class Look(NamedTuple):
    """What a read of a festival's page by a recipe saw: its log entry; the whole text of each row, in order (none for
    an API's tickets, which have none); on a page that gave rows, the words the recipe's closed pattern matches; and
    where the page is kept, when it is."""

    entry: LogEntry
    texts: tuple[str, ...] = ()
    closed: str | None = None
    kept: Path | None = None


class NotKept(NamedTuple):
    """Why a snapshot cannot answer a read by a recipe: it does not hold an address the recipe reads."""

    why: str


class TimedOut(NamedTuple):
    """A read stopped as it had not ended in the time it had."""

    seconds: int


def kept_texts(folder: Path, fetched: Iterable[Fetched]) -> list[str]:
    """The texts of a snapshot: its browser's page's, and each of these pages it fetched, as a browser would show
    it."""
    a = Archive(folder)
    texts = [a.text.read_text(encoding='utf-8')] if a.text.exists() else []
    return texts + [html_text((folder / f.file).read_text(encoding='utf-8')) for f in fetched]


def matched_closed(entry: LogEntry, recipe: Recipe, folder: Path, fetched: Iterable[Fetched]) -> str | None:
    """What the recipe's closed pattern matches of the page a read that gave rows was of, as its snapshot has it: not
    of another address fetched for it, as an API's, on whose answer no read matches it."""
    if entry.status != Status.READ:
        return None
    texts = kept_texts(folder, (f for f in fetched if f.url == entry.page))
    return next((said for t in texts if (said := said_closed(t, recipe)) is not None), None)


def named(recipe: str) -> Site:
    """A recipe, as its file would hold it, with the version its reads name."""
    parsed = RECIPE.validate_json(recipe)
    return Site(parsed, recipe_version(parsed))


def look_kept(recipe: str, snap: Snapshot, folder: Path) -> Look | NotKept | Declined:
    """A look at a snapshot, with no network, made when the snapshot was."""
    site = named(recipe)
    with Browsers() as browsers:
        source = Kept(snap, folder, browsers)
        try:
            entry = attempt(snap.page, site, source, at=snap.at)
        except NotKeptError as e:
            return NotKept(str(e))
        if isinstance(entry, Declined):
            return entry
        return Look(entry, tuple(source.texts), matched_closed(entry, site.recipe, folder, snap.fetched), folder)


def look_live(recipe: str, event_id: int, page: str, keep: Keep) -> Look | Declined:
    """A look at a festival's page from the web, which is kept as its snapshot, always or when it broke the recipe."""
    site = named(recipe)
    with Browsers() as browsers, recording(browsers) as live:
        entry = attempt(page, site, live)
        if isinstance(entry, Declined):
            return entry
        closed = matched_closed(entry, site.recipe, live.archive.folder, live.fetched) if live.archive else None
        kept = live.kept(event_id, entry) if keep == 'always' or entry.status == Status.LAYOUT_BROKEN else None
        return Look(entry, tuple(live.texts), closed, kept)


def replay(recipe: Recipe, snap: Snapshot, folder: Path) -> Look | NotKept | Declined | TimedOut:
    seconds = recipe.wait + REPLAY_S
    try:
        return bounded.run(look_kept, dumped_recipe(recipe), snap, folder, seconds=seconds)
    except TimeoutError:
        return TimedOut(seconds)


def live(recipe: Recipe, event_id: int, page: str, keep: Keep) -> Look | Declined | TimedOut:
    seconds = recipe.wait + LIVE_S
    try:
        return bounded.run(look_live, dumped_recipe(recipe), event_id, page, keep, seconds=seconds)
    except TimeoutError:
        return TimedOut(seconds)
