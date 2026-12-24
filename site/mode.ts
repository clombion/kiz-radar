// Which design the site is drawn in: with flight prices, or without. The data decides: site.json's prices_until is the
// last day the site shows a flight price the build published (pipeline/build_site_db.py), null when it published none,
// as while pipeline/site.toml lets the site show none. So a site whose searches stop is the design without flight
// prices again once its last price is too old, with nothing to switch.
//
// What a search found is read here alone (house/fares), from the view of the fresh ones, and reaches a page only through
// Fares, which the design with flight prices alone has: a page shows no price in the other, nor a stale one. What
// differs by design is a table with a row for each (byMode, or a record of Mode's kinds), so that neither is forgotten.
import { ago } from './days.ts';
import { freshDay, q, site, sql } from './db.ts';
import type { Compared, Festival } from './festivals.ts';
import { approximately, convert, rounded } from './money.ts';
import { num, opt, state, str } from './rows.ts';
import { KEY } from './states.ts';
import { home } from './ui.ts';

const { PRICED, LISTED, NO_FLIGHT } = KEY.fare_standing;

// what the latest search of a festival's stay to one airport found, and how long ago ("3 days ago"); with a cheaper
// trip on separate tickets when a reseller has one
export type Checked = {
  readonly ago: string;
  readonly transfer: { readonly said: string; readonly airlines: string } | null;
} & (
  | {
      readonly standing: typeof PRICED;
      readonly price: Compared; // the return's, on one ticket
      readonly stops: string | null; // "1 stop out"; null when not known
      readonly resold: string | null; // the airlines flying it, when the price is a reseller's
    }
  | { readonly standing: typeof LISTED | typeof NO_FLIGHT }
);
// a price seen: which airport it is to, and that airport's city
export interface Seen {
  readonly airport: string;
  readonly city: string;
  readonly price: Compared;
  readonly ago: string;
}
export interface Fares {
  // what is known of a festival's flight to one of its airports, null when no fresh search says anything
  readonly checkOf: (e: Festival, airport: string) => Checked | null;
  // the cheapest price seen to a festival's airports, null when none is
  readonly seen: (e: Festival) => Seen | null;
  // the cheapest price seen to any of some festivals
  readonly least: (of: readonly Festival[]) => Seen | null;
  // what a festival's full pass and flight cost together, in the visitor's currency: the pass alone in the home city;
  // null when either has no price to compare
  readonly tripOf: (e: Festival) => number | null;
  // how many of the festivals still to fly to have a price: "12 of 38 have a flight price", said wherever festivals
  // are compared by one
  readonly coverage: (of: readonly Festival[]) => string;
}
export type Mode = { readonly kind: 'without' } | { readonly kind: 'with'; readonly fares: Fares };

// "direct out", "1 stop out, direct back": each way it is known; null when the way out is not
const stopping = (n: number): string => (n === 0 ? 'direct' : `${n}\u00a0${n === 1 ? 'stop' : 'stops'}`);
const stopsSaid = (out: number | null, back: number | null): string | null =>
  out === null ? null : `${stopping(out)} out${back === null ? '' : `, ${stopping(back)} back`}`;
// a price in euros, which changes by the hour, as the page shows it and compares it: about, in every currency; null
// when no rate converts it
function priceOf(euros: number): Compared | null {
  const n = convert(euros);
  if (n === null) return null;
  const amount = rounded(n);
  return { amount, said: approximately(amount) };
}

const CHECK = {
  airport: str,
  out_day: str,
  back_day: str,
  standing: state('fare_standing'),
  searched_at: str,
  price: opt(num),
  stops_out: opt(num),
  stops_back: opt(num),
  resold: opt(str),
  transfer_price: opt(num),
  transfer_airlines: opt(str),
} as const;
// a search is of an airport and the days out and back: a price is only ever of the trip the page links to
const tripKey = (airport: string, out: string, back: string): string => `${airport} ${out} ${back}`;
function checks(day: string): ReadonlyMap<string, Checked> {
  const found = new Map<string, Checked>();
  for (const r of q(CHECK, sql`SELECT * FROM fresh_checks`)) {
    const transfer = r.transfer_price === null ? null : priceOf(r.transfer_price);
    const said = {
      ago: ago(r.searched_at, day),
      transfer:
        transfer === null || r.transfer_airlines === null
          ? null
          : { said: transfer.said, airlines: r.transfer_airlines },
    };
    const price = r.price === null ? null : priceOf(r.price);
    const key = tripKey(r.airport, r.out_day, r.back_day);
    if (r.standing === PRICED && price !== null)
      found.set(key, {
        ...said,
        standing: r.standing,
        price,
        stops: stopsSaid(r.stops_out, r.stops_back),
        resold: r.resold,
      });
    else if (r.standing === LISTED || r.standing === NO_FLIGHT) found.set(key, { ...said, standing: r.standing });
  }
  return found;
}

const cheaper = (a: Seen | null, b: Seen | null): Seen | null =>
  a === null || (b !== null && b.price.amount < a.price.amount) ? b : a;
// the fares on a day, read as the first is asked: a page is drawn before the database is in
function faresOn(day: string): Fares {
  let read: ReadonlyMap<string, Checked> | undefined;
  const checkOf = (e: Festival, airport: string): Checked | null => {
    if (e.search === null) return null;
    read ??= checks(day);
    return read.get(tripKey(airport, e.search.out, e.search.back)) ?? null;
  };
  const seen = (e: Festival): Seen | null =>
    e.options.reduce<Seen | null>((least, { airport, city }) => {
      const c = checkOf(e, airport);
      return c?.standing === PRICED ? cheaper(least, { airport, city, price: c.price, ago: c.ago }) : least;
    }, null);
  return {
    checkOf,
    seen,
    least: (of) => of.reduce<Seen | null>((least, e) => cheaper(least, seen(e)), null),
    tripOf: (e) => {
      if (e.pass === null || !e.upcoming) return null;
      if (e.airport === home().code) return e.pass.amount;
      const flight = seen(e);
      return flight === null ? null : rounded(e.pass.amount + flight.price.amount);
    },
    coverage: (of) => {
      const flown = of.filter((e) => e.search !== null);
      const priced = flown.filter((e) => seen(e) !== null).length;
      return `${priced} of ${flown.length} ${priced === 1 ? 'has' : 'have'} a flight price`;
    },
  };
}

// the design on the visitor's day; its fares kept while the day is the same
let kept: { readonly day: string; readonly mode: Mode } | undefined;
export function mode(): Mode {
  const { prices_until: until } = site();
  const day = freshDay();
  if (until === null || day > until) return { kind: 'without' };
  if (kept?.day !== day) kept = { day, mode: { kind: 'with', fares: faresOn(day) } };
  return kept.mode;
}
// what a part of the page is in the design it is drawn in: a row for each, the one with flight prices given them
export function byMode<T>(table: { readonly without: () => T; readonly with: (fares: Fares) => T }): T {
  const now = mode();
  return now.kind === 'with' ? table.with(now.fares) : table.without();
}

// the SQL page's example of the prices the site shows
export const PRICES_QUERY = `SELECT airport, out_day, back_day, price, substr(searched_at, 1, 10) AS seen
FROM fresh_checks WHERE price IS NOT NULL ORDER BY price;`;
