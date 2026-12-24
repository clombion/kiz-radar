# The site

What a visitor sees, and what decides it. The site is `public/`, published to GitHub Pages by **Publish site** whenever
`main` changes; its code is `site/` (TypeScript, its views drawn by Solid 2.0 from `.tsx` modules: the conventions are
in [CLAUDE.md](../../CLAUDE.md)), bundled by Vite into `public/js/` (`vite.config.ts`), and the libraries it loads are
copied into `public/vendor/` from the packages `package.json` pins. Neither is committed. The page loads nothing from
elsewhere: its Content-Security-Policy (`public/index.html`) allows only its own files.

## The festival list

The landing page is a sentence you complete: "I want to go to a Kizomba festival anywhere, in the next 3 months, with a
full pass at any price." Each underlined part is a choice. The place is anywhere or a country ("in France"). The time is
this weekend (the coming one, or the one under way from Friday to Sunday: a festival on any of its days), the next 3
months or the next year (a festival that starts within it; one on now is in). The matching festivals appear below as
cards, 30 at a time, the soonest first under a line for each weekend, Friday to Sunday: its days and how many of them it
has ("Weekend of 15–17 January", "3 festivals"). A festival is of the weekend it starts in or before; one that started
earlier and is on this weekend, of this one. In any other order the cards have one line for the whole list. Each line
has a **Compare** button ([Comparing two festivals](#comparing-two-festivals)). Under the sentence, **Show all
festivals** (the next year, at any price) and **this weekend only** (at any price) take you to the cards, with the bar
shown at once. Once the sentence scrolls away, a bar under the header keeps the time and price choices in view, with the
rest under Filters. The choices live in the address, so a view can be bookmarked or shared; an address asking for a
choice the page doesn't have says so at the top, and the page shows its defaults for it. That holds for what the page
once chose and chooses no more (`reach=cheap`), and for a choice of the design with flight prices on a site without them
(`price=trip_cheap`): each is named there, and the rest of the link is kept.

The site has two designs, without flight prices and with them ([Flight prices](#flight-prices)); this guide describes
the first, which the site shows now, and that section what the second adds.

The price is the full pass's, at today's price (`headline` in `site/pricing.ts`): the one price festivals are compared
by, in the price choice, the order, the map's colours and a country's line. A package with a hotel has no such price
(its amount holds the hotel), nor a pass sold out, nor a festival with no price. The steps are fixed amounts in each
currency, set by the admin in `pipeline/site.toml` and never converted from one another: a dancer's budget does not
follow the prices. Cheap keeps about nine festivals a year; reasonable leaves out the dearer group, which starts at
about 1 280 kr. A pass is under a step when it costs less than it, as the page shows it (a converted amount rounded).

| Price chosen | Shown | Packages and sold-out passes | No pass price yet |
| -- | -- | -- | -- |
| a cheap price | full passes under 700 kr (€70, $75) | left out | left out, unless "Include festivals with no pass price yet" is ticked |
| a reasonable price | full passes under 1 200 kr (€110, $120) | left out | the same |
| any price | every festival | shown | shown (the checkbox isn't offered: they are in already) |

The bar says each step with its amount: "Cheap (under 700 kr)". "Cheapest pass first" orders by the full pass, those
with none last. When the time and price leave nothing, the list offers to widen just those. Filters has "On now only",
which keeps the festivals on today (a tag under the sentence, "On now", takes it off again; `onnow=1` in the address);
when none of the festivals the other choices keep is on today, it is off and greyed, saying "(none on today)".

A card shows the dates, the city, the styles, up to three highlights (taxi dancers, a hotel in the pass), a few names
from the line-up, its pass ("🎟 Full pass from ~750 kr · price goes up 15 Jan", "🎟 Package with hotel from ~6 400 kr")
and how to get there: "✈ 1 297 km from Bergen · Compare flights ↗ · Getting there · 3". The distance is between the
festival's city and the home city (`events.home_km`). A festival flies to its city's airports as decided
([The airports a city flies to](city-airports.md)), else to every airport within 250 km of its city; one within reach of
none says "no airport within 250 km" after its distance. "Compare flights ↗" opens Google Flights' search for the
festival's stay, to all its airports at once: out on its first day, back on its last when it ends before noon (a last
night that ran on) and the day after otherwise, one night at least (`stay` in `pipeline/airports.py`). The build writes
the search (`pipeline/flight_link.py`, `event_searches` in the site database), so the link is of the festival's own days
and airports; it stays through the day the stay flies out on, after which the card says the distance alone, and a
festival at home, cancelled or no longer listed has none. "Getting there · 3" after it opens the airports over the page
(a dialog titled "Getting to" the festival: Escape, × or a tap outside closes it, and the focus goes back to the
button). Under its title, the stay ("From Bergen · out Thu 28 Jan, back Tue 2 Feb"), then "Compare all 3 airports on
Google Flights ↗", the card's search (with one airport, "Flights to Oslo Airport on Google Flights ↗"), then each
airport, in the order the search compares them (the city's decision's, else the nearest first): how far it is from the
festival, how long public transport takes when a trip is known ([The airports a city flies to](city-airports.md): "14 km
from Paris · about 40 min by tram and train, 1 change"), and its own search for the stay ("Flights to ORY ↗"). Its foot
says the links open Google Flights on these dates, to change there. Opening a card shows the full line-up, the other
highlights, the venue and the organisers. A festival in Bergen needs no flight; its card says so. A festival on now has
a small "On now" tag before its place (and before its name in the Friends lists and a person's plans), as a community's
trip under way has "Now".

Which pass a card prices is the pipeline's choice (the per-person full pass; at a festival of several dance styles its
Kizomba full pass when it sells one; else a package with a hotel for one); its price on the day is the browser's, from
the tiers' dates. A card without a price says why: the festival sells no pass the card prices, its prices are on a
ticket page not read yet, its sales haven't opened, it sells by message or form, its sales are closed, or no price is
published. Tapping the pass opens every pass at today's price and its next change; a price is what a buyer pays, booking
fee included.

Prices show in kroner, or in euros or dollars (`?cur=eur`, `?cur=usd`, switched in the footer); amounts in other
currencies are converted with the European Central Bank's rates and marked "~".

## Comparing two festivals

**Compare**, on a line of the festival list, opens a page of its own where two festivals are chosen (`#compare`). It
opens with the list's search and that weekend already set, as a copy: what is chosen there leaves the list as it was,
and **‹ Back** returns to the line left. **Compare with…**, on an open card of a festival coming up, opens it with that
festival chosen. No tab leads there.

| Opened from | What the page lists | Chosen already |
| -- | -- | -- |
| a weekend with several festivals | that weekend's, with the list's search | none |
| a weekend with one, of a search or not | its whole month, every filter dropped; a line says why | that one |
| a list in another order | all festivals, with the list's search | none |
| an open card | as for its weekend | its festival |

The rows are short: the days, the name, the city, the pass and the friends going. They can be searched by name or city,
narrowed by days, place and price, and put in order (friends going first, the soonest, the cheapest pass, the nearest).
The days are the **same weekend**, the **same month** or **within 4 weeks** (before or after) of the first festival
chosen, by the day it starts, or **all festivals**. With none chosen they are around the weekend the page was opened
from; without that either, all is the only choice. On a phone, place and price are behind **Filters**; the days and the
order, side by side, are always shown. A name typed is looked for among all festivals, until other days are chosen;
clearing it brings back the days there were. The two chosen stay chosen whatever is searched next. A third tap replaces
neither, and says so.

The comparison opens over the page. First comes whether both can be gone to, the first of these that holds:

| The two festivals | What it says |
| -- | -- |
| share a day | Same weekend: it is one or the other |
| start in the same month | Same month: you could do both, on the same month’s pay |
| start four weeks apart or less | Within 4 weeks: you could do both, but close together |
| are further apart | More than 4 weeks apart: you could do both |

Then come the key points, side by side; **Compare everything** adds the dates, the way there, the whole line-up and what
each is like.

| Point | What it says | When it is left out |
| -- | -- | -- |
| Friends | who of the friends on the cards is going, or may go | no friend goes to either |
| Full pass | what is really paid today, and how much cheaper one is | never; without a price, the card's reason |
| Headliners: teachers, headliners: DJs | the three best-known of each, each name a link to their page | neither festival has announced any; with neither teachers nor DJs, one line says so |
| From the home city | the distance, and how much closer one is | never |
| Flight | the cheapest price seen, in the design with flight prices | neither has one, or the design is without |
| Hotel | where the parties are | both say the same (it is then under everything) |
| Only one mentions | up to three highlights the other's page does not mention | there are none |

A pass is called cheaper from 5 % less, and a city closer from 100 km less: under that, they are about the same. The
pass is the price with a promo code of ours when the code takes a percentage off (`percent_off`,
[Plans and promo codes](plans-and-promos.md)), with the code named under it, here and in the page's rows and order; the
cards and the list keep the public price. A friend who only may go is said so and does not move a festival up.

The two chosen are in the address with the search, so a reload, or a friend given the link, opens the same comparison.

## Flight prices

The site has two designs: without flight prices, and with them. Nothing of the page is switched by hand: `flight_prices`
in `pipeline/site.toml` says what the build may publish, and the data says which design a visitor gets.

| `flight_prices` | Fares published | What a visitor gets |
| -- | -- | -- |
| `"off"` (now) | none | the design without flight prices |
| `"when_fresh"` | what the latest search said of each trip the site links to | the design with flight prices while one of them was seen in the last 14 days, else the design without them |

To switch, change that line, commit it and let **Publish site** run; to switch back, change it back. With
`"when_fresh"`, a site whose fare searches stop goes back to the design without flight prices by itself, the day after
its last price turns 14 days old (`FRESH_DAYS` in `pipeline/fare_trips.py`; `prices_until` in `site.json` is that last
day) or its trip has left. A search is of the trip the festival's links open: out on its first day, back the day after
its last.

With flight prices, the pages say more, and nothing they say without them goes away:

| Where | What is added |
| -- | -- |
| Card | under the pass, "With the flight: about 2 830 kr", then "flight ~2 080 kr to CDG, seen 3 days ago": the cheapest price seen to its airports |
| Getting there | under each airport, the price, the stops and when it was seen; or that no flight was found, or none with a price, and when that was checked |
| Price choice | "with a pass and flight at a reasonable price" or "at a cheap price": the two together under a step (`trip_steps` in `pipeline/site.toml`), the pass alone for a festival in the home city |
| Order | "Cheapest pass and flight first" |
| Map, Countries | a colour, and an order, by the cheapest flight seen |
| Sources, SQL page | what a flight price is; an example query |

A price is only ever of the trip the page links to, its airport and its days. Many festivals have none, so wherever
festivals are compared by one the page says how many do: "12 of 38 have a flight price", of those that need a flight.
"Include festivals with no flight price" then keeps those whose pass alone is under the step.

In the code, `mode()` in `site/mode.ts` gives the design, and with flight prices the fares; `byMode` takes a part of a
page for each design, so neither can be forgotten. The fares are reached through it alone (`house/fares` refuses their
tables' names elsewhere), so the design without them has none to show. `tests/site/prices.browser.test.ts` draws both
from the same data, before and after its last price turns too old.

## Exploring

The header's tabs are Festivals, Friends and Explore, whose second row holds This week, the Map, Artists and Countries.
On a touch screen a swipe goes to the next or previous of those six; on the map a swipe counts from near the screen's
sides only.

- **This week:** the festivals on any day of the current calendar week, Monday to Sunday, those under way among them;
  Explore opens on it.

- **Map:** one bubble per city (`pipeline/cities.csv`, however the listings spell it), coloured by its cheapest full
  pass, in the price steps ("under 700 kr", "700–1 200 kr", "over 1 200 kr", "no pass price yet"), or by well-known
  artists, beside the festivals in view. A city's address is its key (`#map/city/munich-de`). A festival is in its
  city's country. A link from Countries narrows it to a country, which Filters shows and can clear.

- **Artists:** each teacher and DJ, how often and where they are booked, and their page leading with what is coming up.
  "Next festival soonest" orders everyone, those with nothing coming last.

- **Countries:** each scene's festivals coming up, its cheapest full pass and how far its nearest festival is ("🎟 Full
  passes from ~750 kr · nearest 1 297 km (Paris)"), and how international its line-ups are; sorted by what is coming up,
  the pass, the nearest or the visiting artists.

- **Friends:** "Who's going where" (`site/friends.tsx`), for a visitor, who has no account yet. Its second row under the
  header, as Explore's, holds its places: **Near Bergen** (the people living within `NEAR_KM`, 200 km, of the home
  airport's city, measured against the city `people.home` names; someone with no home is near nowhere) and
  **Everywhere** (everyone sharing plans); `#friends?in=everywhere`. The visitor's own communities will join that row
  once there are accounts. Their pages will not be generated from committed data
  ([Pages people make](../concepts/user-pages.md)).

  - Under the title, as a page's head: who shares plans, named while there are eight at most ("Christina, Cédric and
    Siân share their plans."), else how many and where ("29 people within 200 km of Bergen share their plans."); then,
    muted, who is away now and who goes next, by the festivals' cities, each opening the festival on the map ("Now:
    Glasgow (2) · Next: Oslo, 20 Nov"; with more than two festivals on, "Now: 11 festivals, most in Málaga (14)").
  - The festivals to come, by month ("November 2026 · 3 festivals"), each with its name, place and days, then a line per
    thing its people do there, labelled (teaching or playing first, then going, then maybe). A line names up to four
    people or couples (`NAMED_UP_TO`, `site/plans.tsx`); past that, the first three and "and N more", which opens the
    list of everyone going.
  - A short list (up to six festivals and eight people) is all there is. A longer one gets a bar: **Friends** (a list to
    tick, the ticked first, with a search; the festivals all of them go to, or any of them; two with nothing in common
    are told so, with a link to those any of them goes to), the time ahead (this weekend, 3 months or a year) and a
    festival's name or city, with how many festivals it keeps (on a computer). The choices are in the address
    (`with=cedric,sian&any=1&when=months&q=prague`), and any of them shows the bar however short the list.
  - A name opens the pop-up of their plans, as on a festival's card; under "See their page →" it has "Festivals in
    common with others →", the list with them ticked (a couple, both partners), near the home city when they live there,
    else Everywhere (`plans.togetherHref`). A person's page (`#friends/<key>`) has the same link, "Compare with friends
    →".

A community's page (`c/<key>/` from the site's root) has no tab: its link reaches it. It is public all the same, like
everything the site shows: its members, their plans and travel are in the site's database, which anyone can read (the
SQL page), and in the repository ([Communities](plans-and-promos.md#communities)). What it shows is below
([A community's page](#a-communitys-page)).

The search (the header's button, `/` or Ctrl/⌘+K) finds festivals, artists, people, cities, countries, styles and
highlights as you type, grouped by kind, accents and case aside. What has nothing coming up (a past festival, someone
with no plans ahead, a place with no festival ahead) shows only once "Include what has nothing coming up" is ticked; a
note counts what it hides. The footer links to an SQL page, which runs queries on its own copy of the database: what a
query changes there changes nothing elsewhere, until the page is reloaded.

## The footer and the sources page

The footer has the site's name and what it is, the site's pages (Festivals, Friends, Map, Artists, Countries), a line
"Where the data comes from: sources and acknowledgements" with the currency switch under it ("Prices in: kr · € · $"),
and, for the curious, the SQL page and the source code on GitHub.

The sources page (`#sources`, `site/sources.tsx`) has no tab: the footer's line reaches it. It credits each source in a
short section: the festival listings (kizomba-world.com, under CC BY-SA 4.0, the festival data here shared under the
same licence, and what the data covers and when it was built, from `site.json`); the flight links (each festival's
search of Google Flights); the pass prices; the exchange rates (the European Central Bank); the borders (Natural Earth,
through world-atlas) and the places (Nominatim, © OpenStreetMap contributors, ODbL); the airports (OurAirports) and the
times from them into the cities (Transitous); and the code and the libraries and fonts the page uses. By the admin's
rule the page promotes no one: it names no reseller of tickets and no AI model or its maker, which a test of
`tests/site/sources.browser.test.ts` holds. A new source of data is credited there.

## A community's page

The page shows the community's name ("Norwegians in festivals"), when most of its people (members and those its manager
added) travel at once ("Most people are travelling 20–22 Nov: 5 people, to Oslo.") and, on a line of its own, where they
go next ("Next: Glasgow, this Friday"), or, while a trip is on, where they are and until when, and the trip after it
("Now: Glasgow, until Mon · Next: Oslo, on 20 Nov"), then a Share this page button, which opens the device's share sheet
or else copies the link ("Link copied", or "Copy the address bar to share" when the browser has no clipboard or refuses
it, its label back after a moment), beside a badge of who sees it: a lock, people and the number of members, which says
the usual sharing words, "Anyone with the link can see this page · 3 members", on hover and to a screen reader. Who
manages it is said with the members, at the foot of the page.

Under the head, the calendar: four months at a time, a period from today's month (November to February, then March to
June, then July to October: three make a year), named between two buttons, on its line, to the periods before and after
it ("Nov 2026 – Feb 2027"; "Previous four months" and "Next four months" to a screen reader), which draw it in place,
from today's period to the one of the last day anyone travels, each off at its end. The address keeps the period shown
(`?from=2027-03`), so a reload or a shared link shows it again; one the calendar does not step to shows today's. A month
is a small grid, two rows of two months on a phone and one row of four on a computer, light, without boxes: a row is a
week from Monday, its days placed in their columns. A festival is one highlighter stroke across the lower half of its
days' numbers, the same colour whatever the number, a swipe of its own (a little tilted, low or thick, its ink fading at
a round end, the same each time it is drawn), round at its first and last day and cut where it goes on in the week
before or after; two at once are two strokes, one under the other. A day someone travels on outside their festival's
days (they arrive the day before, or leave the day after) has a dot under it; today is ringed by hand and the days
before it greyed. At a row's end is how many go to the festivals that begin that week, said once, on the week each
begins: two festivals that begin in one week show their sum, and each its own on hover and to a screen reader. A member
with a trip travels from the day they arrive to the day they leave, anyone else (a member without one, someone added) on
the festival's own days, whatever weekdays those are; someone at two festivals at once counts once. Someone who may go
(a plan `maybe`, and not in the line-up) counts nowhere, neither in the months nor in the sentence: the days and counts
are of those going and teaching; a day's popover names them all the same, "maybe" tagged. The sentence reads the same
counts: the first day as many travel as on any, and the days after it with as many. Only a day someone travels on does
anything: each month is one stop for the keyboard, whose arrows move among those days (left, right) or a week or more
(up, down), and the day in focus, under the pointer or tapped opens a popover of its festivals, who flies in and out
that day (by time and airport, a couple as one when both share the flight: "Flying in: Cédric & Christina 14:30 PRG"),
who else is there, and where members stay. It never covers the day's month: on a computer it sits beside the month, on a
phone it is a panel under the day's row of months, moving what follows down. Escape, a tap elsewhere or on the day again
closes it, and the focus stays on the day.

Then the agenda of the period shown: its trips, those with a day in it, so every day the calendar shows has its trips
there ("Nothing planned in Mar–Jun" when it has none), a heading a month ("November · 3 trips", with the year in January
and on the first when it is not this year's), and a row a trip, soonest first. The sentence and "Next" are of every
trip, whatever period shows. A row has its days ("Fri 20 – Sun 22 Nov"), the festival and where it is (which leads to it
on the map), and who of the community goes: its members as on any card (as their couple when both go, teaching when in
the line-up), then the people added: "Christina teaching and Siân teaching · Caroline going"; someone who may go has a
"maybe" tag there, on their roster line and in its names card, and "(maybe)" in its words ("Cédric & Christina going ·
Tonje maybe"), and is still on the line of how they travel. Hovering an added name says who added them ("Added by
Cédric"). Whether someone added teaches comes from the festival's line-up and their `artist_keys`, as it does for a
member; the manager never says it, and someone teaching links to their artist page. The next trip is open; the others
open from their button, on a card under the row. An opened trip is a roster of who travels when: its days across the
top, from the first of the community to arrive (or the festival's start, when that is sooner) to the last to leave (or
its end), the festival's days marked on them, and a line for each travel (`site/roster.ts`). Someone's signature is how
they arrive (when, and at which airport), how they leave, and where they stay, night by night. A line is everyone who
arrives and leaves alike: a bar is a travel, and where they stay never splits it. A couple is one unit when its
partners' signatures are alike, else each partner is a unit; anyone else is one. A mark means one thing. A stroke of the
calendar's ink is "there": everyone going has one over the festival's days at least. Its end is hard, with its time (and
its airport, on a computer), where the time was said, and fades, with nothing written, where it was not: said nothing at
all, or only where they stay, the festival's days with both ends fading; only a flight in, a hard start and the end
fading at the festival's close (or the morning after their last night); only a day, without its time (the day Christina
flies in), the stroke from that day, its start fading, the axis reaching it. A screen reader hears "arrival not said",
"departure not said" or "arrives Fri 6 Nov, time not said". The axis is the calendar's: the festival's days in the
accent, a dot under a day only travelled on, dates not bold. A dotted underline is names behind a text: a line called by
what it is, or places counted, opens them, by place when they stay apart, while the pointer is over it and from a tap or
a key, until the next or Escape, in a small card (each place a small heading, those who said none last, each name with
its own nights, muted, when not all of its place's: "Nora · Fri–Sun"; two columns when many): on a phone a row of its
own under the line; on a computer floating by its text, below its line or above it, never over it, inside the trip's
card, or in the flow when the trip's card has no room for it; a solid underline is a link leaving the card. Muted text
is a detail or an absence. A line of three people or fewer always names its units, and with three units or fewer every
line does. Otherwise a line of more than three people is "Everyone" when it is the only line, "Everyone else" when it is
more than half of everyone, and else called by its number ("5 people"). The named lines come first, by arrival, then
departure, then first name; then those called by number, by arrival; then "Everyone else"; and those who have not said
at the very bottom. Where a line stays is written when it is one or two places ("Airbnb → Scandic Holberg" for one
person's way; "Scandic Holberg 8 · Comfort Xpress 2 · 1 not said"), beside the stroke on a computer, with no heading
over it; under the name on a phone, which writes one and counts two; and counted when more ("3 places"), the count
opening the names by place; the whole is in its title and to a screen reader. When the people of a trip stay at two
places or more, two icon buttons at the top of its card, a plane ("By travel") and a bed ("By place"), show the same
people by where they stay: a line a place, the most people first and "Not said" last, the place the line's name and its
people under it (three or fewer named, more called by number, which opens them with each one's own nights when not all
of the place's, as in the card above), and one stroke over the nights anyone stays there, from the evening of the first
to the morning after the last, its ends their weekdays; someone who moves is on each place's line for their nights
there. The card keeps the view chosen for the visit. A screen reader hears the names, and the rest in words the page
does not show: each line in and out and where its people stay, and who has not said, a line called by what it is by its
people too; by place, each place, its nights and who stays there. While a card is open its row says only how many go and
who teaches ("5 going · Cédric & Christina teaching", with "· 1 maybe" after the going when someone may go), as the card
names everyone. The festival's name opens its card on the festival's line-up and prices, its own card opened in place,
and folds them away again; the next trip's card opens on who travels, its line-up folded.

A trip is on from its first day (the first member to arrive, or the festival's start when sooner) to its last (the last
to leave, or the festival's end when later): its row has a small "Now" tag before its days and is the one open, and the
head says "Now". From the day after its last, it has ended: it leaves the agenda, the sentence and the counts at the
rows' ends, and its strokes stay in the calendar, grey as the days gone by; the calendar still starts at today's month.
With every trip ended, the page says "No trips coming up." A festival cancelled, or no longer listed, stays on the page
while members still plan it, its card's words after its place ("This festival was cancelled.", "This festival is no
longer listed."): never "Now", and out of the days most people travel; in the calendar it is greyed as an ended one.

## When something fails

A page that cannot be built says so in its place ("This page could not be shown: …"), as does one whose data could not
be loaded ("Could not load the data: …"); anything else that goes wrong says so at the top of the page, with what it was
doing, and the page goes on. A request gives up after a minute. Files of two builds (the database and the summary, or
the scripts and the database: GitHub Pages' cache keeps each file up to ten minutes after a publish) put a page in place
of the whole view, saying the site is being updated; it loads the page again every minute, and after a quarter of an
hour stops and says it could not load.

## The share card and the icons

A shared link shows `public/share-card.png`, drawn from `design/share-card.html` with a map of the festivals coming up;
the icons come from `public/mark.svg`. To redraw them, run `mise run render:design` (it builds the site's database
first, and draws with the repository's Playwright); it also makes `public/loading.svg`.

A community has one address, `…/kiz-radar/c/<key>/`, its page: `public/c/<key>/index.html`, which `mise run generate`
makes from `public/index.html` (so the two never drift apart), line for line but for the head tags it has its own of
(`HEAD_TAG` in `pipeline/generate.py`), since a static host serves a page at its path, never its hash, and chat apps
read a page without its scripts. Its `<base href="../../">` (index.html's is `./`) makes every link and file of it the
site root's, under `/kiz-radar/` on GitHub Pages as at the root of the local server, and the page's Content Security
Policy lets a `<base>` of the page's own site (`base-uri 'self'`); `site/main.ts` makes the base a full address as the
page loads. The site shows the community at this address (`routeOf` in `site/routes.ts`), its period in the query
(`?from=2027-03`), and keeps it in the address bar; the tabs and every other link go to the root's views. An older link,
`#community/<key>`, shows the page and moves the address to `c/<key>/`. Its title and `og:title` are the community's
name, its description that name in one template ("Norwegians in festivals · festival plans shared on Kiz Radar",
`COMMUNITY_SAID`), its image `public/c/<key>/share.png`, a large one, its canonical address its own; no search engine
lists it. The community page's Share button gives this address. The image is a variant of the site's share card (its
mark, fonts and colours; the site's card itself is as it was): an eyebrow ("Community", by the people icon), the
community's name over a highlighter swipe, a subtitle the same for every community ("Who's going where, and when they
fly in"), and, in place of the map, an example month as the site draws one (days before today grey, today ringed by
hand, a dot under a day only travelled on), its two trips' swipes the trails of a plane over a long weekend and of a car
(the people icon, the plane and today's ring are the site's own, written as data in `pipeline/drawings.py`, whose
`card()` `design/render.cjs` gives the card; only the car is the card's); it is an example, from no data: nothing of a
community but its name is on its page or its image, so members joining and plans changing leave both as they are.
`mise run generate` makes the page from `pipeline/communities.csv`; `mise run render:design` draws the image and writes
beside it what it was drawn from, `share.json` (the name, and the digest of what draws it: `design/share-card.html`,
`design/render.cjs` and `public/mark.svg`, `DRAWN_FROM`, and the markup of the drawings it draws, `drawings.card()`, so
that a comment in `site/icons.ts` leaves the cards as they are). Both are committed, as the site's share card is. The
tests compare each `share.json` with the communities and those files (`stale_cards`), so a community renamed, or the
card's design changed, without drawing again fails them. A folder of `public/c/` that is no community's (one removed, or
renamed to another key) fails `mise run generate --check`, and `mise run generate` removes it. A page generated from
committed rows is the prototype's stopgap: a page people make is never one
([Pages people make](../concepts/user-pages.md)). The fonts, Inter and Caveat, are served from `public/fonts` under the
SIL Open Font License.
