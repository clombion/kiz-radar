// The festival card used across the site: date, place, title, styles, highlights, a few names, the pass and the way there,
// opening in place to the full line-up and practical details. Rows come from festivals.ts (withDetails). Drawn by
// Solid: a function of the festival and the card's options, its open state a signal, called by the views as they draw
// their lists.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { createMemo, createSignal, flush, For, Show } from 'solid-js';
import { type Classes, own } from './bits.ts';
import { written } from './currency.ts';
import { cardDetails, traitItems } from './details.tsx';
import { farthestAirport, type Festival, styleLine } from './festivals.ts';
import { flightsButton, type Sought, sought } from './flights.tsx';
import { artistHint } from './hints.ts';
import { TRAITS } from './icons.ts';
import { away, nowTag } from './marks.tsx';
import { byMode, type Seen } from './mode.ts';
import { currency, shown as inCurrency, money, rounded } from './money.ts';
import { passesButton, riseNote } from './passes.tsx';
import { Reported } from './placed.tsx';
import { goingLine } from './plans.tsx';
import type { Window } from './pricing.ts';
import { done } from './report.ts';
import { artistHref } from './routes.ts';
import { KEY, LINK } from './states.ts';
import { calm, dayParts, flightsUrl, home, km, otherYear, place, transition } from './ui.ts';
import { joined, type Key, linkOf, type Point, text } from './wording.ts';

// "23–25 Oct", or "30 Oct – 1 Nov" across a month end: the date is shown once, in the box
function dateBox(start: string, end: string): JSX.Element {
  const { d1, m1, d2, m2 } = dayParts(start, end);
  const yr = otherYear(end); // "Jan 2027"
  if (m1 !== m2)
    return (
      <div class={['datebox', 'cross']}>
        <span class="dd">
          {d1} <small>{m1}</small>
        </span>
        <span class="dd">
          – {d2} <small>{`${m2}${yr}`}</small>
        </span>
      </div>
    );
  return (
    <div class="datebox">
      <span class="dd">{start === end ? d1 : `${d1}–${d2}`}</span>
      <span class="mm">{m1 + yr}</span>
    </div>
  );
}

// " · Compare flights ↗": the search of Google Flights for the festival's stay, to every airport it flies to, while
// it has one (Festival search); read out with the festival's name and where it leads. Its separator ends the line
// before it, never starts one.
const SEP = '\u00a0· ';
const compare = (e: Sought): JSX.Element => [
  SEP,
  <a class="compare" href={flightsUrl(e.search.token)} target="_blank" rel="noopener" onClick={own()}>
    Compare flights
    <span class="visually-hidden">{` to ${e.title}, on Google Flights, new tab`}</span>
    {away()}
  </a>,
];
// What a card says of getting to its festival. One no longer to attend says why (its listing gone, or its phase's
// words). One still to attend, in a city: "In Bergen, no flight needed" at home; else how far it is from the home
// city, then, while its stay is still to fly out on, the search of its flights and the airports it flies to behind a
// button: "✈ 1 297 km from Bergen · Compare flights ↗ · Getting there · 3". One within reach of no airport says so.
function travel(e: Festival): JSX.Element {
  if (e.phase === KEY.phase.GONE) return <p class={['flight', 'muted']}>{text('listing', e.listing)}</p>;
  if (!e.upcoming) return <p class={['flight', 'muted']}>{text('phase', e.phase)}</p>;
  if (e.airport === home().code) return <p class={['flight', 'easy']}>{`In ${home().city}, no flight needed`}</p>;
  if (e.home_km === null) return null;
  return (
    <p class="flight">
      {`✈ ${km(e.home_km)} from ${home().city}`}
      {e.airport === null ? `${SEP}no airport within ${km(farthestAirport())}` : null}
      {sought(e) ? [compare(e), e.options.length > 0 ? [SEP, flightsButton(e)] : null] : null}
    </p>
  );
}

// The card's price: its full pass, or its package with a hotel, at today's tier, and when it goes up:
//   🎟 Full pass from ~750 kr · price goes up 15 Jan
// The pass opens the passes quick view. Without a price, why (price_status, in the words of pipeline/states.py): a
// link to the ticket page or to the passes when its state renders as one. Under it, how to get there (travel).
// With flight prices, two more lines while a price was seen to one of its airports: the pass and the flight together,
// for a card with a price today, and the flight's own, to its cheapest airport:
//   With the flight: about 2 830 kr
//   flight ~2 080 kr to CDG, seen 3 days ago
// a card's price is a button to the passes view, which opens over the page
const passBtn = (e: Festival, words: string | null) => passesButton(e, 'pass-btn', words);
function linked(e: Festival, words: string | null, link: string | null): JSX.Element {
  if (link === LINK.PAGE && e.ticket_page !== null && e.ticket_page !== '')
    return (
      <a href={e.ticket_page} target="_blank" rel="noopener" onClick={own()}>
        {words}
        {away()}
      </a>
    );
  if (link === LINK.PASSES) return passBtn(e, words);
  return words;
}
const note = <P extends Point>(e: Festival, point: P, key: Key<P>) => (
  <p class={['pass-price', 'muted']}>
    {'🎟 '}
    {linked(e, text(point, key), linkOf(point, key))}
  </p>
);

type WithSum = typeof KEY.card_price.FULL_PASS | typeof KEY.card_price.PACKAGE;
type Now = { readonly key: WithSum; readonly tier: Window };
const withFlight = ({ key, tier }: Now, flight: number): JSX.Element => {
  const pass = inCurrency(tier.amount, tier.currency);
  return pass === null ? null : (
    <p class="with-flight">
      {text('card_price', key, { sum: written(rounded(pass + flight), currency) }, 'with_flight')}
    </p>
  );
};
const flightSaid = ({ price, airport, ago }: Seen): JSX.Element => (
  <p class="pass-price">
    {text('fare_standing', KEY.fare_standing.PRICED, { price: price.said, airport, ago }, 'card')}
  </p>
);
const flightLines = (e: Festival, now: Now | null): JSX.Element =>
  byMode({
    without: () => null,
    with: (fares) => {
      const seen = fares.seen(e);
      return seen === null ? null : [now === null ? null : withFlight(now, seen.price.amount), flightSaid(seen)];
    },
  });

function prices(e: Festival): JSX.Element {
  const p = e.price;
  if (p.point === 'price') return [note(e, 'price', p.key), flightLines(e, null), travel(e)];
  if (p.key === KEY.card_price.ENDED) return [note(e, 'card_price', p.key), flightLines(e, null), travel(e)];
  if (p.key === KEY.card_price.SOLD_OUT)
    return [
      <p class={['pass-price', 'muted']}>
        {'🎟 '}
        {passBtn(e, text('card_price', p.key, { pass: text('pass_kind', p.pass.kind) }))}
      </p>,
      flightLines(e, null),
      travel(e),
    ];
  const { now, key } = p;
  return [
    <p class="pass-price">
      {'🎟 '}
      {passBtn(
        e,
        text('card_price', key, {
          price: text('tier_today', now.state, { price: money(now.tier.amount, now.tier.currency) }),
        }),
      )}
      {now.next ? `${SEP}${riseNote(now.next)}` : null}
    </p>,
    flightLines(e, { key, tier: now.tier }),
    travel(e),
  ];
}

// Opening a card changes the layout (on wide screens it takes the whole row). A view transition animates that: the
// card grows into place, drawn on top, and the cards on screen glide to theirs. The card shows its larger state
// clipped, never stretched: opening reveals the new content downward, closing rolls the old content up. Opening
// eases in over a longer time than closing (see site.css). With reduced motion it is a short cross-fade instead.
// Without view transitions the change is instant. The change is flushed where it is made, so the transition's new
// state holds it, and the card is measured changed.
let named = 0;
function smoothly(card: HTMLElement, change: () => void, opening: boolean): void {
  if (!('startViewTransition' in document)) {
    flush(change);
    return;
  }
  const still = calm();
  const onScreen = still
    ? []
    : [...(card.parentElement?.children ?? [])]
        .filter((c): c is HTMLElement => c instanceof HTMLElement)
        .filter((c) => {
          const r = c.getBoundingClientRect();
          return r.bottom > 0 && r.top < innerHeight;
        });
  for (const c of onScreen) {
    c.style.viewTransitionName = c === card ? 'card-toggled' : `card-${++named}`;
    c.style.setProperty('view-transition-class', 'card');
  }
  const root = document.documentElement;
  root.dataset['vt'] = still ? 'calm' : opening ? 'open' : 'close';
  const shown = transition(() => {
    flush(change);
    const r = card.getBoundingClientRect();
    if (r.top < 0 || r.top > innerHeight - 80) card.scrollIntoView({ block: 'nearest' }); // keep the card in view
  });
  done(
    shown.finally(() => {
      for (const c of onScreen) {
        c.style.viewTransitionName = '';
        c.style.removeProperty('view-transition-class');
      }
      root.removeAttribute('data-vt');
    }),
    'opening a card',
  );
}

// what a card is drawn with besides its festival: a line under its names (a hint), open from the start, whether it is
// on the map's page, whose link to the map it leaves out, and what to tell as the pointer comes onto it and leaves it
interface CardOptions {
  readonly hint?: JSX.Element;
  readonly open?: boolean;
  readonly onMap?: boolean;
  readonly onHover?: (on: boolean) => void;
}
export function eventCard(
  e: Festival,
  { hint = null, open = false, onMap = false, onHover }: CardOptions = {},
): JSX.Element {
  const [shown, setShown] = createSignal(open);
  // its details, read the first time it opens and kept, hidden, when it closes
  const read = createMemo((was) => was === true || shown());
  let art: HTMLElement | undefined;
  const openOrClose = () => {
    if (art === undefined) throw new Error(`the card of ${e.title} was opened before it was drawn`);
    const opening = !shown();
    smoothly(
      art,
      () => {
        setShown(opening);
      },
      opening,
    );
  };
  // a control that opens and closes the card, saying whether it is open
  const toggleBtn = (cls: Classes, words: JSX.Element) => (
    <button type="button" class={cls} aria-expanded={shown() ? 'true' : 'false'} onClick={own(openOrClose)}>
      {words}
    </button>
  );

  const links = e.headliners.map((a) => (
    <a href={artistHref(a.id)} class="artist" onClick={artistHint.mark}>
      {a.name}
    </a>
  ));
  const rest = e.lineup - e.headliners.length;
  const withLine =
    links.length > 0 ? (
      <p class="with">
        {'With '}
        {joined(rest > 0 ? [...links, toggleBtn(['link', 'more-names'], `${rest} more`)] : links)}
      </p>
    ) : null;
  // up to three features as icon + short word (icons alone are guesswork); the rest are in the details
  const traits = TRAITS.filter(([k]) => e.features.has(k));
  const traitRow =
    traits.length > 0 ? (
      <ul class="traits" aria-label="Highlights">
        {traitItems(traits.slice(0, 3), e)}
        {traits.length > 3 ? <li>{toggleBtn('link', `+${traits.length - 3}`)}</li> : null}
      </ul>
    ) : null;

  // The card opens from its title, and from its foot below the line (the prices and "Line-up & details"); the rest of
  // it holds names and links that do their own thing.
  return (
    <article
      ref={(el) => {
        art = el;
      }}
      class={['festival-card', shown() && 'open']}
      onMouseEnter={() => onHover?.(true)}
      onMouseLeave={() => onHover?.(false)}
    >
      <div class="c-top">
        {dateBox(e.start_date, e.end_date)}
        <div class="c-head">
          {/* a festival on now says so before its place, as a community's trip on now does */}
          <p class="where">
            {nowTag(e)}
            {place(e)}
          </p>
          <h3>{toggleBtn('title-btn', e.title)}</h3>
        </div>
      </div>
      {styleLine(e) ? <p class="styles">{styleLine(e)}</p> : null}
      {traitRow}
      {withLine}
      {links.length > 0 ? hint : null}
      {goingLine(e)}
      {/* oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- a tap on the foot outside its links and buttons opens the card, a shortcut: its Line-up & details button does the same from the keyboard */}
      <div
        class="foot"
        onClick={(ev) => {
          if (!(ev.target instanceof Element && ev.target.closest('a, button'))) openOrClose();
        }}
      >
        {prices(e)}
        <div class="actions">{toggleBtn('link', <span>{shown() ? 'Less' : 'Line-up & details'}</span>)}</div>
      </div>
      <div class="festival-more" hidden={!shown()}>
        <Show when={read()}>
          <Reported where="opening a card">
            {cardDetails(
              e,
              traits.slice(0, 3).map(([k]) => k),
              toggleBtn(['link', 'less'], 'Less'),
              { onMap },
            )}
          </Reported>
        </Show>
      </div>
    </article>
  );
}

// the cards of festivals, in their order, as a view lists them
export const festivalCards = (list: readonly Festival[]): JSX.Element => (
  <div class="festival-cards">
    <For each={list}>{(e) => eventCard(e)}</For>
  </div>
);
