"""Every state a data point can be in, one typed row each, and what each state means to the consumers that read it
(docs/concepts/states.md). The code's enums, the schemas' enums, the prompts' definitions, the SQL checks, the site's
words and the reference's table (docs/reference/states.md) are all built from these rows, so adding a state is one row
here.

A Point is a data point: what one instance is, what produces its states, and the point its states fall under, if
any (a genre's dance style). A State is one of them:
  criterion     what makes an instance this state, in the producers' words (and in the prompts that produce it)
  disposition   what a consumer does with it: shows it on the card, in a view, as the card's note on why it has no
                price, filters festivals by it without showing it, keeps it unshown, or waits for its owner
  wording       what a reader sees, or None where nothing is shown; {name} marks a value the site fills in
  forms         the words other surfaces show for it, by name (a role's singular, a next change in the passes view)
  owner         who acts on it, or None
  made_by       the producer of this state, when it is not the point's
  icon, link    how the site renders it: its icon (site/icons.ts), or a link to the ticket page or the passes view
  under         the state of the point's `under` point it falls under
  title         a genre: how a festival's title names it, a pattern matched as whole words, any case
  tags          a genre, a feature or a genre rule: kizomba-world's site tags that state it
  genres        a genre rule: the genres it adds

Importing this module checks every row: a missing or wrong-typed field, an unknown point, two states with one key,
a note or a filter without words, a waiting state without an owner, an `under` naming no state, or a title, a tag or a
genre on a state of another point fails here.

The code's enums of the states (ENUMS) are pipeline/enums.py, written from the rows (enums_module) so that a type
checker sees each state's name; `mise run generate:check` and Tests fail once it no longer says what the rows do.
"""

import json
import re
import textwrap
import types
from collections.abc import Iterable, Mapping
from dataclasses import field
from enum import StrEnum
from typing import TypeIs

from pydantic import ConfigDict
from pydantic.dataclasses import dataclass

from pipeline.enums import Point as PointName


class Disposition(StrEnum):
    CARD = 'card'  # the card shows it
    VIEW = 'view'  # an opened card or the passes view shows it
    NOTE = 'note'  # the card says why it shows no price
    FILTER = 'filter'  # the site filters festivals by it, and shows it nowhere else
    KEPT = 'kept'  # stored, not shown
    WAITS = 'waits'  # pending; its owner acts


class Link(StrEnum):
    PAGE = 'page'  # the festival's ticket page
    PASSES = 'passes'  # the passes view


class Counts(StrEnum):
    """What counts a role, each level within the next: a line-up's size counts its lineup roles, an artist's bookings
    its booking ones too, the calendar of where an artist is (merge_suggestions) its present ones too."""

    LINEUP = 'lineup'
    BOOKING = 'booking'
    PRESENT = 'present'


ROW = ConfigDict(strict=True, extra='forbid')  # a field of another type, or one no row has, is refused


@dataclass(frozen=True, config=ROW)
class Point:
    name: str
    enum: str  # its states' enum in pipeline/enums.py
    of: str  # what one instance is
    produced_by: str
    under: str | None = None  # the point its states fall under


@dataclass(frozen=True, config=ROW)
class State:
    point: str
    key: str
    criterion: str
    disposition: Disposition
    wording: str | None = None
    owner: str | None = None
    made_by: str | None = None
    icon: str | None = None
    link: Link | None = None
    under: str | None = None
    forms: Mapping[str, str] = field(default_factory=dict[str, str])
    title: str | None = None
    tags: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    counts: Counts | None = None  # a role's: what counts it; None, nothing (an organiser is not at their event as one)

    def __post_init__(self) -> None:
        object.__setattr__(self, 'forms', types.MappingProxyType(dict(self.forms)))
        if self.counts in {Counts.LINEUP, Counts.BOOKING} and 'doing' not in self.forms:
            # what someone booked in it is doing at a festival: a plan says it of them (plans.ts)
            raise ValueError(f'{self.point} {self.key}: a role an artist is booked in needs its doing form')


P, S = Point, State
MOST_GATEWAYS = 3  # the airports a smaller city flies to, at most (claims.Small)
CARD, VIEW, NOTE, FILTER, KEPT, WAITS = Disposition
PAGE, PASSES = Link
LINEUP, BOOKING, PRESENT = Counts

POINTS = (
    P('page_read', 'Status', 'each logged attempt to read a ticket page', 'tickets_reading.attempt'),
    P(
        'layout_fault',
        'LayoutFault',
        'each fault a read finds with its recipe (page_read layout_broken)',
        'tickets_reading',
    ),
    P(
        'repair',
        'Repair',
        "each attempt to repair a ticket site's recipe, or to write one for a new site (tickets/repairs/)",
        'tickets_repair',
    ),
    P('repair_refusal', 'RepairRefusal', 'each reason the check refuses a candidate recipe', 'tickets_repair.check'),
    P(
        'repair_change',
        'RepairChange',
        'each change a candidate recipe makes that the person accepting it sees',
        'tickets_repair.check',
    ),
    P(
        'derived',
        'Derived',
        "each measure of whether code alone can write a ticket site's recipe from one page's tickets "
        '(tickets/derived.csv)',
        'derive',
    ),
    P('unreadable', 'Unreadable', 'a ticket site no recipe can read, by why', 'the repair answer'),
    P(
        'call_cause',
        'CallCause',
        "each call that gave no answer, by what kept it from one (pipeline/calls.py); a ticket page's own failures "
        'are page_read states',
        'calls',
    ),
    P(
        'sales',
        'Sales',
        'a festival with no full link to its ticket page, as an agent found it (tickets/pages.csv)',
        'tickets.py page --state',
    ),
    P('ticket', 'Ticket', 'each ticket of a read ticket page', 'the first read; tickets_store.unread_keys'),
    P('skip_reason', 'SkipReason', 'each ticket a first read skips', 'the first read'),
    P('pass_kind', 'PassKind', 'each pass a festival sells', 'the prices pass; the first read'),
    P(
        'style',
        'Style',
        'a dance style: of a festival, by its genres, or the one a pass is limited to (null: all the '
        "festival's styles)",
        'prices.styles; the prices pass; the first read',
    ),
    P('people', 'People', 'each pass, by how many people one price is for', 'prices.people, from group_size and kind'),
    P('fee', 'Fee', 'each price tier, by its booking fee', 'the prices pass; the first read'),
    P('re_read', 'Recheck', 'a festival with a first read, by when its page is read again', 'tickets_store.recheck'),
    P('first_read', 'FirstRead', 'a festival, by whether it needs a (new) first read', 'tickets_state.why_first_read'),
    P('answer', 'AnswerState', "a festival's answer of one extraction pass", 'answers.state'),
    P(
        'waits_for',
        'Waiting',
        'each festival, by what its prices from its ticket page wait for',
        'tickets_state.waiting, in tickets/status.csv',
    ),
    P('price', 'Price', 'each festival, by what its card can say of its price', 'prices.price_state, in price_status'),
    P('tier_today', 'TierToday', "a pass's price on the day it is viewed", 'pricing.ts tierNow'),
    P(
        'card_price',
        'CardPrice',
        'a priced festival, by what its card says on the day it is viewed',
        'pricing.ts cardPrice',
    ),
    P(
        'genre',
        'Genre',
        'each dance genre a festival covers',
        'the rooms-genres pass; the genre rules; the site tags',
        under='style',
    ),
    P('genre_rule', 'GenreRule', 'a genre the rules add', 'load_extract'),
    P('source', 'Source', 'where a genre or feature row comes from', 'load_extract'),
    P('pass_source', 'PassSource', "where a festival's passes come from", 'load_extract'),
    P('room_kind', 'RoomKind', 'each room a description lists', 'the rooms-genres pass'),
    P('feature', 'Feature', 'each feature of a festival', 'the extract pass'),
    P('role', 'Role', 'each artist named in a description', 'the extract pass'),
    P('artist_kind', 'ArtistKind', 'each artist', 'resolve_artists'),
    P('home_basis', 'HomeBasis', "an artist's home country, by how it is known", 'build_site_db'),
    P('merge_decision', 'MergeDecision', 'each artist merge reviewed', 'the merge review; a merge claim'),
    P('merge_reason', 'MergeReason', 'each pair of artists that may be one, for the merge review', 'resolve_artists'),
    P(
        'suggestion_countries',
        'SuggestionCountries',
        'each merge suggestion, by the countries line-ups state for its two artists',
        'merge_suggestions',
    ),
    P(
        'suggestion_calendar',
        'SuggestionCalendar',
        'each merge suggestion, by where and when its two artists are booked',
        'merge_suggestions',
    ),
    P('via', 'Via', 'each appearance of an artist at an event (artist_events)', 'resolve_artists; build_site_db'),
    P('listing', 'Listing', 'each festival, by whether the site it comes from still lists it', 'scrape'),
    P(
        'phase',
        'Phase',
        "each festival, by where it stands on the visitor's day: to come, on now, over, cancelled or no longer listed",
        'build_site_db event_rows',
    ),
    P('event_source', 'EventSource', "the site a festival's listing comes from (source_ids)", 'scrape'),
    P(
        'plan',
        'Plan',
        'each plan someone shares (pipeline/plans.csv), and each a community’s manager adds for someone (seeded.csv)',
        'pipeline/plans.csv; pipeline/seeded.csv',
    ),
    P('next_change', 'NextChange', "a pass's next price change on the day it is viewed", 'pricing.ts nextChange'),
    P('hotel', 'Hotel', 'each pass, by whether its price includes a hotel', 'the prices pass; the first read'),
    P('claim_source', 'ClaimSource', 'the channel a claim comes by, the earlier the higher its priority', 'claims'),
    P('claim', 'ClaimState', 'each claim, by whether it decides its subject', 'resolve_artists'),
    P(
        'model',
        'Model',
        'each Claude model the pipeline asks, which spend.PRICES prices',
        'ask; tickets; tickets_repair; merge review',
    ),
    P('fare_mode', 'FareMode', 'each fare search, by the flights it asks for', 'fares'),
    P('fare_vendor', 'FareVendor', 'each fare search, by whom it asks', 'fares'),
    P('fare_outcome', 'FareOutcome', 'each fare search, by what it found', 'fares'),
    P('fare_ticket', 'FareTicket', 'each offer of a fare search, by the tickets it is booked on', 'fares'),
    P(
        'fare_standing',
        'FareStanding',
        'each festival trip (an airport, and the days out and back), by what its searches from home say of its fare',
        'fare_trips standing',
    ),
    P(
        'fare_family',
        'FareFamily',
        "each pair of searches (home's and another city's of one trip), by the flight home's fare takes",
        'fare_accuracy',
    ),
    P(
        'city_tier',
        'CityTier',
        'each festival city, by the airports its decision says it flies to (a city claim)',
        'claims',
    ),
    P(
        'ground_mode',
        'GroundMode',
        'each vehicle a trip by public transport from an airport into a festival city takes, as Transitous names it',
        'measure',
    ),
    P(
        'trip_start',
        'TripStart',
        'where at an airport a measured trip by public transport into a festival city starts',
        'measure',
    ),
)

ROWS: tuple[State, ...] = (
    # ---- ticket pages
    S(
        'page_read',
        'read',
        'the page loaded and the recipe found every ticket row, each with its key, name, price, amount and currency',
        KEPT,
    ),
    S(
        'page_read',
        'refused',
        'no rows and an HTTP error, or the page would not load',
        WAITS,
        owner='the next run; after three in a row, an agent in a session',
    ),
    S(
        'page_read',
        'empty',
        'none is listed now: the site answered a list of its tickets and it is empty, or a page of a site that hides '
        "its sold-out tickets shows none (elsewhere a page's rows can't say so, as a recipe that finds none may be "
        'broken)',
        KEPT,
    ),
    S(
        'page_read',
        'unreachable',
        'the address could not be reached: the connection was reset or timed out, or the host is unknown',
        WAITS,
        owner='the next run; after three in a row, an agent in a session',
    ),
    S(
        'page_read',
        'closed',
        "the page shows no ticket rows and says its sales are closed or suspended, in words its recipe's closed "
        'pattern matches',
        KEPT,
    ),
    S('derived', 'same', "the recipe code wrote reads the page's tickets as the site's own recipe did", KEPT),
    S('derived', 'other_id', "it reads the same tickets, but takes each one's id from another place", KEPT),
    S('derived', 'field_missing', "it finds the tickets' rows, but a field is missing or reads something else", KEPT),
    S('derived', 'not_on_page', 'the name or the price of a ticket is not written in one place of the page', KEPT),
    S('derived', 'no_rows', "no selector gives the tickets' rows and nothing else", KEPT),
    S('derived', 'no_browser', "the site's tickets come from an API, so no browser opened a page", KEPT),
    S('derived', 'copy_differs', "the page's copy does not read by the site's own recipe as the page did", KEPT),
    S('derived', 'out_of_time', 'the measure did not end in the time it has', KEPT),
    S('derived', 'failed', "the measure failed, as the run's log says", KEPT),
    S('call_cause', 'checker', "the answer failed the checker twice, the second time with the checker's lines", KEPT),
    S('call_cause', 'truncated', 'the answer stopped before its end (stop_reason other than end_turn)', KEPT),
    S(
        'call_cause',
        'transient',
        'the service was busy or unreachable for now: a timeout, a lost connection, HTTP 429 or 5xx',
        KEPT,
    ),
    S(
        'call_cause',
        'structural',
        'the call cannot succeed as made: any other HTTP error (a bad key, a malformed request), a reply of '
        'another shape, or no browser to read with; the run stops calling',
        KEPT,
    ),
    S(
        'call_cause',
        'budget',
        "the month's budget for Claude (pipeline/spend.py), or what one question may cost, is spent; the run stops "
        'calling',
        KEPT,
    ),
    S(
        'page_read',
        'layout_broken',
        "the recipe's selectors fail, no rows on a site that shows its sold-out tickets, two rows with one key, a row "
        'without its key, name, price, amount or currency, or a currency symbol of several the recipe does not settle',
        WAITS,
        owner='agent: fix the recipe',
    ),
    S('layout_fault', 'selector_error', "the recipe's selectors or patterns fail on the page that loaded", KEPT),
    S('layout_fault', 'no_widget', "the page shows no ticket widget where the recipe's widget pattern looks", KEPT),
    S('layout_fault', 'no_tickets', 'the event id or the list of tickets is not where the API recipe looks', KEPT),
    S('layout_fault', 'no_rows', 'no ticket rows, on a site that shows its sold-out tickets', KEPT),
    S(
        'layout_fault',
        'row_refused',
        'a row lacks its key, name, price, amount or currency, or holds a value its record refuses',
        KEPT,
    ),
    S('layout_fault', 'symbol_unsettled', 'a row shows a currency symbol of several the recipe does not settle', KEPT),
    S('layout_fault', 'not_a_number', 'a fee or second price it found is not a number', KEPT),
    S('layout_fault', 'duplicate_key', 'two rows have one key', KEPT),
    S(
        'layout_fault',
        'address_elsewhere',
        "the address its widget or its API builds is not https, or is on none of the recipe's hosts",
        KEPT,
    ),
    S(
        'repair',
        'proposed',
        "a candidate passed the check on the snapshots of the site's pages",
        WAITS,
        owner='admin: accept it (tickets recipe accept) or refuse it (tickets recipe refuse)',
    ),
    S(
        'repair',
        'accepted',
        "a person accepted the candidate, and its live reads of the site's pages passed the check",
        KEPT,
    ),
    S('repair', 'refused', 'the check refused a draft; a repair that waits for a person still waits', KEPT),
    S(
        'repair',
        'rejected',
        'a person refused the repair that waited for them, or its live reads failed the check as they accepted it',
        KEPT,
    ),
    S(
        'repair',
        'unreadable',
        'the answer is that no recipe can read the site, with words of its pages that show why',
        WAITS,
        owner="admin: write the site's claim, or refuse it (tickets recipe refuse)",
    ),
    S(
        'repair',
        'no_verdict',
        'models were asked and paid for, and no draft could be checked: none was given, a page was not read by two of '
        'them, the part of the pages to draft from was not found, or the pages kept cannot answer the draft',
        KEPT,
    ),
    S(
        'repair',
        'disputed',
        'no two of the models asked say the same of what a page shows, so nothing was drafted',
        KEPT,
    ),
    S('repair_refusal', 'invalid', 'its record refuses the candidate recipe', KEPT),
    S('repair_refusal', 'other_site', 'it names another site than the recipe it repairs', KEPT),
    S('repair_refusal', 'hosts_dropped', 'it leaves out a host of the recipe it repairs', KEPT),
    S('repair_refusal', 'hosts_taken', "it adds a host that another site's recipe, or a site claim, has", KEPT),
    S('repair_refusal', 'too_long', 'reading a page by it took longer than a read may, and was stopped', KEPT),
    S(
        'repair_refusal',
        'not_read',
        'a page of the site, which answered, gives no rows by it, and is neither a page that lists none nor a closed '
        'one',
        KEPT,
    ),
    S('repair_refusal', 'price_unquoted', "a row's amount is no number its price shows", KEPT),
    S('repair_refusal', 'sold_out_dropped', 'it drops the sold-out field of the recipe it repairs', KEPT),
    S(
        'repair_refusal',
        'symbols_changed',
        'it settles currency symbols otherwise than the recipe it repairs, where no read failed on one',
        KEPT,
    ),
    S(
        'repair_refusal',
        'closed_matches',
        'its closed pattern matches the text of a page that has tickets',
        KEPT,
    ),
    S('repair_refusal', 'disagrees', 'it reads a page otherwise than the page is stated to show', KEPT),
    S('repair_refusal', 'quote_absent', "an unreadable answer's words are on none of the site's pages", KEPT),
    S('repair_refusal', 'person', 'a person refused it', KEPT),
    S('repair_change', 'ticket_changed', 'a ticket reads otherwise than in its latest read', KEPT),
    S(
        'repair_change',
        'money_unread',
        "a ticket's text shows amounts of money that are not its price, its fee, what a buyer pays or its second price",
        KEPT,
    ),
    S('repair_change', 'tickets_gone', 'tickets of its latest read are not on the page', KEPT),
    S('repair_change', 'new_tickets', 'the page has tickets its latest read has not', KEPT),
    S(
        'repair_change',
        'keys_all_new',
        'the candidate reads none of the tickets the latest read saw: a new set of tickets, or the wrong '
        'part of the page — the person judges from the names',
        KEPT,
    ),
    S('repair_change', 'lists_none', 'the page reads as closed or as listing no tickets, as it did not before', KEPT),
    S(
        'repair_change',
        'setting_changed',
        'a setting of the recipe, other than where its rows and fields are, differs from the recipe it repairs',
        KEPT,
    ),
    S('repair_change', 'new_site', 'the site has no recipe yet, so no read to compare with', KEPT),
    S(
        'unreadable',
        'human_check',
        'its pages answer with a check that a visitor is human, which is not to be bypassed',
        KEPT,
    ),
    S(
        'unreadable',
        'visitor_currency',
        "its prices are shown in the visitor's currency, which changes between loads",
        KEPT,
    ),
    S('unreadable', 'price_images', 'its prices are images', KEPT),
    S('unreadable', 'no_ticket_ids', 'its page gives its tickets no ids', KEPT),
    S('sales', 'shop', 'a page sells them online: page is that page', KEPT),
    S('sales', 'not_yet', 'sales are announced but not open ("coming soon", "TBA")', KEPT, owner='organiser'),
    S('sales', 'offline', 'by message, e-mail, a form then payment, a bank transfer or an agency', KEPT),
    S('sales', 'closed', 'its sales or registrations are closed', KEPT),
    S(
        'sales',
        'none_found',
        "a search of the festival's links and the web found no ticket page",
        KEPT,
        owner='agent: once its links change',
    ),
    S('ticket', 'in_tier', 'the first read puts it in a tier of a pass', VIEW),
    S('ticket', 'skipped', 'the first read skips it, with its reason', KEPT),
    S(
        'ticket',
        'unread',
        'the page shows it and the first read neither puts it in a tier nor skips it',
        WAITS,
        'The ticket page has more tickets than shown here',
        "the next run's first read",
    ),
    # ---- what a first read leaves out, and the prices pass too: no reason fits a pass
    S('skip_reason', 'room', 'a hotel room, a bed or a camping place sold apart from a pass', KEPT),
    S('skip_reason', 'class', 'a single class, workshop or private lesson, even one called a masterclass', KEPT),
    S('skip_reason', 'competition', 'a competition entry', KEPT),
    S('skip_reason', 'merchandise', 'merchandise: a T-shirt, a fan, a bag', KEPT),
    S('skip_reason', 'food_drink', 'a meal, a dinner or drinks sold on their own', KEPT),
    S('skip_reason', 'excursion', 'an excursion, a tour, a shuttle or a transfer sold on its own', KEPT),
    S('skip_reason', 'fee', 'a fee sold as an item of its own: a name change, a surcharge, a booking fee', KEPT),
    S('skip_reason', 'deposit', 'a deposit, an advance payment or an instalment on a pass (a bootcamp included)', KEPT),
    S(
        'skip_reason',
        'discount',
        'a discount that is no price of its own: for groups, students, members or a promo code',
        KEPT,
    ),
    S('skip_reason', 'donation', 'a donation, or a ticket that only supports the festival', KEPT),
    S(
        'skip_reason',
        'not_public',
        'a ticket not sold to the public: for guests, artists, staff, helpers or volunteers',
        KEPT,
    ),
    S('skip_reason', 'no_amount', 'a price with no amount ("€…", "TBA")', KEPT),
    # ---- passes
    S(
        'pass_kind',
        'full',
        "all the festival's workshops and all its parties, for the whole festival. An early-bird, "
        'blind or VIP-free "full pass" is still `full`; so is a "full pass" with a few small extras '
        '(a welcome drink).',
        VIEW,
        'Full pass',
    ),
    S(
        'pass_kind',
        'party',
        'the parties or socials only, for the whole festival, no workshops. A "Dance Pass" sold '
        "beside the festival's full pass is `party` unless the description says it includes "
        'workshops.',
        VIEW,
        'Party pass',
    ),
    S(
        'pass_kind',
        'day',
        'one day or one night only (workshops, parties, or both); a ticket to one party, a pre-party say, is one.',
        VIEW,
        'Day pass',
    ),
    S('pass_kind', 'workshop', 'workshops only, no parties.', VIEW, 'Workshop pass'),
    S(
        'pass_kind',
        'package',
        'a pass sold together with a hotel room, meals, transfers or excursions, as one price.',
        VIEW,
        'Package',
    ),
    S(
        'pass_kind',
        'other',
        'anything else that is sold as a pass: VIP passes that add perks or classes to the full '
        'pass, bootcamps and masterclass series (several classes sold as one), passes that cover two '
        "festivals, passes priced by the buyer's country.",
        VIEW,
        'Pass',
    ),
    S('style', 'kizomba', 'kizomba, or one of the styles of its family, or a mix of them', VIEW, 'Kizomba'),
    S('style', 'zouk', 'zouk, Brazilian zouk included', VIEW, 'Zouk'),
    S('style', 'bachata', 'bachata', VIEW, 'Bachata'),
    S('style', 'salsa', 'salsa', VIEW, 'Salsa'),
    S('style', 'other', 'any other dance style', VIEW, 'Other style'),
    S('people', 'one', 'group_size 1, or none stated for a pass other than a package', VIEW),
    S('people', 'couple', 'group_size 2', VIEW, 'for a couple'),
    S('people', 'group', 'group_size 3 or more', VIEW, 'for {n}'),
    S('people', 'per_room', 'none stated for a package: priced per room', VIEW),
    S('fee', 'none', 'no booking fee stated', VIEW),
    S('fee', 'included', 'the amount includes a booking fee the source states', VIEW, 'incl. {fee} fee'),
    # ---- reading again, first reads, answers
    S(
        're_read',
        'dated',
        'every tier on sale has an end date and none is limited to a number of tickets: read again '
        'once its last date has passed',
        KEPT,
    ),
    S('re_read', 'monthly', 'any other: read again on every monthly run', KEPT),
    S(
        'first_read',
        'not_needed',
        "no first read, and the description's prices answer gives the pass a card prices a price dated today or later",
        KEPT,
    ),
    S(
        'first_read',
        'none',
        "no first read, and the description's prices answer gives the pass a card prices no dated price",
        WAITS,
        owner='the next run, once its page has a recipe',
    ),
    S(
        'first_read',
        'past',
        "no first read, the description's prices answer gives the pass a card prices no dated price, and the "
        'festival is over: no run reads its page any more',
        KEPT,
    ),
    S(
        'first_read',
        'awaits_answer',
        "no first read, and the description's prices answer is not to the current prompt yet",
        WAITS,
        owner="the next run's prices pass",
    ),
    S(
        'first_read',
        'current',
        'a first read to the current prompt, of the current description and ticket page, knowing every ticket',
        KEPT,
    ),
    S(
        'first_read',
        'redo_prompt',
        'the first read follows another prompt than the current one',
        WAITS,
        owner='the next run',
    ),
    S('first_read', 'redo_description', 'the description changed since the first read', WAITS, owner='the next run'),
    S(
        'first_read',
        'redo_festival',
        "the festival's title, dates, country or dance styles changed since the first read",
        WAITS,
        owner='the next run',
    ),
    S('first_read', 'redo_page', 'the ticket page changed since the first read', WAITS, owner='the next run'),
    S('first_read', 'redo_unread', 'the page shows tickets the first read does not know', WAITS, owner='the next run'),
    S(
        'first_read',
        'disputed',
        'a first read is needed, and no two of the models agreed on it (tickets/disputed/)',
        WAITS,
        owner='agent: settle it',
    ),
    S('answer', 'none', 'the festival has no answer of the pass', WAITS, owner='the next run'),
    S(
        'answer',
        'current',
        'its answer answered the current prompt and the message the festival would be asked with today',
        KEPT,
    ),
    S(
        'answer',
        'stale',
        'its answer answered another prompt, or another message: the festival changed since (its description, title, '
        'dates or country, or for the prices pass the styles its genres give); it is not loaded until asked again',
        WAITS,
        owner='the next run',
    ),
    S(
        'waits_for',
        'page',
        'no known ticket page: kizomba-world cut its link short, gave none, or gave links to no ticket shop',
        WAITS,
        owner='agent: find the page',
    ),
    S('waits_for', 'recipe', 'its ticket page is on a site with no recipe', WAITS, owner='agent: write the recipe'),
    S(
        'waits_for',
        'recipe_fix',
        'its latest read broke the recipe: the page no longer fits it',
        WAITS,
        owner='agent: fix the recipe',
    ),
    S(
        'waits_for',
        'recipe_review',
        'a candidate recipe for its site, or an answer that no recipe can read the site, waits for a person',
        WAITS,
        owner='admin: accept or refuse it',
    ),
    S('waits_for', 'session', 'its reads keep failing', WAITS, owner='agent: read it in a session'),
    S('waits_for', 'agent', 'no two models agreed on its first read', WAITS, owner='agent: settle it'),
    S('waits_for', 'sales_open', 'its sales are announced but not open', WAITS, owner='organiser'),
    S(
        'waits_for',
        'nothing',
        'nothing: its prices are read, or it needs no first read, sells offline, has closed its '
        'sales, is over, or a site claim says so (pipeline/claims.py)',
        KEPT,
    ),
    # ---- what a card says of a festival's price
    S(
        'price',
        'priced',
        'its passes include the one a card prices: a full pass for one person, or a package with a hotel for one',
        CARD,
    ),
    S(
        'price',
        'other_passes_only',
        'it has passes, none of them the one a card prices',
        NOTE,
        'No full pass price',
        link=PASSES,
    ),
    S(
        'price',
        'page_unread',
        'no passes; its ticket page is known and its prices are not read yet',
        NOTE,
        'Prices on the ticket page',
        link=PAGE,
    ),
    S(
        'price',
        'page_empty',
        'no passes; its ticket page, read, lists no tickets now',
        NOTE,
        'No tickets listed yet',
        link=PAGE,
        owner='the next run',
    ),
    S(
        'price',
        'not_yet',
        'no passes; its sales are announced but not open',
        NOTE,
        'Tickets not on sale yet',
        'organiser',
    ),
    S(
        'price',
        'offline',
        'no passes; it sells by message, e-mail, a form or a bank transfer',
        NOTE,
        'Tickets by message or form, no price online',
    ),
    S(
        'price',
        'closed',
        'no passes; its sales are closed, as an agent found or its ticket page says',
        NOTE,
        'Ticket sales closed',
    ),
    S(
        'price',
        'none_found',
        'no passes; a search found no ticket page',
        NOTE,
        'No price published',
        'agent: once its links change',
    ),
    S(
        'price',
        'not_looked',
        'no passes, and no ticket page known yet',
        NOTE,
        'No price published',
        'agent: find the page',
    ),
    S('tier_today', 'now', 'a tier applies today and is not sold out: the cheapest of them', VIEW, '{price}'),
    S('tier_today', 'from', 'several undated tiers apply today', VIEW, 'from {price}'),
    S('tier_today', 'next', 'none applies yet: the first one to come', VIEW, '{price}'),
    S('tier_today', 'sold_out', 'every tier is sold out', VIEW, 'sold out'),
    S(
        'tier_today',
        'ended',
        'every dated tier has ended, and there is no door price',
        VIEW,
        forms={'all': 'No passes on sale any more.'},
    ),
    S(
        'card_price',
        'full_pass',
        'the card prices a full pass, at its tier today',
        CARD,
        'Full pass {price}',
        forms={'with_flight': 'With the flight: about {sum}'},
    ),
    S(
        'card_price',
        'package',
        'the card prices a package with a hotel, at its tier today',
        CARD,
        'Package with hotel {price}',
        forms={'with_flight': 'With the flight: about {sum}, hotel included'},
    ),
    S('card_price', 'sold_out', "the priced pass's tiers are all sold out", CARD, '{pass} sold out'),
    S(
        'card_price',
        'ended',
        "the festival is over, cancelled or no longer listed, or the priced pass's dated tiers have all ended",
        NOTE,
        'Prices no longer listed',
        'organiser',
    ),
    # ---- genres, features, roles: the extraction passes' definitions
    S(
        'genre',
        'kizomba',
        'Kizomba (traditional / sensual kizomba)',
        CARD,
        'Kizomba',
        under='kizomba',
        title=r'\bkizomba\b',
        tags=('Kizomba',),
    ),
    S('genre', 'semba', 'Semba', CARD, 'Semba', under='kizomba', title=r'\bsemba\b', tags=('Semba',)),
    S(
        'genre',
        'urbankiz',
        'Urban Kiz / Urbankiz / Kizomba fusion',
        CARD,
        'Urban Kiz',
        under='kizomba',
        title=r'\burban\s*kiz\b',
        tags=('Urbankiz',),
    ),
    S('genre', 'tarraxo', 'Tarraxo', CARD, 'Tarraxo', under='kizomba', title=r'\btarraxo\b', tags=('Tarraxo',)),
    S('genre', 'tarraxinha', 'Tarraxinha', CARD, 'Tarraxinha', under='kizomba', title=r'\btarraxinha\b'),
    S('genre', 'douceur', 'Douceur', CARD, 'Douceur', under='kizomba', title=r'\bdouceur\b'),
    S(
        'genre',
        'kompa',
        'Kompa / Konpa / Kompas',
        CARD,
        'Kompa',
        under='other',
        title=r'\bkompas?\b|\bkonpa\b',
        tags=('Kompa',),
    ),
    S(
        'genre',
        'zouk',
        'Zouk (including Brazilian zouk and ghetto zouk)',
        CARD,
        'Zouk',
        under='zouk',
        title=r'\bzouk\b',
        tags=('Zouk',),
    ),
    S(
        'genre',
        'bachata',
        'Bachata (any style)',
        CARD,
        'Bachata',
        under='bachata',
        title=r'\bbachata\b',
        tags=('Bachata',),
    ),
    S('genre', 'salsa', 'Salsa (any style)', CARD, 'Salsa', under='salsa', title=r'\bsalsa\b', tags=('Salsa',)),
    S('genre', 'afro', 'Afro dances: afrobeats, afro house, afro dance', CARD, 'Afro', under='other'),
    S('genre', 'reggaeton', 'Reggaeton', CARD, 'Reggaeton', under='other', title=r'\breggaet[oó]n\b'),
    S('genre', 'kuduro', 'Kuduro', CARD, 'Kuduro', under='other', title=r'\bkuduro\b'),
    S('genre', 'other', 'Any other dance genre; give its name in genre_as_written', KEPT, under='other'),
    S(
        'genre_rule',
        'sbk',
        '"SBK" anywhere in the title or description: the genres it names',
        KEPT,
        tags=('SBK',),
        genres=('salsa', 'bachata', 'kizomba'),
    ),
    S('genre_rule', 'title', 'a genre named as a whole word in the title', KEPT),
    S('source', 'description', "the festival's description, by an extraction pass or a rule", KEPT),
    S('source', 'site_tag', "kizomba-world's own tag", KEPT),
    S(
        'pass_source',
        'description',
        "the prices pass, from the festival's description",
        VIEW,
        'Prices as the festival lists them.',
        forms={'link': 'The festival on kizomba-world'},
    ),
    S(
        'pass_source',
        'ticket_page',
        'its ticket page, read by pipeline/tickets.py',
        VIEW,
        'Prices from the festival’s ticket page, as of {day}.',
        forms={
            'reseller': 'Prices from {reseller}, a reseller selling at its own prices, as of {day}.',
            'link': 'The ticket page',
        },
    ),
    S('room_kind', 'party', 'a party room or dance floor', KEPT),
    S('room_kind', 'class', 'a class room', KEPT),
    S('room_kind', 'unspecified', 'a room the description does not say the use of', KEPT),
    # features in the order a card shows them: the first three on it, the rest once it is open
    S(
        'feature',
        'promo_code',
        'a promo code of ours (pipeline/promo_codes.csv)',
        CARD,
        'Promo code',
        made_by='build_site_db',
        icon='tag',
    ),
    S(
        'feature',
        'all_levels_beginners',
        'Suitable for all levels or explicitly welcomes beginners',
        CARD,
        'Beginner-friendly',
        icon='sprout',
    ),
    S('feature', 'taxi_dancers', 'Taxi dancers are present', CARD, 'Taxi dancers', icon='hand-heart'),
    S(
        'feature',
        'accommodation_included',
        'A pass or package includes the accommodation',
        CARD,
        'Hotel package',
        icon='bed-double',
    ),
    S(
        'feature',
        'group_deals',
        'a full, party or package pass for two people or more',
        CARD,
        'Couple & group deals',
        made_by='build_site_db',
        icon='users',
        link=PASSES,
    ),
    S('feature', 'meals_included', 'Meals are included in a pass or package', CARD, 'Meal package', icon='utensils'),
    S(
        'feature',
        'transfers_shuttle',
        'Shuttles or transfers (airport, station, between venues)',
        CARD,
        'Airport shuttle',
        icon='bus',
    ),
    S('feature', 'pool_party', 'A pool party', CARD, 'Pool party', icon='waves', tags=('Pool Party',)),
    S('feature', 'beach_party', 'A beach party', CARD, 'Beach party', icon='sun', tags=('Beach Party',)),
    S('feature', 'boat_party', 'A boat party', CARD, 'Boat party', icon='sailboat', tags=('Boat Party',)),
    S('feature', 'cruise', 'The event takes place on a cruise ship', CARD, 'Cruise', icon='ship', tags=('Cruise',)),
    S('feature', 'live_music', 'Live music: a band, singer or concert', CARD, 'Live music', icon='music'),
    S(
        'feature',
        'bootcamp_intensive',
        'A bootcamp, intensive or long training course',
        CARD,
        'Bootcamp',
        icon='dumbbell',
    ),
    S(
        'feature',
        'competition',
        'Any competition: battle, contest, Jack & Jill, championship, competition',
        CARD,
        'Competition',
        icon='trophy',
        tags=('Competition',),
    ),
    S('feature', 'camping', 'Camping, bungalows or campsite accommodation', CARD, 'Camping', icon='tent'),
    S('feature', 'masterclass', 'Masterclasses', VIEW, 'Masterclass', icon='graduation-cap'),
    S('feature', 'private_classes', 'Private lessons are offered', VIEW, 'Private classes', icon='circle-user'),
    S('feature', 'shows', 'Shows or performances by artists', VIEW, 'Shows', icon='sparkles'),
    S(
        'feature',
        'themed_parties',
        'Themed nights or parties with a dress theme (e.g. white party, Halloween night)',
        VIEW,
        'Themed parties',
        icon='party-popper',
    ),
    S('feature', 'pre_party', 'A pre-party before the main event', VIEW, 'Pre-party', icon='moon'),
    S('feature', 'after_party', 'An after-party', VIEW, 'After-party', icon='moon'),
    S('feature', 'day_socials', 'Daytime socials or afternoon parties', VIEW, 'Day socials', icon='sunrise'),
    S(
        'feature',
        'partner_hotel',
        'A partner or recommended hotel, or a negotiated hotel rate, without the accommodation being part of the pass',
        VIEW,
        'Partner hotel',
        icon='hotel',
    ),
    S('feature', 'multiple_rooms', 'More than one dance room or dance floor', VIEW, 'Several rooms', icon='door-open'),
    S('feature', 'adults_only', 'Restricted to adults (18+)', VIEW, '18+ only', icon='circle-user'),
    # near-universal, or no reason to choose a festival
    S(
        'feature',
        'all_in_one',
        'The parties take place in the hotel where dancers are invited to stay (event and '
        'accommodation in the same venue)',
        FILTER,
        'All-in-one hotel',
        forms={'compared': 'The parties are in the hotel'},
        icon='bed-double',
        tags=('All in One',),
    ),
    S('feature', 'workshops', 'Dance classes or workshops are part of the event', KEPT),
    S('feature', 'dress_code', 'A dress code is stated', KEPT),
    S(
        'role',
        'teacher',
        "Teachers, instructors, and the 'artists' line-up of a festival (in this scene, the teaching "
        'couples and solo teachers)',
        VIEW,
        'Teachers',
        forms={'singular': 'Teacher', 'pair': 'Teaching couple', 'doing': 'teaching'},
        counts=LINEUP,
    ),
    S('role', 'dj', 'DJs', VIEW, 'DJs', forms={'singular': 'DJ', 'doing': 'playing'}, counts=LINEUP),
    S(
        'role',
        'performer',
        'Singers, bands, musicians, show dancers and guest dancers who perform rather than teach',
        VIEW,
        'Performers',
        forms={'singular': 'Performer', 'pair': 'Performing couple', 'doing': 'performing'},
        counts=BOOKING,
    ),
    S(
        'role',
        'mc',
        'MCs, hosts, presenters of the event',
        VIEW,
        'MCs',
        forms={'singular': 'MC', 'doing': 'hosting'},
        counts=BOOKING,
    ),
    S(
        'role',
        'organiser',
        'The school, association, company or person organising the event',
        VIEW,
        'Organised by',
        forms={'singular': 'Organiser'},
    ),
    S('role', 'media', 'Photographers, videographers, media teams', KEPT, counts=PRESENT),
    S('role', 'crew', 'Named teams that serve the dancers: taxi-dancer teams, host teams', KEPT, counts=PRESENT),
    S('artist_kind', 'person', 'one person', VIEW, 'People', forms={'singular': 'Artist'}),
    S('artist_kind', 'couple', 'two people booked together', VIEW, 'Couples', forms={'singular': 'Couple'}),
    S('artist_kind', 'group', 'a band, a dance company or a team', KEPT),
    S('artist_kind', 'organisation', 'a school, an association or a company', KEPT),
    S('home_basis', 'given', 'given by a home claim (pipeline/claims.py)', VIEW, 'Home country added by hand.'),
    S(
        'home_basis',
        'stated',
        'the one country stated most often next to their name in line-ups (each festival once)',
        VIEW,
        'Home country as stated in line-ups.',
    ),
    S(
        'home_basis',
        'contested',
        'line-ups state several countries next to their name, none more often than the others: no home is shown',
        VIEW,
        'Line-ups name several countries for them, none more often.',
    ),
    S('merge_decision', 'merge', 'two records are one artist', KEPT),
    S('merge_decision', 'separate', 'two records are different artists', KEPT),
    S('merge_decision', 'unsure', 'the review could not tell', WAITS, owner='agent: decide'),
    S(
        'merge_reason',
        'same name, different keys',
        'two person keys with one name (a DJ and a dancer, solo and in a couple, or in two couples), sharing a'
        ' stated country or a partner',
        KEPT,
    ),
    S(
        'merge_reason',
        'first words of the other',
        'the shorter name is the first words of the longer, the pair sharing a stated country or a partner',
        KEPT,
    ),
    S(
        'merge_reason',
        'same partner, shortened name',
        'the two dance with one partner, and one name begins with the other',
        KEPT,
    ),
    S(
        'merge_reason',
        'similar spelling',
        'names spelled alike (resolve_artists.SIMILAR), sharing a stated country or a partner; or, both of several'
        ' words, sharing an event country',
        KEPT,
    ),
    S(
        'merge_reason',
        'single name, several countries',
        'one single-word key, two of whose mentions state countries they do not share: it may be several people',
        KEPT,
    ),
    S(
        'merge_reason',
        'couples with matching names',
        "two couples whose members' names are spelled alike, member by member",
        KEPT,
        made_by='merge_suggestions',
    ),
    S('suggestion_countries', 'unknown', 'line-ups state no country for one of the two', KEPT),
    S('suggestion_countries', 'same', 'line-ups state a country for both that they share', KEPT),
    S('suggestion_countries', 'different', 'line-ups state countries for both, and they share none', KEPT),
    S('suggestion_calendar', 'same line-up', 'both are named in one line-up, in one role', KEPT),
    S('suggestion_calendar', 'clash', 'both are booked at short events in different cities at the same time', KEPT),
    S('suggestion_calendar', 'shared circuit', 'both are booked in one city, or by one organiser', KEPT),
    S('suggestion_calendar', 'no clash', 'none of these', KEPT),
    S('via', 'direct', 'the artist is named in the line-up', KEPT),
    S('via', 'member', 'a couple or group the artist is in is named in the line-up', KEPT),
    S('phase', 'ahead', 'listed, not cancelled, and not begun by the day it is seen from', KEPT),
    S(
        'phase',
        'on',
        'listed, not cancelled, and between its first and its last day, both included, on the day it is seen from',
        CARD,
        'On now',
    ),
    S(
        'phase',
        'ended',
        'listed, not cancelled, and over by the day it is seen from',
        CARD,
        'This festival has taken place.',
    ),
    S('phase', 'cancelled', 'listed, and cancelled', CARD, 'This festival was cancelled.'),
    S('phase', 'gone', 'no longer listed: the card says so as its listing does (listing gone)', KEPT),
    S('listing', 'listed', 'the site lists the festival', KEPT),
    S(
        'listing',
        'gone',
        'the site no longer lists the festival: it is kept (unlisted_on), so plans and links to it still hold, and '
        'left out of the festivals listed',
        CARD,
        'This festival is no longer listed.',
        forms={'search': '· no longer listed'},
    ),
    S('event_source', 'kizomba-world', 'kizomba-world.com, whose ids its source_id are', KEPT),
    S('plan', 'going', 'they said they are going', VIEW, 'going'),
    S(
        'plan',
        'maybe',
        'they said they may go, not yet that they are going: shown so, and left out of the days a community counts',
        VIEW,
        'maybe',
        forms={'line': 'may go'},
    ),
    S(
        'next_change',
        'door',
        'the next tier is the price at the door',
        CARD,
        'price is higher at the door',
        forms={'after': 'then {price} at the door'},
    ),
    S(
        'next_change',
        'dated',
        'the next tier starts on a known day',
        CARD,
        'price goes up {day}',
        forms={'after': 'then {price} from {day}'},
    ),
    S(
        'next_change',
        'later',
        'the next tier starts on a day not known',
        CARD,
        'price goes up later',
        forms={'after': 'then {price} later'},
    ),
    S('hotel', 'included', 'the price includes accommodation', VIEW, 'with hotel'),
    S('hotel', 'none', 'the price includes no accommodation', VIEW),
    S(
        'claim_source',
        'admin',
        'a file of the claims repository (clombion/kiz-radar-claims), written by its owner',
        KEPT,
    ),
    S('claim_source', 'organiser', "a festival's organiser, through the organisers' channel", KEPT),
    S(
        'claim_source',
        'model',
        "the pipeline's own answers: the merge review's, and the research session's proposals (pipeline/proposals/)",
        KEPT,
    ),
    S('claim', 'applied', 'the highest claim on its subject: it decides it', KEPT),
    S('claim', 'overridden', 'another claim on its subject comes first: a higher source, or a later one', KEPT),
    S(
        'claim',
        'orphaned',
        'it names a key no mention produces any more (a re-extraction respelled it): ignored until re-pointed',
        WAITS,
        owner='admin: point it at the key the artist has now',
    ),
    S(
        'model',
        'claude-fable-5-1',
        "the tie-break of two models' reads that differ: a first read's, or a ticket page's",
        KEPT,
    ),
    S(
        'model',
        'claude-opus-5-5',
        "a model of the first read and of what a ticket page shows; a recipe's drafter",
        KEPT,
    ),
    S('model', 'claude-sonnet-5-5', 'a model of the first read and of what a ticket page shows', KEPT),
    S('model', 'claude-haiku-5-5', 'the extraction passes and the merge review', KEPT),
    # ---- fare searches (pipeline/fares.py, kept in pipeline/fare_offers/)
    S('fare_mode', 'any', 'any flight, the cheapest first: every festival trip', KEPT),
    S(
        'fare_mode',
        'direct',
        'direct flights alone: kept from when an airport beside a festival’s nearest was searched so, which says no '
        'flight of no trip (fare_trips taught)',
        KEPT,
    ),
    S(
        'fare_vendor',
        'google',
        "Google Flights' outbound page as a plain request got it, through fli: kept from when it was read so; its none "
        'was no proof of no flight, as it listed none for most trips a browser found priced',
        KEPT,
    ),
    S(
        'fare_vendor',
        'google_chrome',
        "Google Flights' answer to its search page, read in a headless Chromium (pipeline/google_search.py)",
        KEPT,
    ),
    S(
        'fare_vendor',
        'kiwi',
        "Kiwi.com's flight search, a reseller selling at its own prices",
        VIEW,
        'reseller’s price',
        forms={'airlines': 'reseller’s price, likely cheaper from {airlines}'},
    ),
    S('fare_outcome', 'offers', 'one offer or more with a price', KEPT),
    S(
        'fare_outcome',
        'none',
        "the vendor listed no flight: Google an answer saying it has no way out, Kiwi's answer no trip; Google's none "
        "alone is no proof of no flight (fare_trips taught); an outbound page's none keeps the nearby dates it "
        'priced, deciding nothing',
        KEPT,
    ),
    S(
        'fare_outcome',
        'listed',
        "flights listed, none with a price (Widerøe's, which Google leaves to the airline)",
        KEPT,
    ),
    S(
        'fare_outcome',
        'failed',
        'no answer: the vendor refused the search, or failed (its words in the note); never read as no price',
        KEPT,
    ),
    S('fare_ticket', 'one_ticket', 'every flight out on one ticket, and every flight back on one', KEPT),
    S(
        'fare_ticket',
        'self_transfer',
        'a way out or back on more than one ticket, so a missed connection is the traveller’s to pay for (Kiwi: '
        'its flights of one direction in more than one fare component)',
        VIEW,
        'self-transfer, separate tickets',
    ),
    # ---- a festival trip's fare (pipeline/fare_trips.py standing): its latest search from home that says one of
    # the first three, with the reseller's search asked with it, else whether it was searched. A site showing flight
    # prices says the first three's words, with when the search was, and nothing of the other two
    S(
        'fare_standing',
        'priced',
        "an offer on one ticket: Google's page priced a way out, or, where it priced none, the reseller's search asked "
        'with it found a trip on one ticket',
        CARD,
        '{price}\u00a0· seen {ago}',
        forms={'stops': '{price}\u00a0· {stops}\u00a0· seen {ago}', 'card': 'flight {price} to {airport}, seen {ago}'},
    ),
    S(
        'fare_standing',
        'listed',
        "flights, none priced on one ticket: Google's page listed flights with no price, or listed none and the "
        "reseller's search asked with it found self-transfers alone",
        NOTE,
        'flights, none with a price\u00a0· checked {ago}',
    ),
    S(
        'fare_standing',
        'no_flight',
        "no flight: Google's page, for any flight, listed none, and the reseller's search asked with it found none, "
        'for a trip near enough that airlines have its flights on sale (fare_trips.SCHEDULED_DAYS): one further '
        'on may lack a flight that will fly',
        NOTE,
        'no flight found on these dates\u00a0· checked {ago}',
    ),
    S(
        'fare_standing',
        'unanswered',
        "searched from home, and no search said any of the above: each failed, or Google's page listed no flight and "
        "the reseller's search asked with it failed, was never made (as for every no price kept before the fare "
        'history was), or found none on a search for direct flights alone or for a trip further ahead than '
        'airlines have its flights on sale',
        KEPT,
    ),
    S('fare_standing', 'not_asked', 'never searched from home', KEPT),
    # ---- a festival city's decision (claims.CityClaim): the airports dancers fly to
    S('city_tier', 'big', 'a big city: its main airports, every one dancers fly to', KEPT),
    S(
        'city_tier',
        'small',
        f'a smaller city: its practical gateways, {MOST_GATEWAYS} at most, the quickest into the city first',
        KEPT,
    ),
    S('city_tier', 'not_served', 'no airport near enough to be worth a flight from home', KEPT),
    # ---- a ground trip's vehicles (measure.Way), Transitous's transit modes in lower case
    S('ground_mode', 'tram', 'a tram', VIEW, 'tram'),
    S('ground_mode', 'subway', 'an underground or metro train', VIEW, 'metro'),
    S('ground_mode', 'ferry', 'a ferry', VIEW, 'ferry'),
    S('ground_mode', 'bus', 'a local bus', VIEW, 'bus'),
    S('ground_mode', 'coach', 'a long-distance bus or an airport coach', VIEW, 'coach'),
    S('ground_mode', 'highspeed_rail', 'a high-speed train (a TGV, an ICE)', VIEW, 'train'),
    S('ground_mode', 'long_distance', 'an intercity train', VIEW, 'train'),
    S('ground_mode', 'night_rail', 'a night train', VIEW, 'train'),
    S('ground_mode', 'regional_rail', 'a regional train', VIEW, 'train'),
    S('ground_mode', 'suburban', 'a suburban train (an S-Bahn, the RER)', VIEW, 'train'),
    S('ground_mode', 'funicular', 'a funicular', VIEW, 'funicular'),
    S('ground_mode', 'aerial_lift', 'a cable car or gondola', VIEW, 'cable car'),
    S('ground_mode', 'other', "a vehicle of another kind (an airport's monorail)", VIEW, 'shuttle'),
    # ---- where a measured ground trip starts (records.Routed): the site says the time of one from the terminal only
    S('trip_start', 'terminal', "the airport's terminal, as OpenStreetMap has it", KEPT),
    S('trip_start', 'station', 'the most used stop near the airport, which can be outside it', KEPT),
    S('trip_start', 'point', "the airport's own point, which can be on a runway", KEPT),
    S('fare_family', 'direct', "home's cheapest fare on one ticket flies direct out", KEPT),
    S(
        'fare_family',
        'connecting',
        "home's cheapest fare on one ticket stops on the way out, or its stops are not known",
        KEPT,
    ),
)


def check(points: tuple[Point, ...], rows: tuple[State, ...]) -> None:
    """Refuse a table with two points of one name, a state of no point, two states with one key, a point with no
    state, a note or a filter without words, a waiting state without an owner, or an `under` that names no state of
    its point's `under` point."""
    by_name = {p.name: p for p in points}
    if len(by_name) < len(points):
        raise ValueError(
            f'two points named {sorted({p.name for p in points if [q.name for q in points].count(p.name) > 1})}'
        )
    seen: set[tuple[str, str]] = set()
    for s in rows:
        if s.point not in by_name:
            raise ValueError(f'{s.point}.{s.key}: no point {s.point!r}')
        if (s.point, s.key) in seen:
            raise ValueError(f'{s.point}: two states with the key {s.key!r}')
        seen.add((s.point, s.key))
        if s.disposition in (NOTE, FILTER) and s.wording is None:
            raise ValueError(f'{s.point}.{s.key}: a {s.disposition} state needs words')
        if s.disposition == WAITS and s.owner is None:
            raise ValueError(f'{s.point}.{s.key}: a waiting state needs an owner')
    for s in rows:
        under = by_name[s.point].under
        if (s.under is None) != (under is None) or (under and (under, s.under) not in seen):
            raise ValueError(f'{s.point}.{s.key}: under {s.under!r} is no state of {under}')
    if empty := set(by_name) - {s.point for s in rows}:
        raise ValueError(f'points with no state: {sorted(empty)}')


# the fields only some points' states have
FIELDS_OF = {
    'title': {'genre'},
    'tags': {'genre', 'feature', 'genre_rule'},
    'genres': {'genre_rule'},
    'counts': {'role'},
}


def check_fields(rows: tuple[State, ...]) -> None:
    """Refuse a title, a tag or a genre on a state of another point, and a rule's genre that is no genre."""
    genres = {s.key for s in rows if s.point == 'genre'}
    for s in rows:
        for name, points_of in FIELDS_OF.items():
            if getattr(s, name) and s.point not in points_of:
                raise ValueError(f'{s.point}.{s.key}: a {name} belongs to a state of {sorted(points_of)}')
        if unknown := sorted(set(s.genres) - genres):
            raise ValueError(f'{s.point}.{s.key}: genres {unknown} are no genres')


check(POINTS, ROWS)
check_fields(ROWS)
POINT = {p.name: p for p in POINTS}
BY_POINT = {p.name: tuple(s for s in ROWS if s.point == p.name) for p in POINTS}
KEYS = {p: tuple(s.key for s in rows) for p, rows in BY_POINT.items()}
BY_KEY = {(s.point, s.key): s for s in ROWS}


def is_point(name: str) -> TypeIs[PointName]:
    """Whether a name read at run time (a template's marker) names a point."""
    return name in POINT


def of(point: PointName) -> tuple[State, ...]:
    """The point's states, in table order."""
    return BY_POINT[point]


def keys(point: PointName) -> tuple[str, ...]:
    return KEYS[point]


def made(point: PointName) -> list[str]:
    """The keys of the point's states that its own producer makes (not those another step adds, made_by)."""
    return [s.key for s in of(point) if s.made_by is None]


def state(point: PointName, key: str) -> State:
    if found := BY_KEY.get((point, key)):
        return found
    raise not_a_state(point, key)


def not_a_state(point: PointName, value: str, where: str | None = None) -> LookupError:
    """The error for a value that is no state of its point, naming the point, its producer and what to do."""
    return LookupError(
        f'{point} {value!r}' + (f' in {where}' if where else '') + f' (produced by '
        f'{POINT[point].produced_by}) is no state in pipeline/states.py: add a row for it there'
    )


def member(key: str) -> str:
    """A state's name in code: its key in capitals, any other character an underscore."""
    return re.sub(r'\W', '_', key).upper()


def total[K: str, V](point: PointName, mapping: dict[K, V], where: str) -> dict[K, V]:
    """mapping, once it has a value for every state of the point and for nothing else."""
    if missing := [k for k in keys(point) if k not in mapping]:
        raise LookupError(f'{where}: no value for the {point} states {missing} (pipeline/states.py)')
    if extra := [k for k in mapping if k not in keys(point)]:
        raise LookupError(f'{where}: {extra} are no {point} states (pipeline/states.py)')
    return mapping


def counted(at: Counts) -> tuple[str, ...]:
    """The roles that count at a level: its own, and those of every level within it."""
    levels = list(Counts)[: list(Counts).index(at) + 1]
    return tuple(s.key for s in of('role') if s.counts in levels)


def sql_in(point: PointName, keys_: Iterable[str] | None = None) -> str:
    """The point's keys (or these of them: none is an empty list) as an SQL list, for a CHECK (... IN (...))."""
    chosen = keys(point) if keys_ is None else keys_
    return quoted(state(point, k).key for k in chosen)


def quoted(keys_: Iterable[str]) -> str:
    return ', '.join("'" + k.replace("'", "''") + "'" for k in keys_)


SQL_IN = {p: quoted(k) for p, k in KEYS.items()}  # each point's keys as an SQL list, by name, for a DDL's {point}


def definitions(point: PointName, indent: str = '') -> str:
    """The states the point's producer makes, in key order (a view's order is not the prompt's), as a Markdown list
    for its prompt: each key and its criterion, and, for a state other states fall under (a style's genres), which
    ones."""
    out: list[str] = []
    for s in sorted((state(point, k) for k in made(point)), key=lambda s: s.key):
        under = sorted(o.key for o in ROWS if POINT[o.point].under == point and o.under == s.key)
        text = f'`{s.key}`: {s.criterion}' + (f' (genres: {", ".join(under)})' if under else '')
        out.append(textwrap.fill(text, 116, initial_indent=indent + '- ', subsequent_indent=indent + '  '))
    return '\n'.join(out)


def fill(template: str, where: str) -> str:
    """A prompt template with each line {{states:<point>}} replaced by the point's definitions; an unknown point or a
    marker left anywhere else fails."""

    def filled(m: re.Match[str]) -> str:
        if not is_point(name := m[2]):
            raise ValueError(f'{where}: {{{{states:{name}}}}} names no point of pipeline/states.py')
        return definitions(name, m[1])

    text = re.sub(r'^( *)\{\{states:(\w+)\}\}$', filled, template, flags=re.MULTILINE)
    if left := re.findall(r'\{\{.*?\}\}', text):
        raise ValueError(f'{where}: unfilled {left}')
    return text


SITE_POINTS: tuple[PointName, ...] = (
    'ticket',
    'pass_kind',
    'style',
    'people',
    'fee',
    'hotel',
    'pass_source',
    'price',
    'tier_today',
    'card_price',
    'next_change',
    'genre',
    'feature',
    'role',
    'artist_kind',
    'home_basis',
    'listing',
    'phase',
    'plan',
    'fare_vendor',
    'fare_ticket',
    'fare_standing',
    'ground_mode',
)  # the site's


def ts_module() -> str:
    """site/states.ts: what the site needs of each point it shows, and each state's key by name."""
    rows = {
        p: {
            s.key: {
                'disposition': str(s.disposition),
                'wording': s.wording,
                'forms': dict(s.forms),
                'icon': s.icon,
                'link': s.link and str(s.link),
                'counts': s.counts and str(s.counts),
            }
            for s in of(p)
        }
        for p in SITE_POINTS
    }
    names = {p: {member(k): k for k in keys(p)} for p in SITE_POINTS}
    return (
        '// Written from pipeline/states.py (states.ts_module), which owns every state and its words: edit them '
        'there,\n// then run: mise run generate.\n\n'
        "import type { LucideName } from './drawings.ts';\n\n"
        f'export type Disposition = {" | ".join(json.dumps(str(d)) for d in Disposition)};\n'
        f'export type Counts = {" | ".join(json.dumps(str(c)) for c in Counts)};\n'
        '// what the site has of a state: how it is shown, its words and their named forms, its icon, what it links '
        'to\n'
        'export interface StateRow {\n'
        '  readonly disposition: Disposition;\n'
        '  readonly wording: string | null;\n'
        '  readonly forms: Readonly<Record<string, string>>;\n'
        '  readonly icon: LucideName | null;\n'
        '  readonly link: string | null;\n'
        '  readonly counts: Counts | null;\n'
        '}\n\n'
        f'export const STATES = {json.dumps(rows, ensure_ascii=False, indent=1)} as const satisfies Readonly<\n'
        '  Record<string, Readonly<Record<string, StateRow>>>\n'
        '>;\n\n'
        "// each state's key by name: KEY.price.PRICED\n"
        f'export const KEY = {json.dumps(names, indent=1)} as const;\n\n'
        '// what a state links to, by name\n'
        f'export const LINK = {json.dumps({member(k): str(k) for k in Link})} as const;\n'
    )


# the code's enums (pipeline/enums.py): each enum's point, and whether it holds only the states the point's own
# producer makes (a schema's enum) rather than all of them; every point has one (Point.enum)
ENUMS = {p.enum: (p.name, False) for p in POINTS} | {'ExtractedFeature': ('feature', True)}


def enum_keys(name: str) -> list[str]:
    point, own = ENUMS[name]  # by name: the enums are written from the rows, whatever enums.py says yet
    return [s.key for s in BY_POINT[point] if s.made_by is None] if own else list(KEYS[point])


def enums_module() -> str:
    """pipeline/enums.py: each enum of ENUMS as a StrEnum class, its members named by member()."""
    out = [
        (
            '"""The code\'s enums of the states, written from pipeline/states.py (states.enums_module), which owns '
            'every state:'
        ),
        'edit them there, then run: mise run generate."""',
        '',
        'from enum import StrEnum, unique',
        'from typing import Literal',
        '',
        '# every data point of pipeline/states.py, by name',
        'type Point = Literal[',
        *(f'    {p.name!r},' for p in POINTS),
        ']',
    ]
    for name, (point, own) in ENUMS.items():
        what = f'the {point} states its producer makes' if own else f'the {point} states'
        out += ['', '', '@unique', f'class {name}(StrEnum):', f'    """{what}"""', '']
        out += [f'    {member(k)} = {k!r}' for k in enum_keys(name)]
    return '\n'.join(out) + '\n'


STYLE_OF = {s.key: s.under for s in of('genre')}  # the dance style each genre falls under
# what kizomba-world's site tags state: the genres a tag names (a genre's own, or a rule's), and the feature
TAG_GENRES = {t: [s.key] for s in of('genre') for t in s.tags} | {
    t: list(s.genres) for s in of('genre_rule') for t in s.tags
}
TAG_FEATURES = {t: s.key for s in of('feature') for t in s.tags}
