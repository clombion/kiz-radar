# Writing a recipe

A recipe says where a ticket site's rows are, so that every later read of its pages is code. One per site:
`pipeline/tickets/sites/<site>.json`, a `PageRecipe` or an `ApiRecipe` of `pipeline/records.py`, whose field
descriptions are the reference. Write one when `mise run tickets -- read ID` says the site has none (the festival waits
for a `recipe`), and repair one when it says `layout_broken` (`recipe_fix`). Either way it is a draft, an agent's or a
model's ([Ask a model for the draft](#ask-a-model-for-the-draft)), that a check reads the site's pages with and that is
accepted on live reads of every festival on the site ([Draft, check, propose, accept](#draft-check-propose-accept)): by
the admin, or by an agent when it changes nothing.

## Look at the page

```bash
mise run read-page -- URL --screenshot page.png   # the page's text as a browser shows it, and a screenshot
```

Then its HTML, to find the element that holds one ticket.

## A page recipe

`row` is a CSS selector matching each ticket; each field says where its value is in the row:

| A field says | It reads |
| -- | -- |
| `css` | the first element matching it inside the row (`null`: the row itself) |
| `attr` | that element's attribute (`null`: its text) |
| `match` | the first group of this JavaScript regular expression in it (no group: the whole match; no inline flag such as `(?i)`: `[Ss]old [Oo]ut`) |
| `up` | inside the row's nearest enclosing element matching this selector instead |
| `all` | every match inside the row, joined by " · " |
| `page` | every match on the whole page, joined by line (script data kept apart from the rows) |

A `css` or a `match` may name the row's other fields as `{field}` and the row element's attributes as `{@attr}`, filled
in once those are read and escaped (as CSS in a selector, as a regex in a pattern): Tikoria's ticket ids sit in its
script data next to each name, Kizzbee's prices in a JSON attribute keyed by each option's value. A row is a match
holding no other match. The fields are the ticket's key (its id on the site, the same on every read), name, price as
shown, amount, currency, and optionally a booking fee shown apart ("+ €1.00 fee", added to the amount), a second price,
and a sold-out mark. A fee's or a second price's `match` finds the number alone (`\+ £([\d.,]+)` in "+ £3.15 booking
fee"): text it finds that is no number breaks the recipe (`not_a_number`), as the amount logged would leave the fee out.
A free ticket shown as a word ("Free", "Gratuit") costs 0. A currency symbol is read by `pipeline/currencies.py`; one
that stands for several currencies (`$`, `kr`, `¥`) is the one the recipe's `symbols` settle for the page's host
(`{"shown": "$", "means": "USD", "hosts": ["www.eventbrite.com"]}`, every host of the recipe when `hosts` is left out),
and a row showing one they don't settle breaks the recipe. A site that hides its sold-out tickets has no sold-out field:
a page of it with no rows lists nothing (`empty`), where elsewhere no rows breaks the recipe. A sold-out field that
reads an attribute, or the row's own text, has a `match`, and an API recipe's one is anchored at both ends (`^false$`),
so that it reads sold out from the value, not from there being one.

The recipe also says whether the tickets sit on another address (a widget, built from a pattern in the link or its page:
Eventbrite's event page leads to its checkout; https on one of the recipe's `hosts`, or the read is broken,
`address_elsewhere`), which sections to click open, whether the site needs a visible browser (FairPlay, behind a browser
check), what a page of it says once its organiser closes its sales (`closed`, a regular expression matched on the text
of a page with no ticket rows, its whitespace collapsed: Billetweb's "Page suspended"; a page it matches is read as
`closed`, not as a broken recipe; it matches nothing on a page that has tickets), and the reseller, when the site sells
other organisers' festivals at its own prices (used only when the festival sells nowhere else, and said in the passes
view).

`pipeline/rows.js` is the function that applies a page recipe in the page; `tests/site/recipes.browser.test.ts` shows
each of these on a small page, and `tests/test_tickets.py` a closed one.

## An API recipe

A site whose tickets come as JSON gets an `api`: from its API (go&dance: the event's id found on its page, then the
API's address, https on one of the recipe's `hosts`) or embedded in its page (Kizzbee's variations). Each field is a
path into a ticket's JSON, a pattern on the page that may name the ticket's values, or a text built from them, so each
ticket is read from its own record. It reads with plain requests, no browser; an empty list is a page that lists
nothing.

## Draft, check, propose, accept

Whoever drafts a recipe, an agent or a model, never writes its file: they give a draft, a `RecipeDraft` of
`pipeline/records.py`, to a command that checks it. A draft gives every field: how each field of a ticket is read, or
`"not_shown"` for a fee, a second price or a sold-out mark the page doesn't show; every setting, `null` or `[]` where
the site has no use for it; and in `sees` the tickets its drafter sees on the pages. One left out is an error naming it.

A read that breaks its recipe keeps the page as it fetched it, the festival's snapshot in
`pipeline/tickets/snapshots/<id>/<stamp>/` (never committed, and only the latest kept): what plain requests fetched, the
browser's page as a HAR archive, its rendered HTML and its text. Its log entry names its faults, each a `layout_fault`
state (`row_refused: row 0 (FULL PASS): price, amount, currency`).

```bash
mise run tickets -- recipe draft SITE            # the prompt and its question
mise run tickets -- recipe draft SITE --host H   # a new site: the hosts its pages are on
```

`pipeline/tickets/drafts/recipe-SITE.prompt.md` is the repair prompt (`pipeline/tickets/prompts/recipe-repair.md`) and
its question: the site's recipe, and for each festival on the site its latest failed read with its faults and the
tickets of its latest read with rows. Three festivals at most, those with a page kept that failed last, also have that
page as its snapshot holds it, without its scripts (but those holding JSON), styles and comments: the snapshot's folder
has it whole. The others' `shown` is null, and `draft` names those whose page is kept: the check reads them all the
same. `recipe-SITE.asked.json` keeps the hosts the draft is for, the festivals whose pages it shows and the prompt,
archived.

```bash
mise run tickets -- recipe fill SITE < DRAFT   # check a draft, and keep it when it passes
```

The draft is JSON on standard input: it is nested (ten fields of six settings each, and the tickets of each festival),
which flags would not hold, and it is the same document a model gives its tool. A page's one, its `fields` cut short:

```json
{
  "draft": {
    "kind": "page",
    "site": "examplesite",
    "hosts": ["tickets.example"],
    "reseller": null,
    "widget": null,
    "visible": false,
    "wait": 10,
    "open": null,
    "closed": null,
    "symbols": [],
    "row": ".ticket",
    "fields": {
      "key": { "css": null, "attr": "data-id", "match": null, "page": false, "up": null, "all": false },
      "fee": { "css": ".fee", "attr": null, "match": "\\+ £([\\d.,]+)", "page": false, "up": null, "all": false },
      "sold_out": "not_shown"
    },
    "sees": [
      {
        "event_id": 7,
        "tickets": [
          {
            "name": "Full pass",
            "price": "£45.00",
            "fee": 3.15,
            "pays": { "amount": 48.15, "currency": "GBP" },
            "second": "not_shown",
            "sold_out": false
          }
        ]
      }
    ]
  }
}
```

An API's has `kind` `api` and an `api` in place of `row`; when no recipe can read the site, the draft is
`{"kind": "unreadable", "reason": ..., "quote": ...}`, the reason an `unreadable` state and the quote words of its page
that show it. `fill` prints each ticket the draft reads, with its price, its fee, what a buyer pays, its second price
and whether it is sold out, then each error, and exits 1 with nothing written; a draft with none is kept as
`recipe-SITE.json`, with what its drafter sees, for `propose` to check again.

`sees` states the tickets of each festival whose page the question shows (for a site read with plain requests, of the
first three with a snapshot; when no page was kept before the draft, of those `recipe snapshot` keeps, which it names):
each ticket's name, price, fee, what a buyer pays, second price and whether it is sold out, taken from the page, not
from what the recipe reads. **It catches a recipe that disagrees with its drafter, not a drafter who misreads the
page:** one who takes a price for what a buyer pays, and drafts a recipe that does too, passes. The side-by-side below
is what shows that to the person who accepts.

A new site has no snapshot, and a draft that reads an address its snapshot never fetched (a widget's page the snapshot
never opened, another API address) needs a new one: `mise run tickets -- recipe snapshot SITE < DRAFT` reads each
festival on the site live by the draft and keeps each page, logging nothing. It compares nothing with `sees`, which may
be `[]` until the pages are there to look at. `fill` and `propose` say so, and record nothing, when a snapshot can't
answer the draft, or holds a page that refused or didn't answer: that says nothing of the draft.

A pattern can backtrack without end, in Python or in the page. Each read by a draft or a proposal runs in a process of
its own, killed with its browser past a minute and the recipe's `wait` (three minutes and its `wait` when it is live):
the draft is then refused, `too_long`, or the proposal rejected.

```bash
mise run tickets -- recipe propose SITE   # record the check of the draft kept
```

The check reads each festival's snapshot by the draft, with no network: a page recipe in a browser whose every request
the HAR archive answers or aborts, an API recipe from the files fetched. It refuses the draft for each `repair_refusal`:
another site, a host or the sold-out field dropped, a host added that another recipe or a site claim has
(`hosts_taken`), its currency symbols settled otherwise where no read failed on one, a `closed` pattern that matches the
text of a page that gave rows (`closed_matches`), a page that gives no rows (`not_read`, with the read's faults), an
amount its price doesn't show, a festival shown whose tickets the draft doesn't state (`festivals_misstated`), or a
ticket read otherwise than it states (`disagrees`: the ticket, the field, what was expected and what was read; names and
prices compared whatever their case); an unreadable answer whose words are on no page.

Otherwise it passes, and lists what the draft changes, each a `repair_change`. It changes nothing only when every field
of every ticket is as the festival's latest read that did not fail had it, and every setting as the recipe's, but where
its rows and fields are:

- `ticket_changed`: the fields that differ, as they were and as they are read;
- `tickets_gone`, `new_tickets`, or `keys_all_new` when it reads none of the tickets that read saw: a new set of
  tickets, or the wrong part of the page, which the names tell;
- `lists_none`: a page that listed tickets reads as closed or as listing none;
- `money_unread`: the amounts of money in a ticket's text that are not its price, its fee, what a buyer pays or its
  second price. A fee the draft neither reads nor states shows here, and so does an organiser's own words ("Full pass
  99€", sold at 100.28 €, or "incl. $9.89 Fee"): it is for the person who accepts to read. An API's tickets have no text
  to look in;
- `setting_changed`: the setting, as it was and as it is: a host added, `wait`, `closed`, the widget…;
- `new_site`.

`fill`, `propose` and `accept` print each festival the draft was read on side by side, to decide on:

```text
examplesite: passes, with 1 change, each below:

Fest (7)
  ticket page: https://tickets.example/fest
  snapshot: pipeline/tickets/snapshots/7/20261001T050000Z/page.txt
  keys_all_new (the candidate reads none of the tickets …): {"event_id": 7, "gone": ["a"], "keys": ["z"]}
  latest read with rows, 2026-09-01              | the proposal, read live, 2026-12-22
  Full pass  52.00 EUR                           | Pass  52.00 EUR
```

The festival's title and id, its ticket page, the text of the page its snapshot keeps (or the snapshot's folder, for a
site read with plain requests), what the draft changes of it, and its latest read with rows beside the draft's read: the
same ticket on a line, those gone or new against a blank, each with its name and amount; a read with no rows says what
it read instead (`closed: …`, `layout_broken: …`).

`propose` appends the outcome to `pipeline/tickets/repairs/SITE.jsonl` (a `RepairEntry`, naming the prompt the draft
followed). When it is `refused`, a repair that waits for the admin still waits. A passing one becomes
`pipeline/tickets/proposed/SITE.json`, a `proposed` repair, and an unreadable answer an `unreadable` one, either in
place of any that waited; the site's festivals wait for `recipe_review` until the admin settles it:

```bash
mise run tickets -- recipe accept SITE --by admin   # read each festival live by it; write it if they pass
mise run tickets -- recipe refuse SITE --by admin
```

`accept` reads each festival on the site once, live, by the proposal and checks those reads the same way. When they
pass, the proposal becomes `sites/SITE.json` (the version those reads name), the reads are logged, and the repair is
`accepted`, naming who accepted it; when they don't, it is `rejected` and nothing else is written. The admin
(`--by admin`) accepts any repair; an agent or a model (`--by agent`, the default) only one whose live reads change
nothing. Its accept of one that changes something prints the festivals side by side and stops with "this change waits
for the admin", recording nothing: the proposal still waits. A page that refused or didn't answer, or no festival left
on the site to read, records nothing: the proposal still waits. An `unreadable` answer is accepted by writing a site
claim for the site's hosts ([Claims](../concepts/claims.md)), which settles it, and its festivals wait for what the
claim says. `refuse` rejects it (`person`). Each writes `pipeline/tickets/status.csv` again. `--by` is `agent`, `admin`
or a model.

## Ask a model for the draft

```bash
mise run tickets -- recipe ask SITE            # needs ANTHROPIC_API_KEY; --host H for a new site, as in draft
```

`ask` puts the question `draft` writes to Claude (`claude-opus-5-5`), which gives its draft by calling a tool
(`fill_recipe`), checked as `fill` checks an agent's. A draft with errors goes back to the model, with each ticket it
read and each error, for three requests at most in all (`CALLS` of `pipeline/tickets_repair.py`). The first that passes
is recorded as `propose` records one, `by` the model: `proposed` or `unreadable`, which then waits for the admin. When
none does, the last is recorded `refused`, and kept as `recipe-SITE.given.json` for an agent to correct and `fill`; a
repair that waits for the admin still waits. `ask` reads no page from the web, writes no recipe and accepts nothing.

- **The draft must not exist yet.** `ask` stops at one, as `draft` does: delete `recipe-SITE.json` to ask again.
- **Nothing waits.** `ask` stops, before it spends anything, while a repair of the site waits for the admin: accept or
  refuse it first.
- **A recipe is asked about once.** `ask` also stops when the model answered the same prompt about the same broken
  recipe before, whatever came of it. A person who wants to pay for another answer adds `--again`.
- **It asks only about pages a browser opened.** The question shows a page as its snapshot's browser rendered it, so a
  site read with plain requests (an API recipe), or one with no snapshot, has nothing to show a model: `ask` says so
  before it spends anything, and its recipe is drafted by an agent. A new site needs a snapshot first
  (`recipe snapshot`, by a first draft).
- **An asking that was paid for is always recorded.** When it gave no draft that could be checked (no draft at all, a
  reply cut short, an interruption, snapshots that can't answer the draft), as `no_verdict`, which says why; one that
  cost nothing (a bad key, the month's budget spent) records nothing. A repair refused, or with no verdict, changes
  nothing of what the site's festivals wait for.
- **A draft its snapshots can't check** is kept as `recipe-SITE.given.json`: give that file to `recipe snapshot SITE`,
  then to `recipe fill SITE`, then run `mise run tickets -- recipe propose SITE --by claude-opus-5-5`.

**One `ask` costs $3.00 at most** (`MOST_USD` of `pipeline/tickets_repair.py`). A reply takes 16,000 tokens at most, the
draft and its thinking ($0.32); one that needs more is cut short, and is no draft. Before the first request, Claude's
API counts its tokens, which is free, and `ask` prints the most it could cost: every token written to Claude's prompt
cache, at 1.25 times its price, and a whole reply. Past $3 (536,000 tokens), it stops with nothing asked or recorded:
the recipe is then drafted by an agent. Before each later request it adds the most that one could cost, counted the same
way, to what was spent so far, and past $3 it stops at the draft it has.

The cost is mostly the pages', three at most, and the later requests, within five minutes of the one before, read them
back from the cache at a twentieth of their price: 240,000 tokens cost about $1.25 in one request and about $1.50 in
three. Up to about 200,000 tokens all three always fit; past about 260,000, usually only the first does. Each request is
in `pipeline/spend.csv` as `recipe_repair`, and none is made once the month's budget is spent, which is checked before
each ([Refreshing the events](refreshing-events.md)).

## The files a repair writes

Never edit `pipeline/tickets/repairs/` or `pipeline/tickets/proposed/` by hand: `tickets.py` writes them, and
`mise run audit` refuses a line that is no repair and a proposal no proposed repair names.

Then go on with the first read ([Prices from ticket pages](ticket-pages.md)).
