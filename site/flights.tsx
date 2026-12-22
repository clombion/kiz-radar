// A festival's flights, over the page: the days of its stay and a link to the search of Google Flights that compares
// every airport it can fly to on them; then each airport (its options, in the order the search compares them), with
// how far it is from the festival, the Friday-to-Monday return found from home for its weekend and its stops each way
// known, when it was last checked, and a link to its own search for the stay; the one its card shows marked. A quick
// view (dialog.tsx peek): a dialog, the focus kept in it and given back to the button that opened it, closed by ×,
// Escape, a tap outside or the back button.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { For } from 'solid-js';
import { own } from './bits.ts';
import { type Peek, peek } from './dialog.tsx';
import {
  best,
  checkedAgo,
  FAR_KM,
  type Option,
  resoldSaid,
  stopsSaid,
  type Transfer,
  unpricedSaid,
  WORTH_EUR,
} from './fares.ts';
import type { Festival, Search } from './festivals.ts';
import { away } from './marks.tsx';
import { money } from './money.ts';
import { KEY } from './states.ts';
import { flightsUrl, home, stayDays } from './ui.ts';
import { text } from './wording.ts';

let view: Peek | undefined;
const flightsDialog = (): Peek => {
  view ??= peek('flights-title');
  return view;
};

// what an option says of its fare: its price, or, with none, what its searches say (unpricedSaid)
function fareSaid(o: Option): JSX.Element {
  if (o.fare !== null)
    return [
      <strong>{money(o.fare.price, 'EUR', { approx: true })}</strong>,
      o.fare.resold === null ? null : <span class="muted">{` · ${resoldSaid(o.fare.resold)}`}</span>,
    ];
  return <span class="muted">{unpricedSaid(o)}</span>;
}

// a cheaper trip on separate tickets: "~3 400 kr · self-transfer, separate tickets · reseller’s price, likely cheaper
// from Norwegian Air Shuttle and easyJet"
const transferSaid = (t: Transfer): JSX.Element => (
  <p class={['flight-transfer', 'muted']}>
    {money(t.price, 'EUR', { approx: true })}
    {` · ${text('fare_ticket', KEY.fare_ticket.SELF_TRANSFER)} · ${resoldSaid(t.airlines)}`}
  </p>
);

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

// one airport of the festival's: its name, the card's when it is, how far, the fare and its stops, when checked, a
// cheaper self-transfer, and a link to its own search for the stay
function optionRow(e: Sought, o: Option, chosen: boolean, today: string): JSX.Element {
  const token = e.search.airports.get(o.airport);
  return (
    <li class={chosen ? 'chosen' : undefined}>
      <p class="flight-where">
        <b>{o.name}</b>
        {` (${o.airport})`}
        {chosen ? [' ', <span class="plan-tag">on the card</span>] : null}
      </p>
      <p class="muted">
        {`${o.km} km from ${e.city ?? e.title}`}
        {o.fare === null ? null : ` · ${stopsSaid(o.fare.stops)}`}
        {o.checked === null ? null : ` · checked ${checkedAgo(o.checked, today)}`}
      </p>
      <p class="flight-fare">{fareSaid(o)}</p>
      {o.transfer === null ? null : transferSaid(o.transfer)}
      {token === undefined ? null : <p class="flight-link">{searchLink(token, `Flights to ${o.airport}`)}</p>}
    </li>
  );
}

// Opens over the page from the button that asked (from), for a festival still to fly to, at one airport at least.
function openFlights(e: Sought, today: string, from?: Element | null): void {
  const v = flightsDialog();
  const chosen = best(e.options);
  v.show({
    title: `Flights to ${e.title}`,
    // the stay's days, each on one line, the separator ending the line before it
    sub: () => `From ${home().city}\u00a0· ${stayDays(e.search.out, e.search.back)}`,
    body: () => [
      compareAll(e),
      <ul class="peek-flights">
        <For each={e.options}>{(o) => optionRow(e, o, o.airport === chosen?.airport, today)}</For>
      </ul>,
    ],
    foot: () => (
      <p class={['muted', 'small']}>
        {`The card shows the cheapest airport within ${FAR_KM} km of the festival, or one farther away when it is cheaper `}
        {`by more than ${money(WORTH_EUR, 'EUR', { approx: true })}. Check before buying.`}
      </p>
    ),
  });
  v.m.open(from);
}

// the card's button that opens them: "Flights · 4"
export const flightsButton = (e: Sought, today: () => string): JSX.Element => (
  <button
    type="button"
    class={['link', 'flights-btn']}
    aria-haspopup="dialog"
    aria-label={`Flights to ${e.title}: ${e.options.length} ${e.options.length === 1 ? 'airport' : 'airports'}`}
    onClick={own((b) => openFlights(e, today(), b))}
  >
    {`Flights · ${e.options.length}`}
  </button>
);
