// Countries: which scenes are worth a trip from home. One row per country: what's coming up, what a full pass costs
// there and how far it is, and what the scene is like.

import type { JSX } from 'kiz-jsx/jsx-runtime';
import { createMemo, For } from 'solid-js';
import { artistCountries } from './artists.tsx';
import { check, chosen, leftOut, segments } from './controls.tsx';
import { one, q, sql } from './db.ts';
import { cheapest, type Compared, type Festival, festivals } from './festivals.ts';
import { mode, type Mode, type Seen } from './mode.ts';
import { under } from './money.ts';
import type { ViewProps } from './mount.tsx';
import { artistsHref, changed, countriesHref, festivalsHref, mapHref, readState } from './routes.ts';
import { num, opt, str } from './rows.ts';
import { countryName, flag, home, km, monthYear } from './ui.ts';

// sorted by: festivals coming up, the cheapest full pass, the cheapest flight, the nearest festival, the share of visiting artists; what a
// country is sorted by is the design's (mode.ts)
type Sort = 'upcoming' | 'pass' | 'flight' | 'near' | 'open';
const SORTS: Readonly<Record<Mode['kind'], readonly (readonly [Sort, string])[]>> = {
  without: [
    ['upcoming', 'Coming up'],
    ['pass', 'Pass'],
    ['near', 'Nearest'],
    ['open', 'Artists'],
  ],
  with: [
    ['upcoming', 'Coming up'],
    ['pass', 'Pass'],
    ['flight', 'Flight'],
    ['near', 'Nearest'],
    ['open', 'Artists'],
  ],
};

// share of teacher and DJ bookings that go to artists from elsewhere, in words
const scene = (pct: number | null) =>
  pct == null
    ? null
    : pct >= 50
      ? 'Mostly visiting artists'
      : pct >= 25
        ? 'Local and visiting artists'
        : 'Mostly local artists';

const DEFAULTS: { sort: Sort; all: number } = { sort: 'upcoming', all: 0 };
// a country's line, from country_stats and its festivals coming up
const COUNTRY = {
  country_code: str,
  events: num,
  taxi_dancers: num,
  avg_lineup: opt(num),
  imported_pct: opt(num),
  unknown_country: num,
  upcoming: opt(num),
} as const;
type Country = { [K in keyof typeof COUNTRY]: ReturnType<(typeof COUNTRY)[K]> } & {
  readonly name: string;
  readonly pass: Compared | null; // the cheapest full pass of its festivals coming up
  readonly flight: Seen | null; // the cheapest flight seen to any of them, on a site with flight prices
  readonly near: Near | null; // the nearest of them to the home city
};
// the nearest of a country's festivals coming up: how far, in which city, and whether they are all in that one city
interface Near {
  readonly km: number;
  readonly city: string;
  readonly alone: boolean;
}
function nearest(of: readonly Festival[]): Near | null {
  const placed = of.flatMap((e) => (e.home_km === null || e.city === null ? [] : [{ km: e.home_km, city: e.city }]));
  const [first] = placed.toSorted((a, b) => a.km - b.km);
  return first === undefined ? null : { ...first, alone: new Set(of.map((e) => e.city_key)).size === 1 };
}

export function countries({ qs }: ViewProps): JSX.Element {
  const design = mode();
  const sorts = SORTS[design.kind];
  const read = readState(qs, DEFAULTS, { sort: sorts.map(([v]) => v), all: [0, 1] });
  const [st, set] = chosen<Readonly<typeof DEFAULTS>>(read.state, (now) => countriesHref(changed(now, DEFAULTS)));
  const withArtists = new Set(artistCountries());
  const coming = new Map<string | null, Festival[]>();
  for (const e of festivals()) coming.set(e.country_code, [...(coming.get(e.country_code) ?? []), e]);
  // "coming up" runs from today to the last listed festival; most are only listed a few months ahead
  const last = one({ d: opt(str) }, sql`SELECT max(start_date) AS d FROM event_rows WHERE upcoming`)?.d ?? null;
  const rows: Country[] = q(
    COUNTRY,
    sql`SELECT cs.*, u.upcoming FROM country_stats cs
      LEFT JOIN (SELECT country_code, sum(upcoming) AS upcoming FROM event_rows GROUP BY country_code) u
        ON u.country_code = cs.country_code
      WHERE cs.country_code IS NOT NULL`,
  ).map((r) => {
    const there = coming.get(r.country_code) ?? [];
    return {
      ...r,
      name: countryName(r.country_code),
      pass: cheapest(there),
      flight: design.kind === 'with' ? design.fares.least(there) : null,
      near: nearest(there),
    };
  });
  const up = (r: Country) => r.upcoming ?? 0;
  const orders: Record<Sort, (a: Country, b: Country) => number> = {
    upcoming: (a, b) => up(b) - up(a) || b.events - a.events,
    pass: (a, b) => (a.pass?.amount ?? 1e9) - (b.pass?.amount ?? 1e9) || up(b) - up(a),
    flight: (a, b) => (a.flight?.price.amount ?? 1e9) - (b.flight?.price.amount ?? 1e9) || up(b) - up(a),
    near: (a, b) => (a.near?.km ?? 1e9) - (b.near?.km ?? 1e9) || up(b) - up(a),
    open: (a, b) => (b.imported_pct ?? -1) - (a.imported_pct ?? -1) || up(b) - up(a),
  };
  const shown = createMemo(() => {
    const { all, sort } = st();
    return rows.filter((r) => all !== 0 || (r.upcoming ?? 0) > 0).sort(orders[sort]);
  });

  return (
    <>
      {leftOut(read.dropped)}
      <section class="countries-page">
        <header class="page-intro">
          <h1>Where the scenes are</h1>
          <p>
            {`Every country with festivals in the listings: how many are coming up, how far they are from ${home().city}, what a full pass costs, and whether the line-ups are mostly local or international.`}
          </p>
        </header>
        <div class="map-bar">
          <span class="sort-label">Sort by</span>
          {segments(
            'Order',
            sorts,
            () => st().sort,
            (sort) => set({ sort }),
          )}
          {check(' Include countries with nothing coming up', read.state.all !== 0, (on) => set({ all: on ? 1 : 0 }))}
        </div>
        <p class="list-summary">
          {`${shown().length} countries${st().all || last === null ? ' in the listings' : ` with festivals until ${monthYear(last)}`}`}
          {design.kind === 'with' && st().sort === 'flight' ? `\u00a0· ${design.fares.coverage(festivals())}` : null}
        </p>
        <ul class="country-list">
          <For each={shown()}>{(r) => row(r, withArtists)}</For>
        </ul>
      </section>
    </>
  );
}

// what a full pass costs in a country with festivals coming up, and how far the nearest of them is:
//   🎟 Full passes from ~750 kr · nearest 1 297 km (Paris)
function passLine(r: Country): JSX.Element {
  if ((r.upcoming ?? 0) === 0) return null;
  const cheap = r.pass !== null && under(r.pass.amount, 'pass', 'cheap');
  return (
    <p class={['flight', cheap && 'easy']}>
      {'🎟 '}
      {r.pass === null ? (
        <span class="muted">No pass price yet</span>
      ) : (
        <>
          {'Full passes from '}
          <strong>{r.pass.said}</strong>
        </>
      )}
      {r.near === null ? null : `\u00a0· ${r.near.alone ? '' : 'nearest '}${km(r.near.km)} (${r.near.city})`}
    </p>
  );
}
// the cheapest flight seen to any of a country's festivals coming up, and the city it is to: "✈ seen from ~2 060 kr to
// Paris"
function flightLine({ flight }: Country): JSX.Element {
  if (flight === null) return null;
  return (
    <p class={['flight', under(flight.price.amount, 'flight', 'cheap') && 'easy']}>
      {'✈ seen from '}
      <strong>{flight.price.said}</strong>
      {` to ${flight.city}`}
    </p>
  );
}
// what kind of scene it is, and how big its line-ups are
function sceneLine(r: Country): JSX.Element {
  const line = [
    scene(r.imported_pct),
    r.avg_lineup !== null && r.avg_lineup >= 1 ? `about ${Math.round(r.avg_lineup)} per festival` : null,
  ]
    .filter(Boolean)
    .join(', ');
  if (!line) return null;
  const title =
    r.imported_pct === null
      ? undefined
      : `${r.imported_pct}% of teacher and DJ bookings go to artists from other countries${r.unknown_country ? ` (${r.unknown_country} of unknown country)` : ''}`;
  return (
    <p class="c-fact" title={title}>
      {line}
    </p>
  );
}
function row(r: Country, artists: ReadonlySet<string>): JSX.Element {
  const upcoming = (r.upcoming ?? 0) > 0;
  return (
    <li class="country-row">
      <div class="c-head">
        <h2>
          <span class="c-flag" aria-hidden="true">
            {flag(r.country_code)}
          </span>
          {r.name}
        </h2>
        <p class="c-num">
          <strong>{r.upcoming}</strong>
          <span>{r.upcoming === 1 ? 'festival coming up' : 'festivals coming up'}</span>
        </p>
      </div>
      {passLine(r)}
      {flightLine(r)}
      {sceneLine(r)}
      {r.taxi_dancers ? (
        <p class="c-fact">{`${r.taxi_dancers} of its ${r.events} listed festivals with taxi dancers`}</p>
      ) : null}
      <p class="c-links">
        {upcoming ? (
          <>
            <a href={festivalsHref({ country: r.country_code, when: 'year' })}>Festivals</a>
            {' · '}
          </>
        ) : null}
        <a href={mapHref({ country: r.country_code, when: upcoming ? 'upcoming' : 'all' })}>Map</a>
        {/* the artist list narrowed to it, where the list has it (artists.artistCountries) */}
        {artists.has(r.country_code) ? (
          <>
            {' · '}
            <a href={artistsHref({ country: r.country_code })}>Artists</a>
          </>
        ) : null}
      </p>
    </li>
  );
}
