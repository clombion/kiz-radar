// Amounts in a currency: the price steps of each currency the site shows, an amount converted by the euro's rates, and
// how it is written. Pure: the visitor's currency, the rates and a full pass's steps are arguments (money.ts gives the
// visitor's).

export type Steps = Readonly<{ cheap: number; fair: number }>;
export type Step = keyof Steps;
export type Currency = 'NOK' | 'EUR' | 'USD';
// Price steps are round numbers in each currency. A full pass's are the admin's (pipeline/site.toml, in site.json).
// These are a return flight's and a trip's (the full pass and the flight together), which the site reads when it shows
// flight prices: it shows none (pipeline/site.toml).
export const CURRENCIES: Readonly<Record<Currency, { label: string; flight: Steps; trip: Steps }>> = {
  NOK: { label: 'kr', flight: { cheap: 1500, fair: 2500 }, trip: { cheap: 3000, fair: 5000 } },
  EUR: { label: '€', flight: { cheap: 150, fair: 250 }, trip: { cheap: 300, fair: 500 } },
  USD: { label: '$', flight: { cheap: 175, fair: 275 }, trip: { cheap: 350, fair: 550 } },
};
export const isCurrency = (c: string | undefined): c is Currency => c !== undefined && Object.hasOwn(CURRENCIES, c);

// a number as an amount shows it: whole, its thousands apart by a space that keeps it on one line ("1 850"), or with
// its cents ("12.50")
const WHOLE = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
const CENTS = new Intl.NumberFormat('en-GB', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  useGrouping: false,
});
export const grouped = (n: number): string => WHOLE.format(n).replaceAll(',', '\u00a0'); // en-GB's thousands separator
const decimals = (n: number): string => (Number.isInteger(n) ? grouped(n) : CENTS.format(n));
// an amount in its currency, on one line: "1 850 kr", "€160", "$12.50", "160 CHF"
export function written(n: number, c: string): string {
  if (c === 'NOK') return `${grouped(n)}\u00a0kr`;
  if (c === 'EUR') return `€${decimals(n)}`;
  if (c === 'USD') return `$${decimals(n)}`;
  return `${decimals(n)}\u00a0${c}`;
}

// two amounts as a range: "700–1 200 kr", "€70–€110"
export const span = (from: number, to: number, c: string): string =>
  c === 'NOK' ? `${grouped(from)}–${written(to, c)}` : `${written(from, c)}–${written(to, c)}`;

// what a price step is of: a full pass, a return flight, or a trip (the pass and the flight together)
type Priced = 'pass' | 'flight' | 'trip';
// what the views need of prices, in one currency
export interface Prices {
  // an amount in the currency, or null when there is no rate for it
  readonly convert: (amount: number, from?: string) => number | null;
  // step('pass', 'cheap'), step('trip', 'fair'): in the currency
  readonly step: (what: Priced, name: Step) => number;
  // whether an amount in the currency, as it is shown (rounded), is under a step: a cheap pass, a reasonable one
  readonly under: (n: number, what: Priced, name: Step) => boolean;
  // an amount converted, as an approximation shows it: whole, and in kroner to the ten
  readonly rounded: (n: number) => number;
  // an amount as money() writes it in the currency, as a number to compare: itself when it is in the currency, else
  // converted and rounded; null when there is no rate for it
  readonly shown: (amount: number, from: string) => number | null;
  // an amount already in the currency and rounded, as an approximation: "~4 130 kr"
  readonly approximately: (n: number) => string;
  // "~1 850 kr" for €160; "€160" when euros are chosen; "160 CHF" when there is no rate to convert with. An approx
  // amount (a flight price, which changes by the hour) reads "~" in every currency.
  readonly money: (amount: number, from?: string, opts?: { readonly approx?: boolean }) => string;
}
// prices in a currency, converted by the rate of each currency to the euro (undefined where there is none), with a full
// pass's steps in it, read when a step is asked
export function pricesIn(currency: Currency, rate: (c: string) => number | undefined, pass: () => Steps): Prices {
  const convert = (amount: number, from = 'EUR'): number | null => {
    if (from === currency) return amount;
    const a = rate(from),
      b = rate(currency);
    return a === undefined || b === undefined ? null : (amount / a) * b;
  };
  const step = (what: Priced, name: Step): number => (what === 'pass' ? pass() : CURRENCIES[currency][what])[name];
  const rounded = (n: number): number => (currency === 'NOK' ? Math.round(n / 10) * 10 : Math.round(n));
  const approximately = (n: number): string => `~${written(n, currency)}`;
  const shown = (amount: number, from: string): number | null => {
    const n = convert(amount, from);
    return n === null || from === currency ? n : rounded(n);
  };
  return {
    convert,
    shown,
    step,
    under: (n, what, name) => n < step(what, name),
    rounded,
    approximately,
    money: (amount, from = 'EUR', { approx = false } = {}) => {
      const n = convert(amount, from);
      if (n == null) return written(amount, from);
      if (from === currency) return (approx ? '~' : '') + written(n, currency);
      return approximately(rounded(n));
    },
  };
}
