// Two festivals side by side, over the page they are chosen on: whether both can be gone to, then the key points (the
// friends going, the full pass as it is paid, the best-known teachers and DJs, how far each is, the hotel when it differs, what
// only one of them mentions), and under them, when asked, everything else item by item. What sets the two apart is
// pair.ts's; here it is worded. A quick view (dialog.tsx peek), wider than the others, whose links leave through it.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { createSignal, flush, For, Show } from 'solid-js';
import { written } from './currency.ts';
import { q, sql } from './db.ts';
import { leaving, type Peek, peek } from './dialog.tsx';
import { farthestAirport, type Festival } from './festivals.ts';
import { DANCES } from './finder.ts';
import { sought, trip } from './flights.tsx';
import { MORE_TRAITS, TRAITS } from './icons.ts';
import { away } from './marks.tsx';
import { byMode, type Seen } from './mode.ts';
import { currency } from './money.ts';
import { apart, cheaperBy, type Closeness, closeness, closerBy, samePrice } from './pair.ts';
import { priceWords } from './passes.tsx';
import { friendsSaid } from './plans.tsx';
import { artistHref, eventOnMapHref } from './routes.ts';
import { num, state, str } from './rows.ts';
import { KEY } from './states.ts';
import { dayRange, flightsUrl, home, km, place, scrolling, shortTitle, weekDay } from './ui.ts';
import { type Key, plural, text, where } from './wording.ts';

type Two = readonly [Festival, Festival];

// ----- a row: what it is of, and what each festival has, under its name -----
const row = (what: string, two: Two, cell: (e: Festival, other: Festival) => JSX.Element): JSX.Element => (
  <section class="versus">
    <h3>{what}</h3>
    <div class="sides">
      <For each={two}>
        {(e) => (
          <div>
            <span class="visually-hidden">{`${shortTitle(e)}: `}</span>
            {cell(e, e === two[0] ? two[1] : two[0])}
          </div>
        )}
      </For>
    </div>
  </section>
);
const none = (why: string): JSX.Element => <span class="muted">{why}</span>;
const lines = (of: readonly (string | null)[], otherwise: string): JSX.Element =>
  of.length === 0 ? none(otherwise) : <For each={of}>{(x) => <span class="line">{x}</span>}</For>;
const advantage = (words: string): JSX.Element => <span class="advantage">{words}</span>;

// ----- the key points -----
function friends(e: Festival): JSX.Element {
  const { going, may } = friendsSaid(e.goers);
  if (going === null && may === null) return none('–');
  return [going, may].map((said) =>
    said === null ? null : (
      <span class="line">
        <b>{said.names}</b>
        {` ${said.does}`}
      </span>
    ),
  );
}
function pass(e: Festival, other: Festival): JSX.Element {
  const less = cheaperBy(e, other);
  return [
    e.paid === null ? none(priceWords(e.price) ?? '') : <b class="amount">{e.paid.said}</b>,
    e.promo?.percent_off == null ? null : <span class={['line', 'muted']}>{`with ${e.promo.code}`}</span>,
    less > 0 ? advantage(`${written(less, currency)} cheaper`) : null,
    e.ticket_page === null || e.ticket_page === '' ? null : (
      <span class="line">
        <a href={e.ticket_page} target="_blank" rel="noopener">
          Tickets
          {away()}
        </a>
      </span>
    ),
  ];
}
// who is on the line-up of either, in each role they have there (a couple is one act), the most booked first
const NAMED = { event_id: num, id: num, display_name: str, role: state('role') } as const;
const lineupOf = (two: Two) =>
  q(
    NAMED,
    sql`SELECT ea.event_id, a.id, a.display_name, ea.role FROM event_artists ea JOIN artists a ON a.id = ea.artist_id
    LEFT JOIN artist_stats st ON st.artist_id = a.id
    WHERE ea.event_id IN (?, ?) AND ea.as_couple IS NULL ORDER BY st.bookings DESC, a.display_name`,
    two.map((e) => e.id),
  );
type Named = ReturnType<typeof lineupOf>[number];
const booked = (people: readonly Named[], e: Festival, role: Key<'role'>): Named[] =>
  people.filter((p) => p.event_id === e.id && p.role === role);
const artist = (p: Named): JSX.Element => leaving(dialog().m, artistHref(p.id), p.display_name, 'artist');
const UNANNOUNCED = 'Not announced yet';
const HEADLINERS = [
  [KEY.role.TEACHER, 'Headliners: teachers'],
  [KEY.role.DJ, 'Headliners: DJs'],
] as const;
const HEADS = 3; // of each, in the key points
// the best-known teachers, then the best-known DJs, each when one of the two has announced some
function headliners(two: Two, people: readonly Named[]): JSX.Element {
  const shown = HEADLINERS.filter(([r]) => people.some((p) => p.role === r));
  return shown.length === 0
    ? row('Headliners', two, () => none(UNANNOUNCED))
    : shown.map(([r, what]) =>
        row(what, two, (e) => {
          const names = booked(people, e, r).slice(0, HEADS);
          return names.length === 0 ? none(UNANNOUNCED) : names.map((p) => <span class="line">{artist(p)}</span>);
        }),
      );
}
const atHome = (e: Festival): boolean => e.airport === home().code;
const noFlight = (): string => `In ${home().city}, no flight needed`;
function distance(e: Festival, other: Festival): JSX.Element {
  if (atHome(e)) return <b>{`In ${home().city}`}</b>;
  const closer = closerBy(e, other);
  return [
    e.home_km === null ? none('–') : <b>{km(e.home_km)}</b>,
    closer > 0 ? advantage(`${km(closer)} closer`) : null,
  ];
}
const HOTELS = [KEY.feature.ALL_IN_ONE, KEY.feature.PARTNER_HOTEL] as const;
const hotelOf = (e: Festival): string | null => {
  if (e.features.has(KEY.feature.ALL_IN_ONE)) return text('feature', KEY.feature.ALL_IN_ONE, {}, 'compared');
  return e.features.has(KEY.feature.PARTNER_HOTEL) ? text('feature', KEY.feature.PARTNER_HOTEL) : null;
};
const hotel = (e: Festival): JSX.Element => hotelOf(e) ?? none('Not mentioned');
// the highlights that are of the programme: the hotel has a row of its own, and a price's are with the price
const ELSEWHERE: ReadonlySet<string> = new Set([...HOTELS, KEY.feature.PROMO_CODE, KEY.feature.GROUP_DEALS]);
const PROGRAMME: readonly Key<'feature'>[] = [...TRAITS, ...MORE_TRAITS]
  .map(([k]) => k)
  .filter((k) => !ELSEWHERE.has(k));
const MENTIONED = 3; // of what only one mentions, in the key points
// with flight prices, the cheapest seen to each, when one is
const flight = (two: Two): JSX.Element =>
  byMode({
    without: () => null,
    with: (fares) => {
      const seen = new Map<Festival, Seen | null>(two.map((e) => [e, fares.seen(e)]));
      return two.every((e) => seen.get(e) === null)
        ? null
        : row('Flight', two, (e) => {
            if (atHome(e)) return noFlight();
            const s = seen.get(e);
            return s == null
              ? none('No price seen')
              : [<b>{s.price.said}</b>, <span class={['line', 'muted']}>{`to ${s.airport}, seen ${s.ago}`}</span>];
          });
    },
  });

const FULL_PASS = text('pass_kind', KEY.pass_kind.FULL);
function keyPoints(two: Two, people: readonly Named[]): JSX.Element {
  const [a, b] = two;
  const [onlyA, onlyB] = apart(PROGRAMME, a.features, b.features);
  const known = two.some((e) => {
    const { going, may } = friendsSaid(e.goers);
    return going !== null || may !== null;
  });
  return [
    known ? row('Friends', two, friends) : null,
    row(samePrice(a, b) ? `${FULL_PASS}: about the same price` : FULL_PASS, two, pass),
    headliners(two, people),
    row(`From ${home().city}`, two, distance),
    flight(two),
    hotelOf(a) === hotelOf(b) ? null : row('Hotel', two, hotel),
    onlyA.length + onlyB.length === 0
      ? null
      : row('Only one mentions', two, (e) =>
          lines(
            (e === a ? onlyA : onlyB).slice(0, MENTIONED).map((k) => text('feature', k)),
            '–',
          ),
        ),
  ];
}

// ----- everything else -----
const DAY_MS = 864e5;
// the nights to sleep there, and the day to go home when it is after the festival's last (its last party ends then)
function stay(e: Festival): string {
  const nights = Math.round((Date.parse(e.back_day) - Date.parse(e.start_date)) / DAY_MS);
  return `${plural(nights, 'night')}${e.back_day > e.end_date ? `, home on ${weekDay(e.back_day)}` : ''}`;
}
const airportNamed = (name: string): string => (/airport/iu.test(name) ? name : `${name} airport`);
function gettingThere(e: Festival): JSX.Element {
  if (atHome(e)) return noFlight();
  const quickest = e.options.find((o) => o.minutes !== null);
  const said = quickest === undefined ? null : trip(quickest);
  return [
    e.options.length === 0
      ? none(`No airport within ${km(farthestAirport())}`)
      : said === null || quickest === undefined
        ? none('Trip from the airport not known')
        : `${said} from ${airportNamed(quickest.name)}`,
    sought(e) ? (
      <span class="line">
        <a href={flightsUrl(e.search.token)} target="_blank" rel="noopener">
          Compare flights
          {away()}
        </a>
      </span>
    ) : null,
  ];
}
const ROLES = where('role', 'view').filter((r) => r !== KEY.role.ORGANISER);
function lineups(two: Two, people: readonly Named[]): JSX.Element {
  const shown = ROLES.filter((r) => people.some((p) => p.role === r));
  return shown.length === 0
    ? row('Line-up', two, () => none(UNANNOUNCED))
    : shown.map((r) =>
        row(text('role', r), two, (e) => {
          const names = booked(people, e, r);
          return names.length === 0 ? none(UNANNOUNCED) : names.map((p, i) => [i === 0 ? null : ', ', artist(p)]);
        }),
      );
}
function everything(two: Two, people: readonly Named[]): JSX.Element {
  const [a, b] = two;
  const [dancesA, dancesB, dances] = apart(DANCES, a.styles, b.styles);
  const [onlyA, onlyB, both] = apart(PROGRAMME, a.features, b.features);
  const same = [...dances.map((g) => text('genre', g)), ...both.map((k) => text('feature', k))];
  return [
    <h2>When and where</h2>,
    row('Dates', two, (e) => [
      <b>{`${weekDay(e.start_date)} – ${weekDay(e.end_date)}`}</b>,
      <span class={['line', 'muted']}>{stay(e)}</span>,
    ]),
    hotelOf(a) === hotelOf(b) ? row('Hotel', two, hotel) : null,
    row('Getting there', two, gettingThere),
    <h2>Who is there</h2>,
    lineups(two, people),
    <h2>What it is like</h2>,
    dancesA.length + dancesB.length === 0
      ? null
      : row('Dances only one has', two, (e) =>
          lines(
            (e === a ? dancesA : dancesB).map((g) => text('genre', g)),
            '–',
          ),
        ),
    onlyA.length + onlyB.length === 0
      ? null
      : row('On the programme, only one mentions', two, (e) =>
          lines(
            (e === a ? onlyA : onlyB).map((k) => text('feature', k)),
            '–',
          ),
        ),
    same.length === 0 ? null : (
      <section class="versus">
        <h3>The same at both</h3>
        <p>{same.join(', ')}</p>
      </section>
    ),
  ];
}

// whether both can be gone to
const TIMING: Readonly<Record<Closeness, string>> = {
  weekend: 'Same weekend: it is one or the other',
  month: 'Same month: you could do both, on the same month’s pay',
  weeks: 'Within 4 weeks: you could do both, but close together',
  far: 'More than 4 weeks apart: you could do both',
};

// the comparison, drawn when first opened
let view: Peek | undefined;
const dialog = (): Peek => {
  view ??= peek('compared-title', 'compared');
  return view;
};
// Opens the comparison of two festivals, from the button that asked (from): the key points, until everything is asked.
export function openCompared(two: Two, from?: Element | null): void {
  const v = dialog(),
    people = lineupOf(two);
  const [full, setFull] = createSignal(false);
  let details: HTMLDivElement | undefined, top: HTMLDivElement | undefined;
  const toggle = () => {
    flush(() => setFull((was) => !was));
    // the body alone scrolls, so the names stay in sight (scrollIntoView would move the dialog's own box too)
    const to = full() ? details : top,
      body = to?.closest('.peek-body');
    if (!to || !body) return;
    const by = to.getBoundingClientRect().top - body.getBoundingClientRect().top;
    body.scrollBy({ top: by, behavior: scrolling() });
  };
  v.show({
    title: TIMING[closeness(...two)],
    sub: () => (
      <span class="sides">
        <For each={two}>
          {(e) => (
            <span>
              {leaving(v.m, eventOnMapHref(e.id), <b>{shortTitle(e)}</b>)}
              <span class="line">
                {place(e)}
                {` · ${dayRange(e.start_date, e.end_date)}`}
              </span>
            </span>
          )}
        </For>
      </span>
    ),
    body: () => [
      <div
        ref={(el) => {
          top = el;
        }}
      >
        {keyPoints(two, people)}
      </div>,
      <div
        ref={(el) => {
          details = el;
        }}
        class="in-full"
      >
        <Show when={full()}>{everything(two, people)}</Show>
      </div>,
    ],
    foot: () => (
      <button type="button" class="compare-btn" aria-expanded={full() ? 'true' : 'false'} onClick={toggle}>
        {full() ? 'Show only the key points' : 'Compare everything'}
      </button>
    ),
  });
  v.m.open(from);
}
