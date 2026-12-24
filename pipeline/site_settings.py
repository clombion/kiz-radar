"""What the admin sets of the site (pipeline/site.toml), read by the build: whether it shows flight prices, and the
price steps of a full pass, and of a pass and its flight, in each currency it shows."""

import tomllib
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pipeline import data

FILE = 'pipeline/site.toml'
Currency = Literal['NOK', 'EUR', 'USD']  # the currencies the site shows (site/currency.ts)


class Steps(BaseModel):
    """The price steps of a full pass, or of a pass and its flight, in one currency: a cheap one costs less than cheap,
    a reasonable one less than fair."""

    model_config = ConfigDict(extra='forbid', frozen=True)

    cheap: Annotated[int, Field(gt=0)]
    fair: Annotated[int, Field(gt=0)]

    @model_validator(mode='after')
    def ordered(self) -> Self:
        if self.cheap >= self.fair:
            raise ValueError(f'cheap ({self.cheap}) is not under fair ({self.fair})')
        return self


class Settings(BaseModel):
    """The site's settings: whether it shows flight prices (off: the build publishes no fare; when_fresh: it publishes
    those it can show, and the site shows them while one is fresh), and the price steps of a full pass, and of a pass
    and its flight, in every currency the site shows."""

    model_config = ConfigDict(extra='forbid', frozen=True)

    flight_prices: Literal['off', 'when_fresh']
    pass_steps: dict[Currency, Steps]
    trip_steps: dict[Currency, Steps]

    @model_validator(mode='after')
    def every_currency(self) -> Self:
        for name, steps in (('pass_steps', self.pass_steps), ('trip_steps', self.trip_steps)):
            if missing := sorted(set(Currency.__args__) - set(steps)):
                raise ValueError(f'{name} has no {", ".join(missing)}')
        return self


def parsed(text: str) -> Settings:
    """The settings a TOML text holds; one that is not the record's is refused."""
    return Settings.model_validate(tomllib.loads(text))


def read() -> Settings:
    return parsed(data(FILE).read_text(encoding='utf-8'))
