// Comparing two festivals: the page they are chosen on (compare.tsx), its choices as its address keeps them, the
// festivals they keep, what a Compare button of the festival list opens it with, and what sets two festivals apart.
// Pure: the day, the price limit and what a trip costs are arguments, as finder.ts has them.
import { addDays, meets } from './days.ts';
import type { Festival } from './festivals.ts';
import {
  allowedChoices,
  type Choices,
  DEFAULTS,
  type Filters,
  fits,
  type Sort,
  type Weekend,
  weekendsOf,
  within,
} from './finder.ts';
import { fold } from './fold.ts';
import type { Mode } from './mode.ts';
import { changed, type Params, readState } from './routes.ts';
import { unsure } from './rows.ts';

const { when: _when, sort: _sort, ...NO_FILTER } = DEFAULTS;
export { NO_FILTER };

// The page's choices: the list's filters, copied, so that changing them here leaves the list as it was. at is the days:
// the next three months, the next year, a month (2027-01), a weekend by its Friday (2027-01-15), or, once a festival is
// chosen, the four weeks before and after the first one chosen (near). A name typed
// (text) looks further than one weekend or month (daysOf), until other days are chosen while it is there (days). a and
// b are the two chosen, by id, 0 for none; alone says that the page was opened for a festival alone in its search or
// on its weekend, until a choice changes what is listed.
export type Order = 'friends' | 'date' | 'pass' | 'near';
export type Picking = Filters & {
  at: string;
  by: Order;
  text: string;
  days: string;
  a: number;
  b: number;
  alone: '' | 'search' | 'weekend';
};
export const PICKING: Readonly<Picking> = {
  ...NO_FILTER,
  at: 'months',
  by: 'date',
  text: '',
  days: '',
  a: 0,
  b: 0,
  alone: '',
};
export const ORDERS: readonly Order[] = ['friends', 'date', 'pass', 'near'];

// the days there are to choose: the months and the weekends the festivals start in, the soonest first
export interface Days {
  readonly months: readonly string[];
  readonly weekends: readonly Weekend<Festival>[];
}
const monthOf = (e: Pick<Festival, 'start_date'>): string => e.start_date.slice(0, 7);
export const daysIn = (all: readonly Festival[], day: string): Days => ({
  months: [...new Set(all.map(monthOf))].sort(),
  weekends: weekendsOf(all, day),
});

// the choices an address gives, what it asked that the page has not named; a festival chosen twice is chosen once
export function readPicking(
  qs: string,
  all: readonly Festival[],
  {
    countries,
    kind,
    day,
  }: { readonly countries: readonly string[]; readonly kind: Mode['kind']; readonly day: string },
): { state: Picking; dropped: string[] } {
  const { months, weekends } = daysIn(all, day);
  const ids = [0, ...all.map((e) => e.id)];
  const asked = new URLSearchParams(qs),
    one = ['a', 'b'].some((k) => ids.includes(Number(asked.get(k) ?? 0), 1)); // a festival chosen, which near is around
  const at = ['months', 'year', ...(one ? ['near'] : []), ...months, ...weekends.map((w) => w.from)];
  const { sort: _order, when: _ahead, ...filters } = allowedChoices(countries, kind);
  const { state, dropped } = readState(qs, PICKING, {
    ...filters,
    at,
    by: ORDERS,
    days: ['', ...at],
    a: ids,
    b: ids,
    alone: ['', 'search', 'weekend'],
  });
  const a = state.a === 0 ? state.b : state.a;
  return { state: { ...state, a, b: state.b === a ? 0 : state.b }, dropped };
}

// The days listed: those chosen; while a name is typed, those chosen since, else the next three months, or the next
// year from days that lie past them.
export function daysOf(s: Readonly<Picking>, day: string): string {
  if (s.text.trim() === '' || s.at === 'months' || s.at === 'year') return s.at;
  if (s.days !== '') return s.days;
  if (s.at === 'near') return 'year';
  const starts = s.at.length === 7 ? `${s.at}-01` : s.at;
  return within({ start_date: starts, end_date: starts }, 'months', day) ? 'months' : 'year';
}

// someone named on the cards who is going: who only may go is said so, and counts for nothing here
const friendsGo = (e: Pick<Festival, 'goers'>): boolean => e.goers.some((g) => g.featured && !unsure(g));

const SOONEST = (a: Festival, b: Festival): number =>
  a.start_date.localeCompare(b.start_date) || a.end_date.localeCompare(b.end_date);
const least = (n: number | null | undefined): number => n ?? 1e9;
const IN_ORDER: Readonly<Record<Order, (a: Festival, b: Festival) => number>> = {
  friends: (a, b) => Number(friendsGo(b)) - Number(friendsGo(a)),
  date: SOONEST,
  pass: (a, b) => least(a.paid?.amount) - least(b.paid?.amount),
  near: (a, b) => least(a.home_km) - least(b.home_km),
};

// the festivals of the days listed, one of them the days around the festival chosen
function on(all: readonly Festival[], at: string, chosen: number, day: string): readonly Festival[] {
  if (at === 'months' || at === 'year') return all.filter((e) => within(e, at, day));
  if (at === 'near') {
    const one = all.find((e) => e.id === chosen);
    return one === undefined ? [] : all.filter((e) => closeBy(one, e));
  }
  if (at.length === 7) return all.filter((e) => monthOf(e) === at);
  return weekendsOf(all, day).find((w) => w.from === at)?.festivals ?? [];
}

// The festivals the choices keep, in their order: those with every word typed in their name, their city or their
// country (named by where).
export function listed(
  all: readonly Festival[],
  s: Readonly<Picking>,
  {
    day,
    max,
    trip,
    where,
  }: {
    readonly day: string;
    readonly max: number | null;
    readonly trip?: ((e: Festival) => number | null) | undefined;
    readonly where: (e: Festival) => string;
  },
): Festival[] {
  const at = daysOf(s, day);
  const typed = fold(s.text).split(' ').filter(Boolean);
  return on(all, at, s.a, day)
    .filter((e) => {
      const said = fold(`${e.title} ${e.city ?? ''} ${where(e)}`);
      return fits(e, s, { max, trip }) && typed.every((word) => said.includes(word));
    })
    .sort((a, b) => IN_ORDER[s.by](a, b) || SOONEST(a, b));
}

// What a tap on a festival chooses: it, taken off when it is chosen already; null when two others are, and stay. With
// none left, there are no days around one to list: the next three months are.
export function tapped(s: Pick<Picking, 'a' | 'b' | 'at' | 'days'>, id: number): Partial<Picking> | null {
  const { a, b } = s;
  if (id === a && b === 0)
    return { a: 0, b: 0, ...(s.at === 'near' && { at: 'months' }), ...(s.days === 'near' && { days: '' }) };
  if (id === a) return { a: b, b: 0 };
  if (id === b) return { a, b: 0 };
  if (a === 0) return { a: id, b: 0 };
  return b === 0 ? { a, b: id } : null;
}

// What a Compare button opens the page with: the list's search and the days of the festivals it is beside (at), with
// the one it is on chosen (chosen). Beside a single festival there is nothing to compare it with, so it is chosen, and
// the page lists its whole month, or the days asked, with every filter dropped, and says so (alone).
const BY: Readonly<Record<Sort, Order>> = { date: 'date', pass: 'pass', trip: 'pass' };
export function opening(
  beside: readonly Festival[],
  at: string,
  { when: _ahead, sort, ...filters }: Readonly<Choices> = DEFAULTS,
  chosen?: Festival,
): Params {
  const one = chosen ?? (beside.length === 1 ? beside[0] : undefined);
  const now: Picking =
    beside.length > 1 || one === undefined
      ? { ...PICKING, ...filters, at, by: BY[sort], a: chosen?.id ?? 0 }
      : {
          ...PICKING,
          at: at === 'months' || at === 'year' ? at : monthOf(one),
          by: BY[sort],
          a: one.id,
          alone: Object.keys(changed(filters, NO_FILTER)).length > 0 ? 'search' : 'weekend',
        };
  return changed(now, PICKING);
}
// the same for a festival's own card: its weekend, among the festivals the list keeps, or all of them
export function openingOn(e: Festival, all: readonly Festival[], day: string, s?: Readonly<Choices>): Params {
  const weekend = weekendsOf(all, day).find((w) => w.festivals.some((x) => x.id === e.id));
  return opening(weekend?.festivals ?? [e], weekend?.from ?? 'months', s, e);
}

// How close in time two festivals are, the first of these that holds: they share a day, so only one of them can be gone
// to (weekend); they start in the same month, whose pay both come out of (month); they start four weeks apart or less
// (weeks); or further (far).
export type Closeness = 'weekend' | 'month' | 'weeks' | 'far';
const CLOSE_DAYS = 28;
const closeBy = (a: Festival, b: Festival): boolean =>
  b.start_date >= addDays(a.start_date, -CLOSE_DAYS) && b.start_date <= addDays(a.start_date, CLOSE_DAYS);
export function closeness(a: Festival, b: Festival): Closeness {
  if (meets(a, { from: b.start_date, to: b.end_date })) return 'weekend';
  if (monthOf(a) === monthOf(b)) return 'month';
  return closeBy(a, b) ? 'weeks' : 'far';
}

// Full passes this close cost about the same, and cities this close are about as far: neither is an advantage.
const ABOUT_THE_SAME = 0.05;
const AS_FAR_KM = 100;
// how much less the first costs than the second: 0 when it does not, or about as much, or either is not known
export function cheaperBy(a: Festival, b: Festival): number {
  if (a.paid === null || b.paid === null || samePrice(a, b)) return 0;
  return Math.max(0, b.paid.amount - a.paid.amount);
}
export const samePrice = (a: Festival, b: Festival): boolean =>
  a.paid !== null &&
  b.paid !== null &&
  Math.abs(a.paid.amount - b.paid.amount) < ABOUT_THE_SAME * Math.min(a.paid.amount, b.paid.amount);
// how much closer to home the first is than the second, in tens of km
export function closerBy(a: Festival, b: Festival): number {
  if (a.home_km === null || b.home_km === null) return 0;
  const km = b.home_km - a.home_km;
  return km < AS_FAR_KM ? 0 : Math.round(km / 10) * 10;
}

// what of a list one has and the other has not, in the list's order, and what both have
export function apart<T>(of: readonly T[], a: ReadonlySet<T>, b: ReadonlySet<T>): readonly [T[], T[], T[]] {
  return [
    of.filter((x) => a.has(x) && !b.has(x)),
    of.filter((x) => b.has(x) && !a.has(x)),
    of.filter((x) => a.has(x) && b.has(x)),
  ];
}
