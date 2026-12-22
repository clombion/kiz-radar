"""The search of Google Flights a return trip is: its token, the `tfs` of the search page's address, which says where
from, where to (one airport or several, compared in one search), the day out and the day back, for one adult in
economy and any flight. The site's links (pipeline/build_site_db.py) and the fare search's page
(pipeline/google_search.py) carry the same token, so a link opens the search a fare is read from.

The token is a protobuf message in URL-safe base64 without its padding, as Google's own page writes it: field 1 = 28
and field 2 = 2 (what every search carries); a field 3 per direction, holding its day (2) and each airport it leaves
from (13) and lands at (14), each an airport (1 = 1) by its IATA code (2); the travellers' kinds (8, 1 an adult), the
cabin (9, 1 economy), field 14 = 1, and the trip (19, 1 a return). The airports are compared in the order given, so the
token of the same airports in another order is another token. Written here with no package, as the build installs none
of the fare search's (pyproject.toml's groups); tests/test_google_search.py holds it equal to fli's, which reads the
answer.
"""

import base64
import datetime as dt
from collections.abc import Sequence

PAGE = 'https://www.google.com/travel/flights'
BYTES, VARINT = 2, 0  # a field's wire type: its length then its bytes, or a number
MORE = 0x80  # a number's byte that another follows


def number(value: int) -> bytes:
    """A number as protobuf writes it: seven bits a byte, the lowest first."""
    out = bytearray()
    while value >= MORE:
        out.append(value % MORE | MORE)
        value //= MORE
    out.append(value)
    return bytes(out)


def counted(field: int, value: int) -> bytes:
    return number(field << 3 | VARINT) + number(value)


def held(field: int, payload: bytes) -> bytes:
    return number(field << 3 | BYTES) + number(len(payload)) + payload


def airport(field: int, code: str) -> bytes:
    return held(field, counted(1, 1) + held(2, code.encode()))


def direction(day: dt.date, origins: Sequence[str], destinations: Sequence[str]) -> bytes:
    """One way of the trip: its day, the airports it leaves from and those it lands at."""
    return held(
        3,
        held(2, day.isoformat().encode())
        + b''.join(airport(13, code) for code in origins)
        + b''.join(airport(14, code) for code in destinations),
    )


def token(origin: str, airports: Sequence[str], out: dt.date, back: dt.date) -> str:
    """The token of a return from origin to one of airports (one at least, compared in their order), out and back on
    the days given."""
    if not airports:
        raise ValueError(f'a search from {origin} on {out} names no airport')
    message = (
        counted(1, 28)
        + counted(2, 2)
        + direction(out, [origin], airports)
        + direction(back, airports, [origin])
        + counted(8, 1)
        + counted(9, 1)
        + counted(14, 1)
        + counted(19, 1)
    )
    return base64.urlsafe_b64encode(message).rstrip(b'=').decode()
