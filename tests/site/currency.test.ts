// Prices in a currency (site/currency.ts), on values alone.
import { expect, test } from 'vitest';
import { isCurrency, pricesIn, span, written } from '../../site/currency.ts';

// the euro's rates: a krone is a tenth of a euro, a dollar a little less than one
const RATES: ReadonlyMap<string, number> = new Map([
  ['EUR', 1],
  ['NOK', 11.5],
  ['USD', 1.08],
  ['CHF', 0.94],
]);
const rate = (c: string) => RATES.get(c);
const STEPS = { NOK: { cheap: 700, fair: 1200 }, EUR: { cheap: 70, fair: 110 } };
const TRIPS = { cheap: 300, fair: 500 };
const nok = pricesIn('NOK', rate, () => STEPS.NOK),
  eur = pricesIn('EUR', rate, (what) => (what === 'trip' ? TRIPS : STEPS.EUR));

test('an amount is written as its currency writes it, its thousands kept on one line', () => {
  expect(written(1850, 'NOK')).toBe('1 850\u00a0kr');
  expect(written(1849.6, 'NOK')).toBe('1 850\u00a0kr'); // kroner are whole
  expect(written(160, 'EUR')).toBe('€160');
  expect(written(12.5, 'EUR')).toBe('€12.50');
  expect(written(1234, 'USD')).toBe('$1 234');
  expect(written(88.09, 'USD')).toBe('$88.09');
  expect(written(1_234_567, 'CHF')).toBe('1 234 567\u00a0CHF');
  expect(written(40.5, 'CHF')).toBe('40.50\u00a0CHF');
});

test('a currency is one the site shows', () => {
  expect(isCurrency('NOK')).toBe(true);
  expect(isCurrency('CHF')).toBe(false);
  expect(isCurrency('constructor')).toBe(false);
  expect(isCurrency(undefined)).toBe(false);
});

test('an amount converts by the euro’s rates, and not without one', () => {
  expect(nok.convert(100)).toBeCloseTo(1150);
  expect(nok.convert(108, 'USD')).toBeCloseTo(1150);
  expect(nok.convert(500, 'NOK')).toBe(500); // already in it, even with no rates at all
  expect(
    pricesIn(
      'NOK',
      () => undefined,
      () => STEPS.NOK,
    ).convert(500, 'NOK'),
  ).toBe(500);
  expect(nok.convert(100, 'GBP')).toBeNull();
  expect(
    pricesIn(
      'NOK',
      (c) => (c === 'NOK' ? undefined : 1),
      () => STEPS.NOK,
    ).convert(100),
  ).toBeNull();
});

test('an amount converted is approximate, rounded to the ten in kroner; one in the visitor’s currency is as it is', () => {
  expect(nok.money(160)).toBe('~1 840\u00a0kr');
  expect(nok.money(1600, 'NOK')).toBe('1 600\u00a0kr');
  expect(nok.money(1600, 'NOK', { approx: true })).toBe('~1 600\u00a0kr');
  expect(nok.money(40, 'GBP')).toBe('40\u00a0GBP'); // no rate: as the page gave it
  expect(eur.money(160)).toBe('€160');
  expect(eur.money(160, 'EUR', { approx: true })).toBe('~€160');
  expect(eur.money(100, 'CHF')).toBe('~€106');
  expect(nok.rounded(1844)).toBe(1840);
  expect(eur.rounded(105.5)).toBe(106);
  expect(nok.shown(65, 'EUR')).toBe(750); // as money writes it: ~750 kr
  expect(nok.shown(699.5, 'NOK')).toBe(699.5); // in the currency: as it is
  expect(nok.shown(40, 'GBP')).toBeNull();
});

test('a full pass is under a step when it costs less than the step, a fixed amount in each currency', () => {
  expect(nok.step('pass', 'cheap')).toBe(700);
  expect(eur.step('pass', 'fair')).toBe(110);
  expect(nok.step('flight', 'cheap')).toBe(1500);
  expect(eur.step('trip', 'fair')).toBe(500);
  expect(nok.under(690, 'pass', 'cheap')).toBe(true);
  expect(nok.under(700, 'pass', 'cheap')).toBe(false); // under, not up to
  expect(nok.under(700, 'pass', 'fair')).toBe(true);
  expect(eur.under(69.99, 'pass', 'cheap')).toBe(true);
  expect(eur.under(110, 'pass', 'fair')).toBe(false);
});

test('two amounts are written as a range, the currency once where it follows', () => {
  expect(span(700, 1200, 'NOK')).toBe('700–1\u00a0200\u00a0kr');
  expect(span(70, 110, 'EUR')).toBe('€70–€110');
  expect(span(75, 120, 'USD')).toBe('$75–$120');
});
