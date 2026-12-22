// What the festival list can be narrowed by, and the festivals its choices keep: the dances and highlights a search
// or a checkbox picks, and the choices of the Festivals page. Pure: the day and the price limit are arguments.
import type { Step } from './currency.ts';
import { addDays, meets, weekendOf } from './days.ts';
import type { Festival } from './festivals.ts';
import { MORE_TRAITS, TRAITS } from './icons.ts';
import { byMode } from './mode.ts';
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

// price is the step a full pass is under, cheap or fair, or '' for any price; unchecked keeps the festivals with no
// pass price yet as well. with is a dance or highlight picked in the search; onnow those on today.
export type Sort = 'date' | 'pass';
// how far ahead: the coming weekend (the one under way from Friday to Sunday), three months, or a year
export type When = 'weekend' | 'months' | 'year';
export type Choices = {
  when: When;
  price: '' | Step;
  country: string;
  with: string;
  onnow: number;
  lineup: number;
  unchecked: number;
  sort: Sort;
} & Record<Checked, number>;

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
// be asked of, and ordered by, is the design's (mode.ts): a full pass.
export const VALUES = {
  when: ['weekend', 'months', 'year'],
  price: byMode({ without: ['', 'fair', 'cheap'] }),
  lineup: [0, 10, 20],
  sort: byMode({ without: ['date', 'pass'] }),
} as const satisfies { [K in keyof Choices]?: readonly Choices[K][] };
const FLAGS = [0, 1];
export function allowedChoices(countries: readonly string[]): { [K in keyof Choices]?: readonly Choices[K][] } {
  return {
    ...VALUES,
    country: ['', ...countries],
    with: ['', ...WITH.keys()],
    onnow: FLAGS,
    unchecked: FLAGS,
    ...Object.fromEntries(CHECKED.map(([k]) => [k, FLAGS])),
  };
}
// what an address of the page once chose that it chooses no more: the price of a trip with its flight
const RETIRED = ['reach'];
export const readChoices = (qs: string, countries: readonly string[]): { state: Choices; dropped: string[] } =>
  readState(qs, DEFAULTS, allowedChoices(countries), RETIRED);

// the days a time ahead runs to from a day, which a festival must start within (months, year), or the days a festival
// must be on, one of them at least (weekend)
const DAYS_AHEAD = { months: 91, year: 365 } as const;
const within = (e: Pick<Festival, 'start_date' | 'end_date'>, when: When, day: string): boolean =>
  when === 'weekend' ? meets(e, weekendOf(day)) : e.start_date <= addDays(day, DAYS_AHEAD[when]);

// the festivals the choices keep, seen from a day, in the order chosen; max is the full pass's limit in the visitor's
// currency (price's step), null for any price
export function matches(all: readonly Festival[], s: Readonly<Choices>, day: string, max: number | null): Festival[] {
  return all
    .filter(
      (e) =>
        within(e, s.when, day) &&
        // with a price limit: a full pass under it; a festival with no pass price yet only when asked for; never a
        // package (its price holds a hotel) nor a pass sold out, which have none to compare
        (max === null || (e.pass === null ? Boolean(s.unchecked) && e.price.point === 'price' : e.pass.amount < max)) &&
        (!s.country || e.country_code === s.country) &&
        (!s.with || (isWith(s.with) && hasWith(e, s.with))) &&
        (!s.onnow || isOn(e)) &&
        CHECKED.every(([k, , has]) => !s[k] || has(e)) &&
        e.lineup >= s.lineup,
    )
    .sort(
      s.sort === 'pass'
        ? (a, b) => (a.pass?.amount ?? 1e9) - (b.pass?.amount ?? 1e9) || a.start_date.localeCompare(b.start_date)
        : (a, b) => a.start_date.localeCompare(b.start_date),
    );
}
