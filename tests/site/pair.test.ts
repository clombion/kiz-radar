// The page two festivals are chosen on, without its drawing (site/pair.ts): what it lists, what a tap chooses, what a
// Compare button opens it with, and what sets two festivals apart, on festivals made here.
import { describe, expect, it, test } from 'vitest';
import type { Festival } from '../../site/festivals.ts';
import { DEFAULTS, weekendsOf } from '../../site/finder.ts';
import {
  apart,
  cheaperBy,
  closeness,
  closerBy,
  daysOf,
  listed,
  opening,
  openingOn,
  PICKING,
  type Picking,
  readPicking,
  samePrice,
  tapped,
} from '../../site/pair.ts';
import { KEY } from '../../site/states.ts';
import { festival } from './samples.ts';

const DAY = '2026-11-02';
const on = (start_date: string, end_date = start_date) => ({ start_date, end_date });
const paid = (amount: number): Pick<Festival, 'paid'> => ({ paid: { amount, said: `${amount}` } });
const GOER = { person_id: 1, key: 'ana', name: 'Ana', featured: true, booked_as: null } as const;
const goer = (plan: Festival['goers'][number]['plan']): Festival['goers'][number] => ({ ...GOER, plan });
const ONE = festival(1, {
    ...on('2026-11-06', '2026-11-08'),
    ...paid(900),
    home_km: 700,
    title: 'Fado Kiz',
    city: 'Évora',
  }),
  TWO = festival(2, { ...on('2026-11-07', '2026-11-08'), ...paid(500), home_km: 2440 }),
  THREE = festival(3, { ...on('2026-11-28', '2026-11-30'), home_km: 100, goers: [goer(KEY.plan.GOING)] }),
  FOUR = festival(4, { ...on('2027-06-04', '2027-06-06'), ...paid(700), title: 'Fado de Verão', country_code: 'FR' });
const ALL = [ONE, TWO, THREE, FOUR];
const ids = (s: Partial<Picking>) =>
  listed(ALL, { ...PICKING, ...s }, { day: DAY, max: null, where: (e) => e.country_code ?? '' }).map((e) => e.id);

describe('what the page lists', () => {
  it.each<[string, Partial<Picking>, number[]]>([
    ['all of them', {}, [1, 2, 3, 4]],
    ['the weekend it was opened from', { at: 'weekend', from: '2026-11-06' }, [1, 2]],
    ['that weekend’s month', { at: 'month', from: '2026-11-06' }, [1, 2, 3]],
    ['four weeks around that weekend', { at: 'near', from: '2026-11-06' }, [1, 2, 3]],
    ['the weekend of the one chosen, wherever it was opened from', { at: 'weekend', from: '2026-11-06', a: 4 }, [4]],
    ['the month of the one chosen', { at: 'month', a: 3 }, [1, 2, 3]],
    ['four weeks around the one chosen', { at: 'near', a: 4 }, [4]],
    ['a country', { country: 'FR' }, [4]],
  ])('%s', (_, s, kept) => {
    expect(ids(s)).toEqual(kept);
  });

  it.each<[Picking['by'], number[]]>([
    ['friends', [3, 1, 2, 4]],
    ['date', [1, 2, 3, 4]],
    ['pass', [2, 4, 1, 3]], // no price: last
    ['near', [3, 1, 2, 4]],
  ])('in order by %s', (by, order) => {
    expect(ids({ by })).toEqual(order);
  });

  it('a friend who only may go does not move a festival up', () => {
    const maybe = [ONE, { ...THREE, goers: [goer(KEY.plan.MAYBE)] }];
    const order = listed(maybe, { ...PICKING, by: 'friends' }, { day: DAY, max: null, where: () => '' });
    expect(order.map((e) => e.id)).toEqual([1, 3]);
  });

  it('a name typed, accents or not, is looked for past the weekend chosen, until other days are', () => {
    expect(ids({ at: 'weekend', from: '2026-11-06', text: 'festival 3' })).toEqual([3]);
    expect(ids({ text: 'evora' })).toEqual([1]);
    expect(ids({ at: 'near', a: 1, text: 'fado' })).toEqual([1, 4]);
    expect(ids({ at: 'near', a: 4, text: 'fado', days: 'month' })).toEqual([4]);
    expect(daysOf({ ...PICKING, at: 'weekend', text: ' ' })).toBe('weekend');
  });
});

test('a tap chooses, a second takes off, and a third festival replaces neither', () => {
  const tap = (a: number, b: number, id: number) => tapped({ ...PICKING, a, b }, id);
  expect(tap(0, 0, 1)).toEqual({ a: 1, b: 0 });
  expect(tap(1, 0, 2)).toEqual({ a: 1, b: 2 });
  expect(tap(1, 2, 1)).toEqual({ a: 2, b: 0 });
  expect(tap(1, 2, 2)).toEqual({ a: 1, b: 0 });
  expect(tap(1, 2, 3)).toBeNull();
  // the days around the one chosen go with the last one
  const near = { ...PICKING, at: 'near', a: 1 } as const;
  expect(tapped(near, 1)).toEqual({ a: 0, b: 0, at: 'all', days: '' });
  expect(tapped({ ...near, b: 2 }, 1)).toEqual({ a: 2, b: 0 });
  expect(tapped({ ...near, from: '2026-11-06' }, 1)).toEqual({ a: 0, b: 0 });
});

test('an address gives the choices the page has, naming the others, and one festival chosen twice once', () => {
  const read = (qs: string) => readPicking(qs, ALL, { countries: ['PT', 'FR'], kind: 'without', day: DAY });
  expect(read('at=weekend&from=2026-11-06&a=1&b=2&by=pass')).toEqual({
    state: { ...PICKING, at: 'weekend', from: '2026-11-06', a: 1, b: 2, by: 'pass' },
    dropped: [],
  });
  expect(read('a=1&b=1').state).toEqual({ ...PICKING, a: 1 });
  expect(read('b=2').state).toEqual({ ...PICKING, a: 2 });
  expect(read('at=near&a=1')).toEqual({ state: { ...PICKING, at: 'near', a: 1 }, dropped: [] });
  expect(read('at=near').state).toEqual(PICKING); // around none
  expect(read('at=near').dropped).toHaveLength(1);
  const { state, dropped } = read('from=2026-12-04&a=99');
  expect(state).toEqual(PICKING);
  expect(dropped).toHaveLength(2);
});

describe('what a Compare button opens the page with', () => {
  const cheap = { ...DEFAULTS, price: 'cheap', sort: 'pass' } as const;
  it('beside several festivals, the search and their weekend', () => {
    expect(opening([ONE, TWO], '2026-11-06', cheap)).toEqual({
      at: 'weekend',
      from: '2026-11-06',
      price: 'cheap',
      by: 'pass',
    });
    expect(opening([ONE, TWO], '2026-11-06')).toEqual({ at: 'weekend', from: '2026-11-06' });
    expect(opening([ONE, TWO], '')).toEqual({}); // a list with no weekends: all days
  });
  it('beside one, that festival chosen among its whole month, with no filter', () => {
    expect(opening([ONE], '2026-11-06', cheap)).toEqual({
      at: 'month',
      from: '2026-11-06',
      by: 'pass',
      a: 1,
      alone: 'search',
    });
    expect(opening([ONE], '2026-11-06')).toEqual({ at: 'month', from: '2026-11-06', a: 1, alone: 'weekend' });
  });
  it('on a festival’s own card, that festival chosen, on its weekend', () => {
    expect(openingOn(TWO, ALL, DAY)).toEqual({ at: 'weekend', from: '2026-11-06', a: 2 });
    expect(openingOn(FOUR, ALL, DAY)).toEqual({ at: 'month', from: '2027-06-04', a: 4, alone: 'weekend' });
  });
  it('it is always an address the page reads whole', () => {
    for (const { from, festivals } of weekendsOf(ALL, DAY)) {
      const qs = new URLSearchParams(
        Object.entries(opening(festivals, from, cheap)).map(([k, v]) => [k, String(v)]),
      ).toString();
      expect(readPicking(qs, ALL, { countries: [], kind: 'without', day: DAY }).dropped).toEqual([]);
    }
  });
});

test.each<[string, string, string]>([
  ['2026-11-08', '2026-11-10', 'weekend'],
  ['2026-11-20', '2026-11-22', 'month'],
  ['2026-12-04', '2026-12-06', 'weeks'], // 28 days after the first
  ['2026-12-05', '2026-12-06', 'far'],
  ['2026-10-30', '2026-11-01', 'weeks'], // by the month it starts in
  ['2027-11-20', '2027-11-22', 'far'], // the same month of another year
])('a festival on 6–8 November and one from %s to %s: %s', (from, to, how) => {
  const one = festival(8, on('2026-11-06', '2026-11-08')),
    other = festival(9, on(from, to));
  expect([closeness(one, other), closeness(other, one)]).toEqual([how, how]);
});

test('a pass is cheaper from a twentieth less, and a price not known is no advantage', () => {
  const costs = (n: number) => festival(9, paid(n));
  expect([cheaperBy(costs(950), costs(1000)), samePrice(costs(950), costs(1000))]).toEqual([50, false]);
  expect([cheaperBy(costs(960), costs(1000)), samePrice(costs(960), costs(1000))]).toEqual([0, true]);
  expect(cheaperBy(costs(1000), costs(500))).toBe(0);
  expect([cheaperBy(costs(500), festival(9)), samePrice(festival(9), festival(9))]).toEqual([0, false]);
});

test('a festival is closer from 100 km less, in tens of km', () => {
  const far = (home_km: number | null) => festival(9, { home_km });
  expect(closerBy(far(700), far(1164))).toBe(460);
  expect(closerBy(far(700), far(799))).toBe(0);
  expect(closerBy(far(1164), far(700))).toBe(0);
  expect(closerBy(far(null), far(700))).toBe(0);
});

test('what only one has and what both have keep the list’s order', () => {
  expect(apart(['x', 'y', 'z', 'w'], new Set(['z', 'x', 'y']), new Set(['y', 'w']))).toEqual([
    ['x', 'z'],
    ['w'],
    ['y'],
  ]);
});
