"""A record given as JSON whose every field is required (records.Contract): each place a field is, the value without
one, and the records a valid one holds, so that the tests leave out every field once."""

from typing import cast

from pydantic import BaseModel

from pipeline.records import Json

type Place = tuple[str | int, ...]


def places(value: Json, at: Place = ()) -> list[Place]:
    """Where each field of a JSON value is, down through its objects and lists."""
    match value:
        case dict():
            return [p for k, v in value.items() for p in [(*at, k), *places(v, (*at, k))]]
        case list():
            return [p for i, v in enumerate(value) for p in places(v, (*at, i))]
        case _:
            return []


def without(value: Json, at: Place) -> Json:
    """The JSON value without the field at this place."""
    match value, at:
        case dict(), (str(k), *rest):
            return {x: without(v, tuple(rest)) if x == k else v for x, v in value.items() if rest or x != k}
        case list(), (int(i), *rest):
            return [without(v, tuple(rest)) if j == i else v for j, v in enumerate(value)]
        case _:
            raise AssertionError(f'{at} leads nowhere in {value!r}')


def held(value: object) -> set[type[BaseModel]]:
    """The records a record holds, itself included."""
    match value:
        case BaseModel():
            return {type(value)}.union(*(held(v) for v in cast('dict[str, object]', dict(value)).values()))
        case tuple():
            return set[type[BaseModel]]().union(*(held(v) for v in cast('tuple[object, ...]', value)))
        case _:
            return set()
