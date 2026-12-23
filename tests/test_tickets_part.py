"""The part of a ticket page a recipe's draft is made from (pipeline/tickets_part.py), found by the tickets stated."""

import pytest

from pipeline import tickets_part
from pipeline.records import Money, StatedTicket
from pipeline.tickets_part import Page


def ticket(name: str, price: str = '£45.00') -> StatedTicket:
    pays = Money(amount=45, currency='GBP')
    return StatedTicket(name=name, price=price, fee='not_shown', pays=pays, second='not_shown', sold_out='not_shown')


def row(name: str, price: str, more: str = '') -> str:
    return f'<li data-id="{name[:1]}" style="color:red"><b>{name}</b> <i>{price}</i>{more}</li>'


ROWS = row('Full pass', '£45.00') + row('Full pass VIP', '£90.00')
TICKETS = [ticket('Full pass'), ticket('Full pass VIP', '£90.00')]
PAGE = (
    '<html><head><style>b {}</style><script>const t = [{"id": 7, "name": "Full pass"}]</script></head><body>'
    '<nav><button>Menu</button> Full pass from £45.00</nav><main id="shop"><button class="more">Show tickets</button>'
    f'<ul class="list"><!-- a note -->\n  {ROWS}</ul></main><p>Full pass VIP: from £90.00, Full pass £45.00</p></body>'
)


def test_the_part_is_the_smallest_elements_that_hold_every_ticket() -> None:
    page = Page(PAGE)
    part = tickets_part.part(page, TICKETS)
    assert part is not None
    assert part.inside == ('<html>', '<body>', '<main id="shop">')
    assert part.html.split('\n') == [
        (
            '<ul class="list"> <li data-id="F"><b>Full pass</b> <i>£45.00</i></li>'
            '<li data-id="F"><b>Full pass VIP</b> <i>£90.00</i></li></ul>'
        ),
        '<p>Full pass VIP: from £90.00, Full pass £45.00</p>',
    ]
    assert part.left_out == 0


def test_a_part_too_long_is_each_tickets_element_as_many_as_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tickets_part, 'MOST_PART', 80)
    source = f'<div><h2>Tickets</h2>{ROWS}</div>'
    part = tickets_part.part(Page(source), TICKETS)
    assert part is not None
    assert part == (('<div>',), '<li data-id="F"><b>Full pass</b> <i>£45.00</i></li>', 1, part.elements)
    monkeypatch.setattr(tickets_part, 'MOST_PART', 10)
    assert tickets_part.part(Page(source), TICKETS) is None


def test_a_name_written_in_two_places_and_a_price_split_by_elements_are_found() -> None:
    source = '<section><h3>Full\n pass</h3><p>Early <b>bird</b> <span>£</span><span>45.00</span></p></section><p>x</p>'
    part = tickets_part.part(Page(source), [ticket('FULL PASS · Early bird')])
    assert part is not None
    assert part.html.startswith('<section><h3>Full pass</h3>')


def test_a_ticket_no_element_holds_has_no_part() -> None:
    assert tickets_part.part(Page(PAGE), [ticket('Party pass')]) is None
    hidden = '<body><script>Party pass £45.00</script><template>Party pass £45.00</template></body>'
    assert tickets_part.part(Page(hidden), [ticket('Party pass')]) is None


def test_what_is_written_again_holds_no_drawing_and_no_long_attribute() -> None:
    long = 'x' * 500
    source = f'<li><svg viewBox="0 0 1 1"><path d="M0"/></svg><img src="{long}"><br/>Full pass &lt; £45.00</li>'
    part = tickets_part.part(Page(source), [ticket('Full pass')])
    assert part is not None
    assert part.html == (
        f'<li><svg viewbox="0 0 1 1"></svg><img src="{"x" * tickets_part.MOST_ATTR}…"><br>Full pass &lt; £45.00</li>'
    )


def test_the_controls_nearest_the_part_come_first_and_none_in_it() -> None:
    page = Page(
        PAGE.replace('</b>', '</b><button>Buy</button>') + '<a role="button">Cookies</a><div data-toggle>T</div>'
    )
    part = tickets_part.part(page, TICKETS)
    assert part is not None
    assert tickets_part.controls(page, part.elements) == (
        '<button class="more">Show tickets</button>',
        '<button>Menu</button>',
        '<a role="button">Cookies</a>',
        '<div data-toggle>T</div>',
    )


def test_the_addresses_are_those_on_the_sites_hosts_that_are_no_file() -> None:
    source = (
        '<a href="https://shop.example/fest/7?a=1">x</a><iframe src="https://shop.example.org/7"></iframe>'
        '<script>w("https:\\/\\/shop.example\\/w\\/7")</script><img src="https://shop.example/a.png">'
        '<a href="https://shop.example/fest/7?a=1">y</a><a href="https://other.example/">z</a>'
    )
    assert tickets_part.addresses(source, ('shop.example',)) == (
        'https://shop.example/fest/7?a=1',
        r'https:\/\/shop.example\/w\/7',
    )


def test_the_scripts_are_shown_around_a_tickets_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tickets_part, 'AROUND', 10)
    assert tickets_part.scripts(Page(PAGE), ('Full pass', 'Nowhere')) == (' "name": "Full pass"}]',)
