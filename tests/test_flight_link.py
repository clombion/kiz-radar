"""The token of a search of Google Flights (pipeline/flight_link.py): the one Google's page answered, the order of its
airports, and every airport a festival can fly to."""

import datetime as dt

import pytest

from pipeline import airports, flight_link

OUT, BACK = dt.date(2027, 1, 28), dt.date(2027, 2, 1)
# Bergen to Paris Orly, Charles de Gaulle and Beauvais, 28 January to 1 February 2027: the address Google's search page
# answered on 22 December 2026 as "Bergen to Paris and 2 more", with returns to each of the three
PARIS = (
    'CBwQAhowEgoyMDI3LTAxLTI4agcIARIDQkdPcgcIARIDT1JZcgcIARIDQ0RHcgcIARIDQlZBGjASCjIwMjctMDItMDFqBwgBEgNPUllqBwgBEgND'
    'REdqBwgBEgNCVkFyBwgBEgNCR09AAUgBcAGYAQE'
)


def test_a_return_to_several_airports_has_the_token_google_answered() -> None:
    assert flight_link.token('BGO', ['ORY', 'CDG', 'BVA'], OUT, BACK) == PARIS


def test_the_same_airports_in_another_order_have_another_token() -> None:
    assert flight_link.token('BGO', ['CDG', 'ORY', 'BVA'], OUT, BACK) != PARIS


def test_a_search_of_no_airport_is_refused() -> None:
    with pytest.raises(ValueError, match='names no airport'):
        _ = flight_link.token('BGO', [], OUT, BACK)


@pytest.mark.usefixtures('home_airports')
def test_every_airport_a_festival_can_fly_to_has_a_token() -> None:
    # by its code as text: FCN and KVO are airports of airports.csv that fli's own list of airports does not name
    home = airports.home()
    codes = [a.code for a in airports.known() if not a.home]
    assert {'FCN', 'KVO'} <= set(codes)
    tokens = {flight_link.token(home, [code], OUT, BACK) for code in codes}
    assert len(tokens) == len(codes)
