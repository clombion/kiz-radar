# Kiz Radar's documentation

Kiz Radar is a static site of Kizomba festivals worth flying to from Bergen, built each month from kizomba-world's
listings by a pipeline of Python steps and GitHub Actions. These pages are for whoever runs it: the admin, and an agent
in a session.

## What do you want to do?

| I want to | Read |
| -- | -- |
| know what the site shows and why | [The site](guides/the-site.md) |
| write or review the site's code, its Solid views | the conventions in [CLAUDE.md](../CLAUDE.md), and the site's checks in [CONTRIBUTING.md](../CONTRIBUTING.md#checks) |
| refresh the festivals, or ask the models again after a prompt changed | [Refreshing the events](guides/refreshing-events.md) |
| have a Mac search the flight prices each day | [Refreshing the events](guides/refreshing-events.md#from-a-mac-each-day) |
| get a festival's prices from its ticket page | [Prices from ticket pages](guides/ticket-pages.md) |
| write or repair a recipe for a ticket site, or accept a repair | [Writing a recipe](guides/writing-a-recipe.md) |
| merge two artists, or say where one is from | [Reviewing artists](guides/reviewing-artists.md) |
| see what waits for review, and settle a home or a merge from the browser | [The review dashboard](guides/the-review-dashboard.md) |
| decide which airports a festival city flies to | [The airports a city flies to](guides/city-airports.md) |
| add who's going, a community, or a promo code | [Plans and promo codes](guides/plans-and-promos.md) |
| add a state a data point can be in | [Adding a state](guides/adding-a-state.md) |
| build pages or memberships people create | [Pages people make](concepts/user-pages.md) |
| understand how the data flows | [Data flow](concepts/data-flow.md) |
| understand why an answer is asked again | [Prompts and answers](concepts/prompts.md) |
| understand who decides a fact no step derives | [Claims](concepts/claims.md) |
| understand the closed world of states | [States](concepts/states.md) |
| see each lint rule that is on, with its settings and reason, and the rules left off | [Lint rules](concepts/lint-rules.md) |
| see why a line turns an oxlint or stylelint rule off | [Suppressed findings](lint-false-positives.md) |
| look up a command | [Commands](reference/commands.md) |
| look up a file and its record | [Files](reference/files.md) |
| look up a state | [States table](reference/states.md) |

Setting up, the checks and the conventions are in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Layout

- `guides/`: how to do each operator's task, step by step.
- `concepts/`: why the pipeline is shaped as it is.
- `reference/`: the commands, the files and the states, each written by `mise run generate` from the code (`tasks.toml`,
  the records of `pipeline/records.py`, `pipeline/states.py`); `mise run generate:check` fails when one no longer says
  what the code does.
