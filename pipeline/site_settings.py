"""What the admin sets of the site (pipeline/site.toml), read by the build: whether it shows flight prices, and the
price steps of a full pass in each currency it shows."""

import tomllib
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pipeline import data

FILE = 'pipeline/site.toml'
Currency = Literal['NOK', 'EUR', 'USD']  # the currencies the site shows (site/currency.ts)


class Steps(BaseModel):
    """The price steps of a full pass in one currency: a cheap pass costs less than cheap, a reasonable one less
    than fair."""

    model_config = ConfigDict(extra='forbid', frozen=True)

    cheap: Annotated[int, Field(gt=0)]
    fair: Annotated[int, Field(gt=0)]

    @model_validator(mode='after')
    def ordered(self) -> Self:
        if self.cheap >= self.fair:
            raise ValueError(f'cheap ({self.cheap}) is not under fair ({self.fair})')
        return self


class Settings(BaseModel):
    """The site's settings: flight prices off (the one position: the build publishes no fare), and a full pass's
    price steps in every currency the site shows."""

    model_config = ConfigDict(extra='forbid', frozen=True)

    flight_prices: Literal['off']
    pass_steps: dict[Currency, Steps]

    @model_validator(mode='after')
    def every_currency(self) -> Self:
        missing = sorted(set(Currency.__args__) - set(self.pass_steps))
        if missing:
            raise ValueError(f'pass_steps has no {", ".join(missing)}')
        return self


def parsed(text: str) -> Settings:
    """The settings a TOML text holds; one that is not the record's is refused."""
    return Settings.model_validate(tomllib.loads(text))


def read() -> Settings:
    return parsed(data(FILE).read_text(encoding='utf-8'))
