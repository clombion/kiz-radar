"""What a festival's ticket page shows (pipeline/tickets_statement.py): a statement held to the page's text, and what
two of one page must agree on."""

import json
from typing import cast

import pytest

from pipeline import tickets_statement
from pipeline.records import Json, Statement, records_in
from tests.contract import Place, held, places, without

PAGE = """Night of Dance
Full pass
£45.00
+ £3.15 booking fee
Party pass
Early bird
£20.00 (about 23,40 €)
Sold out
Volunteer
Free
Tango tickets are over"""


def ticket(**change: object) -> dict[str, object]:
    pays = {'amount': 48.15, 'currency': 'GBP'}
    right = {'name': 'Full pass', 'price': '£45.00', 'fee': 3.15, 'pays': pays}
    return right | {'second': 'not_shown', 'sold_out': 'not_shown'} | change


PARTY = ticket(
    name='Party pass · Early bird',
    price='£20.00',
    fee='not_shown',
    pays={'amount': 20, 'currency': 'GBP'},
    second={'amount': 23.4, 'currency': 'EUR'},
    sold_out='Sold out',
)
FREE = ticket(name='Volunteer', price='Free', fee='not_shown', pays={'amount': 0, 'currency': 'GBP'})
UNPRICED = ticket(price='not_shown', fee='not_shown', pays='not_shown')


def listing(*tickets: object) -> str:
    return json.dumps({'page': {'shows': 'tickets', 'tickets': list(tickets)}})


def closed(quote: str) -> str:
    return json.dumps({'page': {'shows': 'closed', 'quote': quote}})


NOTHING = json.dumps({'page': {'shows': 'nothing_listed'}})


@pytest.mark.parametrize(
    'says',
    [
        listing(ticket(), PARTY, FREE),
        listing(ticket(price='£45.00 + £3.15   booking fee')),
        listing(UNPRICED),
        closed('Tango tickets are over'),
        NOTHING,
    ],
)
def test_a_statement_its_page_bears_out_is_kept(says: str) -> None:
    assert tickets_statement.given(says, PAGE) == Statement.parse(says).page


@pytest.mark.parametrize(
    ('says', 'found'),
    [
        (listing(ticket(name='Full Pass')), "tickets[0].name: 'Full Pass' is not in the text"),
        (listing(PARTY | {'name': 'Party pass · Late'}), "tickets[0].name: 'Late' is not in the text"),
        (listing(ticket(price='£45')), None),
        (listing(ticket(price='45.00 £')), "tickets[0].price: '45.00 £' is not in the text"),
        (listing(ticket(sold_out='Gone')), "tickets[0].sold_out: 'Gone' is not in the text"),
        (listing(ticket(fee='not_shown')), 'do not add up to pays 48.15 GBP'),
        (listing(ticket(pays={'amount': 45, 'currency': 'GBP'})), 'do not add up to pays 45.0 GBP'),
        (listing(ticket(pays={'amount': 48.15, 'currency': 'EUR'})), 'do not add up to pays 48.15 EUR'),
        (listing(ticket(fee=5, pays={'amount': 50, 'currency': 'GBP'})), 'fee 5.0: the text writes neither'),
        (listing(ticket(second={'amount': 60, 'currency': 'EUR'})), 'second 60.0: not in the text'),
        (listing(UNPRICED | {'fee': 2}), 'a ticket with no price shown has no fee'),
        (listing(ticket(pays='not_shown')), 'a ticket with a price says what a buyer pays'),
        (listing(), 'at least 1 item'),
        (closed('Sales are over'), "quote: 'Sales are over' is not in the text"),
    ],
)
def test_a_statement_its_page_does_not_bear_out_is_told_why(says: str, found: str | None) -> None:
    got = tickets_statement.given(says, PAGE)
    if found is None:
        assert not isinstance(got, list)
    else:
        assert isinstance(got, list)
        assert found in ' | '.join(got)


OMITTED = [
    pytest.param(whole, at, id='.'.join(map(str, at)) + (' closed' if whole == closed('x') else ''))
    for whole in (listing(PARTY), closed('x'))
    for at in places(cast('Json', json.loads(whole)))
]


@pytest.mark.parametrize(('whole', 'at'), OMITTED)
def test_a_statement_that_leaves_out_a_field_is_refused_by_its_name(whole: str, at: Place) -> None:
    got = tickets_statement.given(json.dumps(without(cast('Json', json.loads(whole)), at)), PAGE)
    assert isinstance(got, list)
    assert any(str(at[-1]) in x for x in got), got


def test_the_statements_above_hold_every_record_of_the_contract() -> None:
    whole = [Statement.parse(x) for x in (listing(PARTY), closed('x'), NOTHING)]
    assert set[object]().union(*(held(s) for s in whole)) == set(records_in(Statement))


def same(a: str, b: str) -> bool:
    return tickets_statement.meaning(Statement.parse(a).page) == tickets_statement.meaning(Statement.parse(b).page)


@pytest.mark.parametrize(
    ('other', 'agrees'),
    [
        (listing(PARTY, ticket()), True),
        (listing(ticket(name='FULL PASS', price='£45.00 + £3.15'), PARTY), True),
        (listing(ticket(), PARTY | {'name': 'Party pass Early bird', 'sold_out': 'SOLD'}), True),
        (listing(ticket(fee='not_shown', pays={'amount': 45, 'currency': 'GBP'}), PARTY), False),
        (listing(ticket(), PARTY | {'sold_out': 'not_shown'}), False),
        (listing(ticket(), PARTY | {'second': 'not_shown'}), False),
        (listing(ticket()), False),
        (closed('x'), False),
    ],
)
def test_two_statements_agree_on_what_a_ticket_is_and_costs_not_on_the_words_copied(
    other: str, *, agrees: bool
) -> None:
    assert same(listing(ticket(), PARTY), other) == agrees


def test_two_closed_pages_agree_whichever_words_say_so() -> None:
    assert same(closed('Sales closed'), closed('Tickets are over'))
    assert not same(closed('Sales closed'), NOTHING)
