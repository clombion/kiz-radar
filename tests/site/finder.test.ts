// What the festival list keeps of its festivals for each choice (site/finder.ts), on festivals made here.
import { expect, test } from 'vitest';
import type { Festival } from '../../site/festivals.ts';
import {
  allowedChoices,
  type Choices,
  DEFAULTS,
  hasWith,
  isDance,
  isOn,
  isWith,
  matches,
  readChoices,
  WITH,
  withPhrase,
} from '../../site/finder.ts';
import { changed, festivalsHref } from '../../site/routes.ts';
import { KEY } from '../../site/states.ts';
import { festival, pass as passOf, tier } from './samples.ts';

const DAY = '2026-11-02';
const CHOICES = DEFAULTS;
const ids = (fs: readonly Festival[]) => fs.map((f) => f.id);

const now = (amount: number) =>
  ({ state: KEY.tier_today.NOW, tier: { ...tier(amount), lo: null, hi: null }, next: undefined }) as const;
// a full pass at this amount in the visitor's currency, as a festival is compared by it
const at = (amount: number): Pick<Festival, 'pass' | 'price'> => ({
  pass: { amount, said: `${amount}` },
  price: {
    point: 'card_price',
    key: KEY.card_price.FULL_PASS,
    pass: passOf([tier(amount)]),
    now: now(amount),
  },
});

test('a festival is kept while it starts within the time chosen: three months, or a year', () => {
  const all = [
    festival(1),
    festival(2, { start_date: '2027-01-29', end_date: '2027-01-31' }),
    festival(3, { start_date: '2027-06-04', end_date: '2027-06-06' }),
    festival(4, { start_date: '2026-10-30', end_date: '2026-11-03' }), // on now: it has started
  ];
  expect(ids(matches(all, CHOICES, DAY, null))).toEqual([4, 1, 2]);
  expect(ids(matches(all, { ...CHOICES, when: 'year' }, DAY, null))).toEqual([4, 1, 2, 3]);
});

test('the weekend keeps the festivals on any day of the coming one, or of the one under way', () => {
  const all = [
    festival(1), // Friday 6 to Sunday 8 November
    festival(2, { start_date: '2026-11-04', end_date: '2026-11-06' }), // ends on its Friday
    festival(3, { start_date: '2026-11-13', end_date: '2026-11-15' }), // the weekend after
  ];
  const weekend = { ...CHOICES, when: 'weekend' } as const;
  expect(ids(matches(all, weekend, DAY, null))).toEqual([2, 1]); // a Monday: the coming weekend
  expect(ids(matches(all, weekend, '2026-11-08', null))).toEqual([2, 1]); // its Sunday: the one under way
  expect(ids(matches(all, weekend, '2026-11-09', null))).toEqual([3]);
});

test('with a price limit a full pass under it is kept; a package or a pass sold out never, no price when asked for', () => {
  const pass = passOf([], { event_id: 4 });
  const soldOut: Festival['price'] = { point: 'card_price', key: KEY.card_price.SOLD_OUT, pass };
  const packaged: Festival['price'] = {
    point: 'card_price',
    key: KEY.card_price.PACKAGE,
    pass,
    now: now(100),
  };
  const all = [
    festival(1, at(699)),
    festival(2, at(700)),
    festival(3),
    festival(4, { price: soldOut }),
    festival(5, { price: packaged }),
  ];
  const cheap = { ...CHOICES, price: 'cheap' } as const;
  expect(ids(matches(all, cheap, DAY, 700))).toEqual([1]); // under the step, not up to it
  expect(ids(matches(all, { ...cheap, unchecked: 1 }, DAY, 700))).toEqual([1, 3]);
  expect(ids(matches(all, CHOICES, DAY, null))).toEqual([1, 2, 3, 4, 5]);
});

test('a festival is kept by its country, a dance or highlight, a checkbox and its line-up', () => {
  const all = [
    festival(1),
    festival(2, { country_code: 'ES', styles: new Set([KEY.genre.KIZOMBA, KEY.genre.SALSA]) }),
    festival(3, { features: new Set([KEY.feature.POOL_PARTY, KEY.feature.TAXI_DANCERS]), lineup: 30 }),
    festival(5, { features: new Set([KEY.feature.ALL_IN_ONE]) }),
  ];
  const kept = (s: Partial<Choices>) => ids(matches(all, { ...CHOICES, ...s }, DAY, null));
  expect(kept({ country: 'ES' })).toEqual([2]);
  expect(kept({ with: KEY.genre.SALSA })).toEqual([2]);
  expect(kept({ with: KEY.feature.POOL_PARTY })).toEqual([3]);
  expect(kept({ with: 'nothing' })).toEqual([]); // no such dance or highlight
  expect(kept({ taxi: 1 })).toEqual([3]);
  expect(kept({ allin: 1 })).toEqual([5]);
  expect(kept({ lineup: 20 })).toEqual([3]);
});

test('on now only keeps the festivals on today', () => {
  const all = [festival(1), festival(2, { phase: KEY.phase.ON }), festival(3, { phase: KEY.phase.ON })];
  expect(ids(matches(all, { ...CHOICES, onnow: 1 }, DAY, null))).toEqual([2, 3]);
  expect(ids(matches(all, CHOICES, DAY, null))).toEqual([1, 2, 3]);
  expect([isOn(all[0] ?? festival(0)), isOn(all[1] ?? festival(0))]).toEqual([false, true]);
});

test('the soonest first, or the cheapest full pass, then the soonest, those with none last', () => {
  const all = [
    festival(1, { start_date: '2026-11-20' }),
    festival(2, { start_date: '2026-11-13', ...at(900) }),
    festival(3, { start_date: '2026-11-27', ...at(650) }),
    festival(4, { start_date: '2026-11-06', ...at(650) }),
    festival(5, { start_date: '2026-11-05' }),
  ];
  expect(ids(matches(all, CHOICES, DAY, null))).toEqual([5, 4, 2, 1, 3]);
  expect(ids(matches(all, { ...CHOICES, sort: 'pass' }, DAY, null))).toEqual([4, 3, 2, 5, 1]);
});

test('a with names a dance or a highlight, and reads as one', () => {
  expect(isDance(KEY.genre.SALSA)).toBe(true);
  expect(isDance(KEY.feature.POOL_PARTY)).toBe(false);
  expect(isWith(KEY.genre.KIZOMBA)).toBe(false); // on nearly every festival: it narrows nothing
  expect(isWith(KEY.feature.TAXI_DANCERS)).toBe(false); // a checkbox of its own
  expect(isWith(KEY.feature.POOL_PARTY)).toBe(true);
  expect(withPhrase(KEY.genre.SALSA)).toEqual(['Also with ', WITH.get(KEY.genre.SALSA)]);
  expect(withPhrase(KEY.feature.POOL_PARTY)).toEqual(['With ', WITH.get(KEY.feature.POOL_PARTY)]);
  expect(hasWith(festival(1, { styles: new Set([KEY.genre.SALSA]) }), KEY.genre.SALSA)).toBe(true);
  expect(hasWith(festival(1), KEY.feature.POOL_PARTY)).toBe(false);
});

test('every choice of every blank and filter comes back from the address it writes', () => {
  const countries = ['NO', 'PT'];
  const allowed = allowedChoices(countries);
  const back = (s: Readonly<Choices>) => {
    const qs = new URL(`https://x/${festivalsHref(changed(s, DEFAULTS))}`).hash.split('?')[1] ?? '';
    return readChoices(qs, countries);
  };
  expect(new Set(Object.keys(allowed))).toEqual(new Set(Object.keys(DEFAULTS))); // every choice has its values
  for (const [key, values] of Object.entries(allowed)) {
    expect(values.length, key).toBeGreaterThan(1);
    for (const value of values) {
      const s = { ...DEFAULTS, [key]: value };
      expect(back(s), `${key}=${value}`).toEqual({ state: s, dropped: [] });
    }
  }
});

test('what an older link chose that the page chooses no more is named as left out, the rest of it kept', () => {
  const countries = ['NO', 'PT'];
  // the price of a trip with its flight, the order by it, and a price step that is none
  expect(readChoices('reach=cheap&country=PT', countries)).toEqual({
    state: { ...DEFAULTS, country: 'PT' },
    dropped: ['reach=cheap'],
  });
  expect(readChoices('reach=any', countries).dropped).toEqual(['reach=any']);
  expect(readChoices('sort=fare', countries)).toEqual({ state: DEFAULTS, dropped: ['sort=fare'] });
  expect(readChoices('price=150', countries).dropped).toEqual(['price=150']);
});
