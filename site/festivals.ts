// The festivals the site works with, in the shape every card expects, and the small helpers the festival
// views share.

import { freshDay, one, q, sql } from './db.ts';
import { DANCES } from './finder.ts';
import { money, shown } from './money.ts';
import { priceToday } from './passes.tsx';
import { type Goer, goersOf } from './plans.tsx';
import { headline, type PriceLine } from './pricing.ts';
import { EVENT, type EventRow, num, opt, states, str } from './rows.ts';
import { KEY } from './states.ts';
import { type Key, text } from './wording.ts';

// A search of Google Flights for a festival's stay, from home: the day it flies out and the day it flies back, the
// token of the search that compares every airport it flies to (ui.ts flightsUrl), and each airport's own.
export interface Search {
  readonly out: string;
  readonly back: string;
  readonly token: string;
  readonly airports: ReadonlyMap<string, string>; // each airport's token, by its code
}

// an airport a festival can fly to: where, and how far from the festival's city
export interface Option {
  readonly airport: string;
  readonly name: string;
  readonly city: string;
  readonly km: number;
  // the quickest trip by public transport from its terminal into the festival's city: how long it takes, the changes
  // it makes and its vehicles, in order; no minutes when none is known
  readonly minutes: number | null;
  readonly changes: number | null;
  readonly modes: readonly Key<'ground_mode'>[];
}

// a price to compare: the amount in the visitor's currency as the page shows it, and as it is written ("~750 kr")
export interface Compared {
  readonly amount: number;
  readonly said: string;
}
// a festival's full pass today to compare, less a percentage of it when a code of ours takes one off
const compared = (price: PriceLine, percentOff = 0): Compared | null => {
  const tier = headline(price);
  if (tier === null) return null;
  const pays = Math.round(tier.amount * (100 - percentOff)) / 100;
  const amount = shown(pays, tier.currency);
  return amount === null ? null : { amount, said: money(pays, tier.currency) };
};
// the cheapest of some festivals' prices to compare, null when none has one
export const cheapest = (of: readonly Pick<Festival, 'pass'>[]): Compared | null =>
  of.reduce<Compared | null>(
    (least, e) => (e.pass !== null && (least === null || e.pass.amount < least.amount) ? e.pass : least),
    null,
  );

// a promo code of ours for a festival
interface Promo {
  readonly code: string;
  readonly offer: string | null; // what it gives, in words, when known
  readonly percent_off: number | null; // how much of the full pass it takes off, when it is that
}

// A festival as every card has it: its row with the airports it can fly to (options), the search of its stay's flights
// while it is still to fly to (event_searches: none once the day it flies out on has passed, nor for one at home,
// cancelled or no longer listed), the best-known names on its line-up, its genres (event_stats: its description's and
// its kizomba-world tags), what its card says of its price today (passes.tsx), and the price it is compared by (pass):
// its full pass today (pricing.ts headline), null when it has none or no rate converts it; and that pass as someone
// with our promo code pays it (paid): the same when no code of ours takes a percentage off.
export type Festival = Omit<EventRow, 'features'> & {
  readonly features: ReadonlySet<Key<'feature'>>;
  readonly promo: Promo | null;
  readonly goers: readonly Goer[];
  readonly headliners: readonly { readonly id: number; readonly name: string }[];
  readonly styles: ReadonlySet<Key<'genre'>>;
  readonly options: readonly Option[]; // every airport it can fly to but home's, in their order
  readonly search: Search | null;
  readonly price: PriceLine;
  readonly pass: Compared | null;
  readonly paid: Compared | null;
};

// how far from its city an airport a festival flies to can be, in km (pipeline/airports.py MAX_AIRPORT_KM)
let farthest: number | undefined;
export function farthestAirport(): number {
  farthest ??= Number(one({ value: str }, sql`SELECT value FROM meta WHERE key = 'max_airport_km'`)?.value);
  return farthest;
}

let cache:
  | {
      heads: Map<number, { id: number; name: string }[]>;
      options: Map<number, Option[]>; // by festival
      promos: Map<number, Promo>;
    }
  | undefined;
function details() {
  if (!cache) {
    const heads = new Map<number, { id: number; name: string }[]>();
    // the three best-known teachers and DJs of each festival (couples count as one act, someone listed as both
    // teacher and DJ is one name), the most booked first
    for (const r of q(
      { event_id: num, id: num, display_name: str },
      sql`SELECT event_id, id, display_name FROM (
        SELECT ea.event_id, a.id, a.display_name,
          row_number() OVER (PARTITION BY ea.event_id ORDER BY st.bookings DESC, a.id) AS n
        FROM (SELECT DISTINCT event_id, artist_id FROM event_artists WHERE role IN (?, ?) AND as_couple IS NULL) ea
        JOIN artists a ON a.id = ea.artist_id JOIN artist_stats st ON st.artist_id = a.id
      ) WHERE n <= 3 ORDER BY event_id, n`,
      [KEY.role.TEACHER, KEY.role.DJ],
    ))
      heads.set(r.event_id, [...(heads.get(r.event_id) ?? []), { id: r.id, name: r.display_name }]);
    // each festival's airports, in their order (event_airports rank: the one its search compares them in); home is
    // none
    const options = new Map<number, Option[]>();
    for (const { event_id, ...at } of q(
      {
        event_id: num,
        airport: str,
        name: str,
        city: str,
        km: num,
        minutes: opt(num),
        changes: opt(num),
        modes: states('ground_mode'),
      },
      sql`SELECT ea.event_id, ea.airport, a.name, a.city, ea.km, ea.minutes, ea.changes, ea.modes
      FROM event_airports ea JOIN airports a ON a.code = ea.airport
      WHERE a.home = 0 ORDER BY ea.event_id, ea.rank`,
    ))
      options.set(event_id, [...(options.get(event_id) ?? []), at]);
    const promos = new Map(
      q(
        { event_id: num, code: str, offer: opt(str), percent_off: opt(num) },
        sql`SELECT event_id, code, offer, percent_off FROM event_promos`,
      ).map(({ event_id, ...promo }) => [event_id, promo]),
    );
    cache = { heads, options, promos };
  }
  return cache;
}
// The searches the site links to on the visitor's day, by festival: read again on a new day, as a search is linked
// through the day it flies out on.
let linked: { day: string; searches: ReadonlyMap<number, Search> } | undefined;
function searches(): ReadonlyMap<number, Search> {
  const day = freshDay();
  if (linked?.day !== day) {
    const airports = new Map<number, Map<string, string>>();
    for (const a of q(
      { event_id: num, airport: str, token: str },
      sql`SELECT event_id, airport, token FROM airport_searches`,
    ))
      airports.set(a.event_id, (airports.get(a.event_id) ?? new Map<string, string>()).set(a.airport, a.token));
    linked = {
      day,
      searches: new Map(
        q(
          { event_id: num, out_day: str, back_day: str, token: str },
          sql`SELECT event_id, out_day, back_day, token FROM event_searches`,
        ).map((s) => [
          s.event_id,
          { out: s.out_day, back: s.back_day, token: s.token, airports: airports.get(s.event_id) ?? new Map() },
        ]),
      ),
    };
  }
  return linked.searches;
}
export function withDetails(rows: readonly EventRow[]): Festival[] {
  const { heads, options, promos } = details();
  const sought = searches();
  return rows.map((e) => {
    const price = priceToday(e),
      promo = promos.get(e.id) ?? null;
    return {
      ...e,
      features: new Set(e.features),
      promo,
      goers: goersOf(e.id),
      headliners: heads.get(e.id) ?? [],
      styles: new Set(e.genres),
      options: options.get(e.id) ?? [],
      search: sought.get(e.id) ?? null,
      price,
      pass: compared(price),
      paid: compared(price, promo?.percent_off ?? 0),
    };
  });
}

// Everything still to come, built once a day for the festival list and search alike (the database doesn't change).
// They are built again on a new day (past midnight, the page left open), as where each festival stands is the day's.
let upcoming: { day: string; festivals: readonly Festival[] } | undefined;
export function festivals(): readonly Festival[] {
  const day = freshDay();
  if (upcoming?.day !== day)
    upcoming = { day, festivals: withDetails(q(EVENT, sql`SELECT * FROM event_rows WHERE upcoming`)) };
  return upcoming.festivals;
}

// the genres a card names, at most four
export const styleLine = (e: Pick<Festival, 'styles'>): string =>
  DANCES.filter((g) => e.styles.has(g))
    .slice(0, 4)
    .map((g) => text('genre', g))
    .join(' · ');
