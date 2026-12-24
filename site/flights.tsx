// Getting to a festival, over the page: the days of its stay and a link to the search of Google Flights that compares
// every airport it can fly to on them; then each airport (its options, in the order the search compares them), with
// how far it is from the festival, how long public transport takes and a link to its own search for the stay. A quick
// view (dialog.tsx peek): a dialog, the focus kept in it and given back to the button that opened it, closed by ×,
// Escape, a tap outside or the back button.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { For } from 'solid-js';
import { own } from './bits.ts';
import { type Peek, peek } from './dialog.tsx';
import type { Festival, Option, Search } from './festivals.ts';
import { away } from './marks.tsx';
import { byMode, type Checked } from './mode.ts';
import { KEY } from './states.ts';
import { about, flightsUrl, home, km, stayDays } from './ui.ts';
import { joinedText, plural, say, text } from './wording.ts';

let view: Peek | undefined;
const flightsDialog = (): Peek => {
  view ??= peek('flights-title');
  return view;
};

// a link to a search of Google Flights, in a new tab
const searchLink = (token: string, words: string): JSX.Element => (
  <a href={flightsUrl(token)} target="_blank" rel="noopener">
    {words}
    {away()}
  </a>
);
// a festival still to fly to: one with the search of its stay's flights
export type Sought = Festival & { readonly search: Search };
export const sought = (e: Festival): e is Sought => e.search !== null;

// the search that compares every airport of the festival's stay; of its one airport, by its name
function compareAll(e: Sought): JSX.Element {
  const [only, ...others] = e.options;
  const words =
    only !== undefined && others.length === 0
      ? `Flights to ${only.name} on Google Flights`
      : `Compare all ${e.options.length} airports on Google Flights`;
  return <p class="flight-all">{searchLink(e.search.token, words)}</p>;
}

// how long the trip by public transport from an airport takes, by what, with how many changes ("about 40 min by tram
// and train, 1 change"), each vehicle's word once; null when no trip is known
export function trip({ minutes, changes, modes }: Option): string | null {
  if (minutes === null) return null;
  const by = joinedText([...new Set(modes.map((m) => text('ground_mode', m)))]);
  const changing = changes !== null && changes > 0 ? `, ${plural(changes, 'change').replace(' ', '\u00a0')}` : '';
  return `${about(minutes)} by ${by}${changing}`;
}

// a reseller's price, by the airlines it is likely cheaper from
const resoldSaid = (airlines: string): string => text('fare_vendor', KEY.fare_vendor.KIWI, { airlines }, 'airlines');
const found = (c: Checked): JSX.Element =>
  c.standing === KEY.fare_standing.PRICED ? (
    <p>
      {say(
        'fare_standing',
        c.standing,
        { price: <strong>{c.price.said}</strong>, stops: c.stops, ago: c.ago },
        c.stops === null ? undefined : 'stops',
      )}
      {c.resold === null ? null : <span class="muted">{`\u00a0· ${resoldSaid(c.resold)}`}</span>}
    </p>
  ) : (
    <p class="muted">{text('fare_standing', c.standing, { ago: c.ago })}</p>
  );
const transferSaid = (t: NonNullable<Checked['transfer']>): JSX.Element => (
  <p class="muted">
    {`${t.said}\u00a0· ${text('fare_ticket', KEY.fare_ticket.SELF_TRANSFER)}\u00a0· ${resoldSaid(t.airlines)}`}
  </p>
);
// With flight prices, what the latest search of the stay to an airport found: "~2 080 kr · 1 stop out · seen 3 days ago",
// or that there is no flight, or none with a price; and a cheaper trip on separate tickets when there is one. Nothing
// while no search of the last days says any of it.
const checkSaid = (e: Sought, airport: string): JSX.Element =>
  byMode({
    without: () => null,
    with: (fares) => {
      const c = fares.checkOf(e, airport);
      return c === null ? null : [found(c), c.transfer === null ? null : transferSaid(c.transfer)];
    },
  });

const after = (said: string | null): string => (said === null ? '' : `\u00a0· ${said}`);
// one airport of the festival's: its name, how far it is and how long that takes, and a link to its own search for the stay
function optionRow(e: Sought, o: Option): JSX.Element {
  const token = e.search.airports.get(o.airport);
  return (
    <li>
      <p class="flight-where">
        <b>{o.name}</b>
        {` (${o.airport})`}
      </p>
      <p class="muted">{`${km(o.km)} from ${e.city ?? e.title}${after(trip(o))}`}</p>
      {checkSaid(e, o.airport)}
      {token === undefined ? null : <p class="flight-link">{searchLink(token, `Flights to ${o.airport}`)}</p>}
    </li>
  );
}

// Opens over the page from the button that asked (from), for a festival still to fly to, at one airport at least.
function openFlights(e: Sought, from?: Element | null): void {
  const v = flightsDialog();
  v.show({
    title: `Getting to ${e.title}`,
    // the stay's days, each way on one line, the separator ending the line before it
    sub: () => `From ${home().city}\u00a0· ${stayDays(e.search.out, e.search.back)}`,
    body: () => [
      compareAll(e),
      <ul class="peek-flights">
        <For each={e.options}>{(o) => optionRow(e, o)}</For>
      </ul>,
    ],
    foot: () => (
      <p class={['muted', 'small']}>
        {'The links open Google Flights on these dates; change them there.'}
        {byMode({ without: () => '', with: () => ' A price here is one we saw on the day named, not today’s.' })}
      </p>
    ),
  });
  v.m.open(from);
}

// the card's button that opens them: "Getting there · 3"
export const flightsButton = (e: Sought): JSX.Element => (
  <button
    type="button"
    class={['link', 'flights-btn']}
    aria-haspopup="dialog"
    aria-label={`Getting to ${e.title}: ${e.options.length} ${e.options.length === 1 ? 'airport' : 'airports'}`}
    onClick={own((b) => openFlights(e, b))}
  >
    {`Getting there · ${e.options.length}`}
  </button>
);
