"""What a festival's ticket page shows, stated apart from the recipe that is to read it (records.Statement), so that a
recipe is held to a word its drafter did not give (pipeline/tickets_repair.py).

Two models each read the page's text, as its snapshot keeps it, and the festival's name, by the statement prompt
(pipeline/tickets/prompts/page-statement.md): neither gets the page's HTML, the recipe, what an earlier read said or
the other's answer. Where they differ a third reads too, and what two of the three say is the statement
(pipeline/two_readers.py). Code holds each answer to the page (problems): every text copied is on it, and the price and
the fee add up to what a buyer pays; a reader gets the lines once and answers again. What they agree on is what a ticket
costs and is called (meaning), not how much of its line each copied.

Whether a ticket is sold out is stated by the page's words alone. Often a class or a line says it, which the text does
not hold: a reader then says so (not_shown), which holds a recipe to nothing. Words stated do: the recipe must read that
ticket as sold out.

An agent may state a page too (tickets recipe state SITE --festival ID), held to the page the same way. Theirs is an
agent's word (records.StatedPage.by), never two readers', whoever drafts the recipe.

A site's statements are in tickets/drafts/recipe-<site>.stated.json, each for the text it was made of and the prompt it
answers: one of another text, or to another prompt, is none (stated)."""

from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from pipeline import data, files, records
from pipeline import prompt as prompts
from pipeline.calls import Declined
from pipeline.enums import Model, Repair
from pipeline.extract import ask
from pipeline.extract.prices import amounts_in, numbers_in
from pipeline.records import (
    Disputed,
    Money,
    PageShows,
    Stated,
    StatedPage,
    StatedTicket,
    Statement,
    StatementQuestion,
    TicketsListed,
    copied,
    errors,
)
from pipeline.tickets_reading import FREE
from pipeline.tickets_replay import kept_texts
from pipeline.tickets_store import DRAFTS, snapshot
from pipeline.two_readers import Agreed, read_by_two

JOIN = '·'  # joins a name a page writes in two places, in a statement as in a recipe's read (records.Find, all)
# the most tokens a reader's reply may take, its thinking included: the page that lists the most tickets has 59, about
# 90 tokens each
OUTPUT_TOKENS = 12_000


def collapsed(text: str) -> str:
    return ' '.join(text.split())


def page_text(event_id: int) -> str | None:
    """The text of a festival's page as its snapshot keeps it: the browser's, or, when none was opened, of what plain
    requests fetched; None when it has no snapshot."""
    if not (kept := snapshot(event_id)):
        return None
    snap, folder = kept
    texts = kept_texts(folder, () if snap.address is not None else snap.fetched)
    return '\n'.join(texts)


# ---- what holds a statement to its page


def absent(where: str, words: str, text: str) -> str | None:
    """What says a text copied is not on the page, once its whitespace is collapsed; of a name in two places, each
    part's."""
    parts = [words] if collapsed(words) in text or not where.endswith('name') else words.split(JOIN)
    missing = next((p for p in parts if not collapsed(p) or collapsed(p) not in text), None)
    return None if missing is None else f'{where}: {collapsed(missing)!r} is not in the text, copied exactly'


def base(t: StatedTicket) -> float | None:
    """What a ticket stated costs before the fee added to it, by what a buyer pays; None when it has no price."""
    if t.pays == 'not_shown':
        return None
    return round(t.pays.amount - (0 if t.fee == 'not_shown' else t.fee), 2)


def money_problems(t: StatedTicket, text: str) -> list[str]:
    """What is wrong in the money of a ticket stated: a price and a fee that do not add up to what a buyer pays, or an
    amount the page does not write (its fee may be written only in the total)."""
    if t.pays == 'not_shown' or t.price == 'not_shown':
        return []
    marked = amounts_in(t.price, t.pays.currency)
    prices = {0.0} if FREE.fullmatch(t.price) else numbers_in(t.price) if marked is None else marked
    found: list[str] = []
    if base(t) not in {round(p, 2) for p in prices}:
        fee = 0 if t.fee == 'not_shown' else t.fee
        found.append(f'price {t.price!r} and fee {fee} do not add up to pays {t.pays.amount} {t.pays.currency}')
    written = numbers_in(text)
    if t.fee != 'not_shown' and not {t.fee, t.pays.amount} & written:
        found.append(f'fee {t.fee}: the text writes neither it nor the {t.pays.amount} it makes with the price')
    if t.second != 'not_shown' and t.second.amount not in written:
        found.append(f'second {t.second.amount}: not in the text')
    return found


def problems(shows: PageShows, page: str) -> list[str]:
    """What the page's text does not bear out of what it is stated to show."""
    text = collapsed(page)
    found = [x for where, words in copied(shows) if words != 'not_shown' and (x := absent(where, words, text))]
    if isinstance(shows, TicketsListed):
        found += [f'tickets[{i}]: {x}' for i, t in enumerate(shows.tickets) for x in money_problems(t, text)]
    return found


# ---- what two statements must agree on


def called(name: str) -> str:
    """A ticket's name as two readings of it compare: whatever its case (a style may write it in capitals) and however
    the places it is written in are joined."""
    return collapsed(name.replace(JOIN, ' ')).casefold()


def costs(t: StatedTicket) -> tuple[float | None, float | None, Money | None, Money | None]:
    return (
        base(t),
        None if t.fee == 'not_shown' else round(t.fee, 2),
        None if t.pays == 'not_shown' else t.pays,
        None if t.second == 'not_shown' else t.second,
    )


def meaning(shows: PageShows) -> object:
    """What two statements of a page must agree on: that it lists tickets, is closed or lists nothing; and each ticket's
    name, price, fee, what a buyer pays, second price and whether words say it is sold out. The words copied, and the
    tickets' order, may differ."""
    if not isinstance(shows, TicketsListed):
        return shows.shows
    return sorted((called(t.name), str(costs(t)), t.sold_out != 'not_shown') for t in shows.tickets)


# ---- making one


def given(text: str | bytes, page: str) -> PageShows | list[str]:
    """What a statement's JSON says the page shows, or what its record or the page refuses in it."""
    try:
        shows = Statement.parse(text).page
    except ValidationError as e:
        return errors(e, 'statement')
    return problems(shows, page) or shows


def ask_reader(
    client: ask.Client, model: Model, q: StatementQuestion, label: str, cap: ask.Cap
) -> PageShows | Declined:
    """One model's statement of a page, checked, with one retry on the checker's lines; or why there is none."""

    def check(text: str) -> Statement | list[str]:
        match given(text, q.text):
            case list() as found:
                return found
            case shows:
                return Statement(page=shows)

    prompt = prompts.current('page_statement')
    request = ask.Request(
        model, prompt, prompt.message(q), f'{label} {model}', 'page_statement', most_out=OUTPUT_TOKENS, cap=cap
    )
    match ask.structured(client, request, check):
        case Declined() as d:
            return d
        case statement:
            return statement.page


def ask_readers(
    client: ask.Client, event_id: int, q: StatementQuestion, cap: ask.Cap, told: Callable[[Model, PageShows], None]
) -> StatedPage | Disputed | Declined:
    """What two models say a festival's page shows, or that no two of three say the same, or why fewer than two said
    anything; each reader's answer told as it is given."""
    reads: dict[Model, PageShows] = {}

    def one(model: Model) -> PageShows | Declined:
        got = ask_reader(client, model, q, f'{event_id} page_statement', cap)
        if not isinstance(got, Declined):
            told(model, got)
        return got

    match read_by_two(reads, one, meaning):
        case Declined() as d:
            return d
        case Agreed(shows, by):
            return of_page(event_id, q.text, shows, by)
        case None:
            return Disputed(repair=Repair.DISPUTED, event_id=event_id, reads=reads)


def of_page(event_id: int, text: str, shows: PageShows, by: records.Readers | records.ByAgent) -> StatedPage:
    """A statement of a page of this text, to the current prompt, which it archives."""
    prompt = prompts.current('page_statement').archive().hash
    return StatedPage(event_id=event_id, text=records.digest(text), prompt=prompt, by=by, shows=shows)


# ---- a site's, kept


def stated_path(site: str) -> Path:
    return data(DRAFTS) / f'recipe-{site}.stated.json'


def kept(site: str) -> tuple[StatedPage, ...]:
    path = stated_path(site)
    return Stated.parse(path.read_bytes()).pages if path.exists() else ()


def stated(site: str) -> dict[int, StatedPage]:
    """The site's statements that hold, by festival: of its page's text as it is kept now, to the current prompt."""
    return {
        p.event_id: p
        for p in kept(site)
        if prompts.is_current('page_statement', p.prompt)
        and (text := page_text(p.event_id)) is not None
        and records.digest(text) == p.text
    }


def keep(site: str, page: StatedPage) -> None:
    """Keep a festival's statement among the site's, in place of any it had."""
    others = tuple(p for p in kept(site) if p.event_id != page.event_id)
    files.write(stated_path(site), Stated(site=site, pages=(*others, page)).dumped())
