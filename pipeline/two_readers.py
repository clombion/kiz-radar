"""Two models reading the same thing, each without the other's answer, and a third when they differ: how a first read
(pipeline/tickets.py) and the statement of what a ticket page shows (pipeline/tickets_statement.py) are made, so that
neither is one model's word. Each reader's answer passed its own checks before it is here."""

from collections.abc import Callable, Mapping
from typing import NamedTuple

from pipeline.calls import Declined
from pipeline.enums import Model
from pipeline.records import AGREE

MODELS = (Model.CLAUDE_OPUS_5_5, Model.CLAUDE_SONNET_5_5)  # each reads; the first one's read is kept when they agree
TIE_BREAK = Model.CLAUDE_FABLE_5_1  # reads too when they don't, so that two of three may agree


class Agreed[R](NamedTuple):
    """A read that AGREE models or more made alike: the first of theirs, and those models."""

    read: R
    by: tuple[Model, ...]


def agreed[R](reads: Mapping[Model, R], meaning: Callable[[R], object]) -> Agreed[R] | None:
    """Of the models' reads, the first that another means the same as; None when no two do."""
    for r in reads.values():
        if len(same := tuple(m for m, other in reads.items() if meaning(other) == meaning(r))) >= AGREE:
            return Agreed(r, same)
    return None


def read_by_two[R](
    reads: dict[Model, R], ask: Callable[[Model], R | Declined], meaning: Callable[[R], object]
) -> Agreed[R] | Declined | None:
    """The read two models agree on: MODELS', or when they don't, one TIE_BREAK agrees with; None when AGREE or more
    were made and no two agree. Fewer made, or a call that stops the run (pipeline/calls.py), which asks no further
    model: why. reads holds those already made, whose models are not asked, and gets each one made."""
    missed: list[Declined] = []
    for group in (MODELS, (TIE_BREAK,)):
        for m in (m for m in group if m not in reads):
            match ask(m):
                case Declined() as d if d.stops:
                    return d
                case Declined() as d:
                    missed.append(d)
                case read:
                    reads[m] = read
        if found := agreed(reads, meaning):
            return found
    if len(reads) < AGREE:
        return Declined(missed[0].cause, f'{len(reads)} model read made ({missed[0].why})')
    return None
