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
import { about, flightsUrl, home, km, stayDays } from './ui.ts';
import { joinedText, plural, text } from './wording.ts';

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

// how long the trip by public transport from an airport takes, by what, with how many changes, said after its distance
// (" · about 40 min by tram and train, 1 change"), each vehicle's word once; nothing when no trip is known
function trip({ minutes, changes, modes }: Option): string {
  if (minutes === null) return '';
  const by = joinedText([...new Set(modes.map((m) => text('ground_mode', m)))]);
  return `\u00a0· ${about(minutes)} by ${by}${changes !== null && changes > 0 ? `, ${plural(changes, 'change')}` : ''}`;
}

// one airport of the festival's: its name, how far it is and how long that takes, and a link to its own search for the stay
function optionRow(e: Sought, o: Option): JSX.Element {
  const token = e.search.airports.get(o.airport);
  return (
    <li>
      <p class="flight-where">
        <b>{o.name}</b>
        {` (${o.airport})`}
      </p>
      <p class="muted">{`${km(o.km)} from ${e.city ?? e.title}${trip(o)}`}</p>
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
    foot: () => <p class={['muted', 'small']}>The links open Google Flights on these dates; change them there.</p>,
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
