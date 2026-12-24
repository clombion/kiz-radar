"""The code's enums of the states, written from pipeline/states.py (states.enums_module), which owns every state:
edit them there, then run: mise run generate."""

from enum import StrEnum, unique
from typing import Literal

# every data point of pipeline/states.py, by name
type Point = Literal[
    'page_read',
    'layout_fault',
    'repair',
    'repair_refusal',
    'repair_change',
    'derived',
    'unreadable',
    'call_cause',
    'sales',
    'ticket',
    'skip_reason',
    'pass_kind',
    'style',
    'people',
    'fee',
    're_read',
    'first_read',
    'answer',
    'waits_for',
    'price',
    'tier_today',
    'card_price',
    'genre',
    'genre_rule',
    'source',
    'pass_source',
    'room_kind',
    'feature',
    'role',
    'artist_kind',
    'home_basis',
    'merge_decision',
    'merge_reason',
    'suggestion_countries',
    'suggestion_calendar',
    'via',
    'listing',
    'phase',
    'event_source',
    'plan',
    'next_change',
    'hotel',
    'claim_source',
    'claim',
    'model',
    'fare_mode',
    'fare_vendor',
    'fare_outcome',
    'fare_ticket',
    'fare_standing',
    'fare_family',
    'city_tier',
    'ground_mode',
    'trip_start',
]


@unique
class Status(StrEnum):
    """the page_read states"""

    READ = 'read'
    REFUSED = 'refused'
    EMPTY = 'empty'
    UNREACHABLE = 'unreachable'
    CLOSED = 'closed'
    LAYOUT_BROKEN = 'layout_broken'


@unique
class LayoutFault(StrEnum):
    """the layout_fault states"""

    SELECTOR_ERROR = 'selector_error'
    NO_WIDGET = 'no_widget'
    NO_TICKETS = 'no_tickets'
    NO_ROWS = 'no_rows'
    ROW_REFUSED = 'row_refused'
    SYMBOL_UNSETTLED = 'symbol_unsettled'
    NOT_A_NUMBER = 'not_a_number'
    DUPLICATE_KEY = 'duplicate_key'
    ADDRESS_ELSEWHERE = 'address_elsewhere'


@unique
class Repair(StrEnum):
    """the repair states"""

    PROPOSED = 'proposed'
    ACCEPTED = 'accepted'
    REFUSED = 'refused'
    REJECTED = 'rejected'
    UNREADABLE = 'unreadable'
    NO_VERDICT = 'no_verdict'
    DISPUTED = 'disputed'


@unique
class RepairRefusal(StrEnum):
    """the repair_refusal states"""

    INVALID = 'invalid'
    OTHER_SITE = 'other_site'
    HOSTS_DROPPED = 'hosts_dropped'
    HOSTS_TAKEN = 'hosts_taken'
    TOO_LONG = 'too_long'
    NOT_READ = 'not_read'
    PRICE_UNQUOTED = 'price_unquoted'
    SOLD_OUT_DROPPED = 'sold_out_dropped'
    SYMBOLS_CHANGED = 'symbols_changed'
    CLOSED_MATCHES = 'closed_matches'
    DISAGREES = 'disagrees'
    QUOTE_ABSENT = 'quote_absent'
    PERSON = 'person'


@unique
class RepairChange(StrEnum):
    """the repair_change states"""

    TICKET_CHANGED = 'ticket_changed'
    MONEY_UNREAD = 'money_unread'
    TICKETS_GONE = 'tickets_gone'
    NEW_TICKETS = 'new_tickets'
    KEYS_ALL_NEW = 'keys_all_new'
    LISTS_NONE = 'lists_none'
    SETTING_CHANGED = 'setting_changed'
    NEW_SITE = 'new_site'


@unique
class Derived(StrEnum):
    """the derived states"""

    SAME = 'same'
    OTHER_ID = 'other_id'
    FIELD_MISSING = 'field_missing'
    NOT_ON_PAGE = 'not_on_page'
    NO_ROWS = 'no_rows'
    NO_BROWSER = 'no_browser'
    COPY_DIFFERS = 'copy_differs'
    OUT_OF_TIME = 'out_of_time'
    FAILED = 'failed'


@unique
class Unreadable(StrEnum):
    """the unreadable states"""

    HUMAN_CHECK = 'human_check'
    VISITOR_CURRENCY = 'visitor_currency'
    PRICE_IMAGES = 'price_images'
    NO_TICKET_IDS = 'no_ticket_ids'


@unique
class CallCause(StrEnum):
    """the call_cause states"""

    CHECKER = 'checker'
    TRUNCATED = 'truncated'
    TRANSIENT = 'transient'
    STRUCTURAL = 'structural'
    BUDGET = 'budget'


@unique
class Sales(StrEnum):
    """the sales states"""

    SHOP = 'shop'
    NOT_YET = 'not_yet'
    OFFLINE = 'offline'
    CLOSED = 'closed'
    NONE_FOUND = 'none_found'


@unique
class Ticket(StrEnum):
    """the ticket states"""

    IN_TIER = 'in_tier'
    SKIPPED = 'skipped'
    UNREAD = 'unread'


@unique
class SkipReason(StrEnum):
    """the skip_reason states"""

    ROOM = 'room'
    CLASS = 'class'
    COMPETITION = 'competition'
    MERCHANDISE = 'merchandise'
    FOOD_DRINK = 'food_drink'
    EXCURSION = 'excursion'
    FEE = 'fee'
    DEPOSIT = 'deposit'
    DISCOUNT = 'discount'
    DONATION = 'donation'
    NOT_PUBLIC = 'not_public'
    NO_AMOUNT = 'no_amount'


@unique
class PassKind(StrEnum):
    """the pass_kind states"""

    FULL = 'full'
    PARTY = 'party'
    DAY = 'day'
    WORKSHOP = 'workshop'
    PACKAGE = 'package'
    OTHER = 'other'


@unique
class Style(StrEnum):
    """the style states"""

    KIZOMBA = 'kizomba'
    ZOUK = 'zouk'
    BACHATA = 'bachata'
    SALSA = 'salsa'
    OTHER = 'other'


@unique
class People(StrEnum):
    """the people states"""

    ONE = 'one'
    COUPLE = 'couple'
    GROUP = 'group'
    PER_ROOM = 'per_room'


@unique
class Fee(StrEnum):
    """the fee states"""

    NONE = 'none'
    INCLUDED = 'included'


@unique
class Recheck(StrEnum):
    """the re_read states"""

    DATED = 'dated'
    MONTHLY = 'monthly'


@unique
class FirstRead(StrEnum):
    """the first_read states"""

    NOT_NEEDED = 'not_needed'
    NONE = 'none'
    PAST = 'past'
    AWAITS_ANSWER = 'awaits_answer'
    CURRENT = 'current'
    REDO_PROMPT = 'redo_prompt'
    REDO_DESCRIPTION = 'redo_description'
    REDO_FESTIVAL = 'redo_festival'
    REDO_PAGE = 'redo_page'
    REDO_UNREAD = 'redo_unread'
    DISPUTED = 'disputed'


@unique
class AnswerState(StrEnum):
    """the answer states"""

    NONE = 'none'
    CURRENT = 'current'
    STALE = 'stale'


@unique
class Waiting(StrEnum):
    """the waits_for states"""

    PAGE = 'page'
    RECIPE = 'recipe'
    RECIPE_FIX = 'recipe_fix'
    RECIPE_REVIEW = 'recipe_review'
    SESSION = 'session'
    AGENT = 'agent'
    SALES_OPEN = 'sales_open'
    NOTHING = 'nothing'


@unique
class Price(StrEnum):
    """the price states"""

    PRICED = 'priced'
    OTHER_PASSES_ONLY = 'other_passes_only'
    PAGE_UNREAD = 'page_unread'
    PAGE_EMPTY = 'page_empty'
    NOT_YET = 'not_yet'
    OFFLINE = 'offline'
    CLOSED = 'closed'
    NONE_FOUND = 'none_found'
    NOT_LOOKED = 'not_looked'


@unique
class TierToday(StrEnum):
    """the tier_today states"""

    NOW = 'now'
    FROM = 'from'
    NEXT = 'next'
    SOLD_OUT = 'sold_out'
    ENDED = 'ended'


@unique
class CardPrice(StrEnum):
    """the card_price states"""

    FULL_PASS = 'full_pass'
    PACKAGE = 'package'
    SOLD_OUT = 'sold_out'
    ENDED = 'ended'


@unique
class Genre(StrEnum):
    """the genre states"""

    KIZOMBA = 'kizomba'
    SEMBA = 'semba'
    URBANKIZ = 'urbankiz'
    TARRAXO = 'tarraxo'
    TARRAXINHA = 'tarraxinha'
    DOUCEUR = 'douceur'
    KOMPA = 'kompa'
    ZOUK = 'zouk'
    BACHATA = 'bachata'
    SALSA = 'salsa'
    AFRO = 'afro'
    REGGAETON = 'reggaeton'
    KUDURO = 'kuduro'
    OTHER = 'other'


@unique
class GenreRule(StrEnum):
    """the genre_rule states"""

    SBK = 'sbk'
    TITLE = 'title'


@unique
class Source(StrEnum):
    """the source states"""

    DESCRIPTION = 'description'
    SITE_TAG = 'site_tag'


@unique
class PassSource(StrEnum):
    """the pass_source states"""

    DESCRIPTION = 'description'
    TICKET_PAGE = 'ticket_page'


@unique
class RoomKind(StrEnum):
    """the room_kind states"""

    PARTY = 'party'
    CLASS = 'class'
    UNSPECIFIED = 'unspecified'


@unique
class Feature(StrEnum):
    """the feature states"""

    PROMO_CODE = 'promo_code'
    ALL_LEVELS_BEGINNERS = 'all_levels_beginners'
    TAXI_DANCERS = 'taxi_dancers'
    ACCOMMODATION_INCLUDED = 'accommodation_included'
    GROUP_DEALS = 'group_deals'
    MEALS_INCLUDED = 'meals_included'
    TRANSFERS_SHUTTLE = 'transfers_shuttle'
    POOL_PARTY = 'pool_party'
    BEACH_PARTY = 'beach_party'
    BOAT_PARTY = 'boat_party'
    CRUISE = 'cruise'
    LIVE_MUSIC = 'live_music'
    BOOTCAMP_INTENSIVE = 'bootcamp_intensive'
    COMPETITION = 'competition'
    CAMPING = 'camping'
    MASTERCLASS = 'masterclass'
    PRIVATE_CLASSES = 'private_classes'
    SHOWS = 'shows'
    THEMED_PARTIES = 'themed_parties'
    PRE_PARTY = 'pre_party'
    AFTER_PARTY = 'after_party'
    DAY_SOCIALS = 'day_socials'
    PARTNER_HOTEL = 'partner_hotel'
    MULTIPLE_ROOMS = 'multiple_rooms'
    ADULTS_ONLY = 'adults_only'
    ALL_IN_ONE = 'all_in_one'
    WORKSHOPS = 'workshops'
    DRESS_CODE = 'dress_code'


@unique
class Role(StrEnum):
    """the role states"""

    TEACHER = 'teacher'
    DJ = 'dj'
    PERFORMER = 'performer'
    MC = 'mc'
    ORGANISER = 'organiser'
    MEDIA = 'media'
    CREW = 'crew'


@unique
class ArtistKind(StrEnum):
    """the artist_kind states"""

    PERSON = 'person'
    COUPLE = 'couple'
    GROUP = 'group'
    ORGANISATION = 'organisation'


@unique
class HomeBasis(StrEnum):
    """the home_basis states"""

    GIVEN = 'given'
    STATED = 'stated'
    CONTESTED = 'contested'


@unique
class MergeDecision(StrEnum):
    """the merge_decision states"""

    MERGE = 'merge'
    SEPARATE = 'separate'
    UNSURE = 'unsure'


@unique
class MergeReason(StrEnum):
    """the merge_reason states"""

    SAME_NAME__DIFFERENT_KEYS = 'same name, different keys'
    FIRST_WORDS_OF_THE_OTHER = 'first words of the other'
    SAME_PARTNER__SHORTENED_NAME = 'same partner, shortened name'
    SIMILAR_SPELLING = 'similar spelling'
    SINGLE_NAME__SEVERAL_COUNTRIES = 'single name, several countries'
    COUPLES_WITH_MATCHING_NAMES = 'couples with matching names'


@unique
class SuggestionCountries(StrEnum):
    """the suggestion_countries states"""

    UNKNOWN = 'unknown'
    SAME = 'same'
    DIFFERENT = 'different'


@unique
class SuggestionCalendar(StrEnum):
    """the suggestion_calendar states"""

    SAME_LINE_UP = 'same line-up'
    CLASH = 'clash'
    SHARED_CIRCUIT = 'shared circuit'
    NO_CLASH = 'no clash'


@unique
class Via(StrEnum):
    """the via states"""

    DIRECT = 'direct'
    MEMBER = 'member'


@unique
class Listing(StrEnum):
    """the listing states"""

    LISTED = 'listed'
    GONE = 'gone'


@unique
class Phase(StrEnum):
    """the phase states"""

    AHEAD = 'ahead'
    ON = 'on'
    ENDED = 'ended'
    CANCELLED = 'cancelled'
    GONE = 'gone'


@unique
class EventSource(StrEnum):
    """the event_source states"""

    KIZOMBA_WORLD = 'kizomba-world'


@unique
class Plan(StrEnum):
    """the plan states"""

    GOING = 'going'
    MAYBE = 'maybe'


@unique
class NextChange(StrEnum):
    """the next_change states"""

    DOOR = 'door'
    DATED = 'dated'
    LATER = 'later'


@unique
class Hotel(StrEnum):
    """the hotel states"""

    INCLUDED = 'included'
    NONE = 'none'


@unique
class ClaimSource(StrEnum):
    """the claim_source states"""

    ADMIN = 'admin'
    ORGANISER = 'organiser'
    MODEL = 'model'


@unique
class ClaimState(StrEnum):
    """the claim states"""

    APPLIED = 'applied'
    OVERRIDDEN = 'overridden'
    ORPHANED = 'orphaned'


@unique
class Model(StrEnum):
    """the model states"""

    CLAUDE_FABLE_5_1 = 'claude-fable-5-1'
    CLAUDE_OPUS_5_5 = 'claude-opus-5-5'
    CLAUDE_SONNET_5_5 = 'claude-sonnet-5-5'
    CLAUDE_HAIKU_5_5 = 'claude-haiku-5-5'


@unique
class FareMode(StrEnum):
    """the fare_mode states"""

    ANY = 'any'
    DIRECT = 'direct'


@unique
class FareVendor(StrEnum):
    """the fare_vendor states"""

    GOOGLE = 'google'
    GOOGLE_CHROME = 'google_chrome'
    KIWI = 'kiwi'


@unique
class FareOutcome(StrEnum):
    """the fare_outcome states"""

    OFFERS = 'offers'
    NONE = 'none'
    LISTED = 'listed'
    FAILED = 'failed'


@unique
class FareTicket(StrEnum):
    """the fare_ticket states"""

    ONE_TICKET = 'one_ticket'
    SELF_TRANSFER = 'self_transfer'


@unique
class FareStanding(StrEnum):
    """the fare_standing states"""

    PRICED = 'priced'
    LISTED = 'listed'
    NO_FLIGHT = 'no_flight'
    UNANSWERED = 'unanswered'
    NOT_ASKED = 'not_asked'


@unique
class FareFamily(StrEnum):
    """the fare_family states"""

    DIRECT = 'direct'
    CONNECTING = 'connecting'


@unique
class CityTier(StrEnum):
    """the city_tier states"""

    BIG = 'big'
    SMALL = 'small'
    NOT_SERVED = 'not_served'


@unique
class GroundMode(StrEnum):
    """the ground_mode states"""

    TRAM = 'tram'
    SUBWAY = 'subway'
    FERRY = 'ferry'
    BUS = 'bus'
    COACH = 'coach'
    HIGHSPEED_RAIL = 'highspeed_rail'
    LONG_DISTANCE = 'long_distance'
    NIGHT_RAIL = 'night_rail'
    REGIONAL_RAIL = 'regional_rail'
    SUBURBAN = 'suburban'
    FUNICULAR = 'funicular'
    AERIAL_LIFT = 'aerial_lift'
    OTHER = 'other'


@unique
class TripStart(StrEnum):
    """the trip_start states"""

    TERMINAL = 'terminal'
    STATION = 'station'
    POINT = 'point'


@unique
class ExtractedFeature(StrEnum):
    """the feature states its producer makes"""

    ALL_LEVELS_BEGINNERS = 'all_levels_beginners'
    TAXI_DANCERS = 'taxi_dancers'
    ACCOMMODATION_INCLUDED = 'accommodation_included'
    MEALS_INCLUDED = 'meals_included'
    TRANSFERS_SHUTTLE = 'transfers_shuttle'
    POOL_PARTY = 'pool_party'
    BEACH_PARTY = 'beach_party'
    BOAT_PARTY = 'boat_party'
    CRUISE = 'cruise'
    LIVE_MUSIC = 'live_music'
    BOOTCAMP_INTENSIVE = 'bootcamp_intensive'
    COMPETITION = 'competition'
    CAMPING = 'camping'
    MASTERCLASS = 'masterclass'
    PRIVATE_CLASSES = 'private_classes'
    SHOWS = 'shows'
    THEMED_PARTIES = 'themed_parties'
    PRE_PARTY = 'pre_party'
    AFTER_PARTY = 'after_party'
    DAY_SOCIALS = 'day_socials'
    PARTNER_HOTEL = 'partner_hotel'
    MULTIPLE_ROOMS = 'multiple_rooms'
    ADULTS_ONLY = 'adults_only'
    ALL_IN_ONE = 'all_in_one'
    WORKSHOPS = 'workshops'
    DRESS_CODE = 'dress_code'
