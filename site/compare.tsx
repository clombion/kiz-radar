// The page two festivals are chosen on, to be compared: any two, found by name, days, place or price, in short rows. It
// opens from the festival list with its search and a weekend already set (pair.ts opening), as a copy: what is
// chosen here leaves the list as it was. The two chosen stay so whatever is searched next, and are in the address with
// the rest: an address with both opens their comparison (compared.tsx), as a reload does, or a link sent to a friend.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { createMemo, createSignal, flush, For, onSettled, Show } from 'solid-js';
import { openCompared } from './compared.tsx';
import { choices, chosen, leftOut, removeBtn, searchField, tag } from './controls.tsx';
import { today } from './days.ts';
import { site } from './db.ts';
import { type Festival, festivals } from './festivals.ts';
import { CHECKED, isWith, ofTrip, PRICES, withPhrase } from './finder.ts';
import { mode } from './mode.ts';
import { createDerived, Redrawn, type ViewProps } from './mount.tsx';
import {
  type At,
  centreOf,
  DAYS,
  daysOf,
  listed,
  NO_FILTER,
  type Order,
  ORDERS,
  PICKING,
  type Picking,
  readPicking,
  tapped,
} from './pair.ts';
import { friendsSaid } from './plans.tsx';
import { reachedHere } from './return.tsx';
import { changed, compareHref, festivalsHref, go } from './routes.ts';
import { limit, LINEUP_WORDS, places, PRICE_SHORT, priceShort } from './sentence.tsx';
import { KEY } from './states.ts';
import { countryName, dayParts, home, km, monthYear, place, shortTitle, weekendDays } from './ui.ts';
import { plural, text } from './wording.ts';

const ORDER_WORDS: Readonly<Record<Order, string>> = {
  friends: 'Friends going first',
  date: 'Soonest',
  pass: 'Cheapest pass',
  near: 'Nearest',
};
const ORDER = ORDERS.map((v) => [v, ORDER_WORDS[v]] as const);

// the days there are to choose, around the first festival chosen or the weekend the page was opened from: with neither,
// all of them alone
const DAY_WORDS: Readonly<Record<At, string>> = {
  weekend: 'Same weekend',
  month: 'Same month',
  near: 'Within 4 weeks',
  all: 'All festivals',
};
const dayChoices = (around: boolean): readonly (readonly [At, string])[] =>
  DAYS.filter((at) => around || at === 'all').map((at) => [at, DAY_WORDS[at]] as const);

// a festival as a row: its days, its name, where it is, what its pass costs, and with which code of ours, who of the
// friends the cards name is going, and, in the order by distance, how far it is
function days(e: Festival): JSX.Element {
  const { d1, m1, d2, m2 } = dayParts(e.start_date, e.end_date);
  if (m1 !== m2) return `${d1} ${m1} – ${d2} ${m2}`;
  return [e.start_date === e.end_date ? d1 : `${d1}–${d2}`, <small>{m1}</small>];
}
const price = (e: Festival): JSX.Element =>
  e.paid === null ? (
    <span class="muted">no pass price</span>
  ) : (
    [<b>{e.paid.said}</b>, e.promo?.percent_off == null ? null : <small>{`with ${e.promo.code}`}</small>]
  );

export function compare({ qs }: ViewProps): JSX.Element {
  const day = today(),
    all = festivals(),
    design = mode();
  const { destinations } = site();
  const { state: first, dropped } = readPicking(qs, all, {
    countries: destinations.map((c) => c.code),
    kind: design.kind,
    day,
  });
  const [s, set] = chosen(first, (now) => compareHref(changed(now, PICKING)));
  const [filtersOpen, setFiltersOpen] = createSignal(false);
  const [full, setFull] = createSignal(false); // a third was tapped, and two are chosen
  const byId = new Map(all.map((e) => [e.id, e]));
  const list = (now: Readonly<Picking>) =>
    listed(all, now, {
      day,
      max: limit(now.price),
      trip: design.kind === 'with' ? design.fares.tripOf : undefined,
      where: (e) => countryName(e.country_code),
    });
  const { drawn, last } = createDerived(() => {
    const rows = list(s());
    // when nothing fits, how many would with the same words, any time, anywhere, at any price
    return { rows, wider: rows.length > 0 ? 0 : list({ ...s(), ...WIDEST }).length };
  });

  // a choice of what is listed, after which the page no longer says why it was opened on so much
  const search = (to: Partial<Picking>) => set({ ...to, alone: '' });
  const tap = (id: number) => {
    const to = tapped(s(), id);
    flush(() => setFull(to === null));
    if (to !== null) set(to);
  };
  const two = (): readonly [Festival, Festival] | null => {
    const a = byId.get(s().a),
      b = byId.get(s().b);
    return a === undefined || b === undefined ? null : [a, b];
  };
  // the comparison opens over the page its address already names, and at once from an address with both
  const comparison = (from?: Element | null) => {
    const both = two();
    if (both !== null) openCompared(both, from);
  };
  onSettled(() => {
    queueMicrotask(() => comparison(null)); // once this draw is done: opening it draws, which an effect must not
  });

  const around = createMemo(() => s().a !== 0 || s().from !== '');
  const WHEN = createMemo(() => dayChoices(around()));
  // the days listed, named: the weekend or the month they are; nothing for all of them, or for days around none
  const listedDays = (now: Readonly<Picking>): string => {
    const at = daysOf(now),
      centre = centreOf(all, now, day);
    if (at === 'all' || centre === null) return '';
    if (at === 'near') return DAY_WORDS.near;
    if (at === 'month') return monthYear(centre.start_date);
    return centre.weekend === undefined ? '' : `Weekend of ${weekendDays(centre.weekend.from, centre.weekend.to)}`;
  };
  const PRICE = priceShort(PRICES[design.kind].price);
  const WHERE = places(destinations);
  const summary = (now: Readonly<Picking>): string =>
    [
      listedDays(now),
      now.country === '' ? '' : countryName(now.country),
      now.price === '' ? '' : PRICE_SHORT[now.price].toLowerCase(),
    ]
      .filter(Boolean)
      .join(' · ');
  // the list's other filters, each a tag that takes it off
  const tags = (now: Readonly<Picking>): JSX.Element[] => [
    ...(now.with !== '' && isWith(now.with)
      ? [tag(withPhrase(now.with)[0], withPhrase(now.with)[1] ?? '', () => search({ with: '' }))]
      : []),
    ...(now.onnow ? [tag('', text('phase', KEY.phase.ON), () => search({ onnow: 0 }))] : []),
    ...CHECKED.filter(([k]) => now[k]).map(([k, feature]) =>
      tag('', text('feature', feature), () => search(k === 'taxi' ? { taxi: 0 } : { allin: 0 })),
    ),
    ...LINEUPS.filter((n) => n === now.lineup && n !== 0).map((n) =>
      tag('', LINEUP_WORDS[n], () => search({ lineup: 0 })),
    ),
    ...(now.unchecked && now.price
      ? [tag('', ofTrip(now.price) ? 'No flight price too' : 'No pass price yet too', () => search({ unchecked: 0 }))]
      : []),
  ];
  const why = (now: Readonly<Picking>): string => {
    const [one, more] = now.alone === 'search' ? ['matches your search', ', anywhere, at any price'] : ['is on', ''];
    return now.at === 'all'
      ? `Only one festival ${one}, so here are all festivals${more}.`
      : `Only one festival ${one} that weekend, so here is all of ${listedDays(now)}${more}.`;
  };

  const rowOf = (e: Festival): JSX.Element => {
    const { going } = friendsSaid(e.goers);
    const on = () => s().a === e.id || s().b === e.id;
    return (
      <li>
        <button
          type="button"
          class={['pick', !on() && s().b !== 0 && 'is-off']}
          aria-pressed={on() ? 'true' : 'false'}
          onClick={() => tap(e.id)}
        >
          <span class="pick-days">{days(e)}</span>
          <span>
            <b class="pick-name">{shortTitle(e)}</b>
            <span class="muted">
              {place(e)}
              {s().by === 'near' && e.home_km !== null ? ` · ${km(e.home_km)} from ${home().city}` : null}
            </span>
            {going === null ? null : <span class="pick-friends">{`${going.names} ${going.does}`}</span>}
          </span>
          <span class="pick-price">{price(e)}</span>
          <span class="pick-tick" aria-hidden="true">
            {on() ? '✓' : ''}
          </span>
        </button>
      </li>
    );
  };
  const slot = (id: number): JSX.Element => {
    const e = byId.get(id);
    return e === undefined ? (
      <span class="slot">Tap another one</span>
    ) : (
      <span class={['slot', 'is-full']}>
        <span>{shortTitle(e)}</span>
        {removeBtn(`Remove ${shortTitle(e)}`, () => tap(id))}
      </span>
    );
  };

  return (
    <div class="compare-page">
      {leftOut(dropped)}
      <div class="compare-head">
        <button
          type="button"
          class="link"
          onClick={() => {
            if (reachedHere()) history.back();
            else go(festivalsHref());
          }}
        >
          ‹ Back
        </button>
        <h1>Compare festivals</h1>
      </div>
      <div class="compare-find">
        {searchField({
          label: 'Festival or city',
          hint: 'Festival or city',
          first: first.text,
          heard: (words) => search(words.trim() === '' ? { text: words, days: '' } : { text: words }),
        })}
        <button
          type="button"
          class="more-btn"
          aria-expanded={filtersOpen() ? 'true' : 'false'}
          aria-controls="compare-filters"
          onClick={() => {
            flush(() => setFiltersOpen((was) => !was));
          }}
        >
          Filters
        </button>
      </div>
      <div class={['compare-filters', filtersOpen() && 'open']} id="compare-filters">
        <label class="field">
          <span>When</span>
          <Show when={WHEN()} keyed>
            {(when) =>
              choices(when, daysOf(first), (at) => search(s().text.trim() === '' ? { at } : { at, days: at }), {
                class: 'plain',
                kept: () => daysOf(s()),
              })
            }
          </Show>
        </label>
        <label class="field">
          <span>Sort by</span>
          {choices(ORDER, first.by, (by) => set({ by }), { class: 'plain', kept: () => s().by })}
        </label>
        <label class="field">
          <span>Where</span>
          {choices(WHERE, first.country, (country) => search({ country }), { class: 'plain', kept: () => s().country })}
        </label>
        <label class="field">
          <span>Pass price</span>
          {choices(PRICE, first.price, (p) => search({ price: p }), { class: 'plain', kept: () => s().price })}
        </label>
      </div>
      <Show when={s()} keyed>
        {(now) => (tags(now).length === 0 ? null : <p class="with-tag">{tags(now)}</p>)}
      </Show>
      <div class="compare-sum">
        <p aria-live="polite">
          <b>{plural(last().rows.length, 'festival')}</b>
          <span class="muted">{` ${summary(s())}`}</span>
        </p>
      </div>
      {s().alone === '' ? null : <p class="compare-why">{why(s())}</p>}
      <Redrawn>
        <ul class="picks">
          <For each={drawn().rows}>{rowOf}</For>
        </ul>
        <Show when={drawn().rows.length === 0}>
          <p class="empty">
            {drawn().wider === 0 ? (
              'No festival like that.'
            ) : (
              <>
                {'No festival fits all of that. '}
                <button type="button" class="link" onClick={() => search(WIDEST)}>
                  {`Show the ${drawn().wider} on any date, anywhere, at any price`}
                </button>
              </>
            )}
          </p>
        </Show>
      </Redrawn>
      <div class="compare-bar">
        {s().a === 0 ? (
          <b>Tap two festivals</b>
        ) : (
          <div class="slots">
            {slot(s().a)}
            {slot(s().b)}
          </div>
        )}
        {/* oxlint-disable-next-line jsx-a11y/prefer-tag-over-role -- a line read out as it appears: an <output>, the rule's tag, is inline and a form's control, not a paragraph */}
        <p role="status">{full() ? 'Two are chosen. Remove one with × to choose another.' : ''}</p>
        {s().b === 0 ? null : (
          <button
            type="button"
            class="compare-btn"
            aria-haspopup="dialog"
            onClick={(ev) => comparison(ev.currentTarget)}
          >
            Compare
          </button>
        )}
      </div>
    </div>
  );
}
const WIDEST = { ...NO_FILTER, at: 'all', days: '' } as const;
const LINEUPS = [0, 10, 20] as const;
