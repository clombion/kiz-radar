// What the festival list can be narrowed by, and the festivals its choices keep: the dances and highlights a search
// or a checkbox picks, and the choices of the Festivals page. Pure: the day, the price limit, what a trip costs and
// which design the site is in are arguments.
import type { Priced, Step } from './currency.ts';
import { addDays, meets, weekendOf } from './days.ts';
import type { Festival } from './festivals.ts';
import { MORE_TRAITS, TRAITS } from './icons.ts';
import type { Mode } from './mode.ts';
import { readState } from './routes.ts';
import { KEY } from './states.ts';
import { type Key, text, where } from './wording.ts';

// the genres a card names, in the order pipeline/states.py lists them
export const DANCES = where('genre', 'card');
const DANCE_KEYS: ReadonlySet<string> = new Set(DANCES);
export const isDance = (k: string): k is Key<'genre'> => DANCE_KEYS.has(k);

// What "with" in the Festivals URL can name: a dance or a highlight, by key. Kizomba is on nearly every festival here,
// so it narrows nothing; taxi dancers and the all-in-one hotel have checkboxes of their own.
export type With = Key<'genre'> | Key<'feature'>;
export const WITH = new Map<With, string>([
  ...DANCES.filter((k) => k !== KEY.genre.KIZOMBA).map((k): [With, string] => [k, text('genre', k)]),
  ...[...TRAITS, ...MORE_TRAITS]
    .filter(([k]) => k !== KEY.feature.TAXI_DANCERS)
    .map(([k, words]): [With, string] => [k, words]),
]);
const WITH_KEYS: ReadonlySet<string> = new Set(WITH.keys());
export const isWith = (k: string): k is With => WITH_KEYS.has(k);
// how a with filter reads: "Also with Salsa" for a dance (the festivals are Kizomba ones anyway), "With Pool party"
export const withPhrase = (key: With): [string, string | undefined] => [
  isDance(key) ? 'Also with ' : 'With ',
  WITH.get(key),
];
export const hasWith = (e: Pick<Festival, 'styles' | 'features'>, key: With): boolean =>
  isDance(key) ? e.styles.has(key) : e.features.has(key);
// the highlights the festival list has a checkbox for, as [its address parameter, the feature, whether a festival has
// it]
export const CHECKED = [
  ['taxi', KEY.feature.TAXI_DANCERS, (e: Festival) => e.features.has(KEY.feature.TAXI_DANCERS)],
  ['allin', KEY.feature.ALL_IN_ONE, (e: Festival) => e.features.has(KEY.feature.ALL_IN_ONE)],
] as const;
export type Checked = (typeof CHECKED)[number][0];

// a festival on today: between its first and its last day, on the day the site is seen from
export const isOn = (e: Pick<Festival, 'phase'>): boolean => e.phase === KEY.phase.ON;

// price is the step a full pass is under, cheap or fair, or the one a pass and its flight are together (trip_cheap,
// trip_fair), or '' for any price; unchecked keeps the festivals with no pass price yet as well, or no flight price. with is a dance or highlight picked in the search; onnow those on today.
export type Price = '' | Step | `trip_${Step}`;
export type Sort = 'date' | 'pass' | 'trip';
// how far ahead: the coming weekend (the one under way from Friday to Sunday), three months, or a year
export type When = 'weekend' | 'months' | 'year';
export type Choices = {
  when: When;
  price: Price;
  country: string;
  with: string;
  onnow: number;
  lineup: number;
  unchecked: number;
  sort: Sort;
} & Record<Checked, number>;
// the choices that narrow the festivals whatever their days and their order, which the page that compares two keeps too
export type Filters = Omit<Choices, 'when' | 'sort'>;

// what the list starts from, and what its address leaves out
export const DEFAULTS: Readonly<Choices> = {
  when: 'months',
  price: '',
  country: '',
  with: '',
  onnow: 0,
  taxi: 0,
  allin: 0,
  lineup: 0,
  unchecked: 0,
  sort: 'date',
};
// the values each choice the page offers can take; a flag is 0 or 1, a country one the site lists. What a price can
// be asked of, and ordered by, is the design's (mode.ts): a full pass, and with flight prices the pass and the flight
// together.
type Values = { readonly [K in keyof Choices]?: readonly Choices[K][] };
export const VALUES = { when: ['weekend', 'months', 'year'], lineup: [0, 10, 20] } as const satisfies Values;
export const PRICES = {
  without: { price: ['', 'fair', 'cheap'], sort: ['date', 'pass'] },
  with: { price: ['', 'fair', 'cheap', 'trip_fair', 'trip_cheap'], sort: ['date', 'pass', 'trip'] },
} as const satisfies Readonly<Record<Mode['kind'], Values>>;
// what a price chosen is under: the step of a full pass, or of a trip; null for any price
const LIMITS: Readonly<Record<Price, readonly [Exclude<Priced, 'flight'>, Step] | null>> = {
  '': null,
  fair: ['pass', 'fair'],
  cheap: ['pass', 'cheap'],
  trip_fair: ['trip', 'fair'],
  trip_cheap: ['trip', 'cheap'],
};
export const limitOf = (price: Price) => LIMITS[price];
export const ofTrip = (price: Price): boolean => LIMITS[price]?.[0] === 'trip';
const FLAGS = [0, 1];
export function allowedChoices(countries: readonly string[], kind: Mode['kind']): Values {
  return {
    ...VALUES,
    ...PRICES[kind],
    country: ['', ...countries],
    with: ['', ...WITH.keys()],
    onnow: FLAGS,
    unchecked: FLAGS,
    ...Object.fromEntries(CHECKED.map(([k]) => [k, FLAGS])),
  };
}
// what an address of the page once chose that it chooses no more
const RETIRED = ['reach'];
export const readChoices = (
  qs: string,
  countries: readonly string[],
  kind: Mode['kind'],
): { state: Choices; dropped: string[] } => readState(qs, DEFAULTS, allowedChoices(countries, kind), RETIRED);

// the days a time ahead runs to from a day, which a festival must start within (months, year), or the days a festival
// must be on, one of them at least (weekend)
const DAYS_AHEAD = { months: 91, year: 365 } as const;
export const within = (e: Pick<Festival, 'start_date' | 'end_date'>, when: When, day: string): boolean =>
  when === 'weekend' ? meets(e, weekendOf(day)) : e.start_date <= addDays(day, DAYS_AHEAD[when]);

// Whether a festival is under a price limit: a full pass under it; one with no pass price yet only when asked for;
// never a package (its price holds a hotel) nor a pass sold out, which have none to compare. Of a trip: its pass and
// flight under it together; one with no flight price only when asked for, its pass alone under it.
function under(e: Festival, s: Readonly<Filters>, max: number, trip: (e: Festival) => number | null): boolean {
  const asked = Boolean(s.unchecked);
  if (!ofTrip(s.price)) return e.pass === null ? asked && e.price.point === 'price' : e.pass.amount < max;
  return (trip(e) ?? (asked ? e.pass?.amount : null) ?? max) < max;
}

// What the choices are read with: the day the festivals are seen from; max, the price's limit in the visitor's
// currency (limitOf's step), null for any price; trip what a festival's pass and flight cost together, null when not
// known, as of every festival on a site without flight prices
interface Read {
  readonly day: string;
  readonly max: number | null;
  readonly trip?: ((e: Festival) => number | null) | undefined;
}
// whether a festival has what the filters ask
export const fits = (e: Festival, s: Readonly<Filters>, { max, trip = () => null }: Omit<Read, 'day'>): boolean =>
  (max === null || under(e, s, max, trip)) &&
  (!s.country || e.country_code === s.country) &&
  (!s.with || (isWith(s.with) && hasWith(e, s.with))) &&
  (!s.onnow || isOn(e)) &&
  CHECKED.every(([k, , has]) => !s[k] || has(e)) &&
  e.lineup >= s.lineup;
// the festivals the choices keep, in the order chosen
export function matches(
  all: readonly Festival[],
  s: Readonly<Choices>,
  { day, max, trip = () => null }: Read,
): Festival[] {
  const amount = s.sort === 'trip' ? trip : (e: Festival) => e.pass?.amount ?? null;
  return all
    .filter((e) => within(e, s.when, day) && fits(e, s, { max, trip }))
    .sort(
      s.sort === 'date'
        ? (a, b) => a.start_date.localeCompare(b.start_date)
        : (a, b) => (amount(a) ?? 1e9) - (amount(b) ?? 1e9) || a.start_date.localeCompare(b.start_date),
    );
}

// The weekends of some festivals, the soonest first, each with its own in their order: a festival is of the weekend it
// starts in or before (weekendOf its first day), and one that started earlier and is on this weekend, of this one.
export interface Weekend<F> {
  readonly from: string;
  readonly to: string;
  readonly festivals: readonly F[];
}
export function weekendsOf<F extends Pick<Festival, 'start_date' | 'end_date'>>(
  all: readonly F[],
  day: string,
): Weekend<F>[] {
  const now = weekendOf(day);
  const of = new Map<string, F[]>();
  for (const e of all) {
    const own = weekendOf(e.start_date).from;
    const from = own < now.from && meets(e, now) ? now.from : own;
    of.set(from, [...(of.get(from) ?? []), e]);
  }
  return [...of]
    .map(([from, festivals]) => ({ from, to: addDays(from, 2), festivals }))
    .sort((a, b) => a.from.localeCompare(b.from));
}
