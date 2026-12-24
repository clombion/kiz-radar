import { grouped } from './currency.ts';
// Formatting helpers shared by the views: dates, countries, the links to a search of Google Flights, the home city.
import { today } from './days.ts';
import { q, site, sql } from './db.ts';
import { MEDIA } from './media.ts';
import { currency } from './money.ts';
import { str } from './rows.ts';

// whether the visitor asked for less motion, and how a scroll goes for them: at once when they did
export const calm = (): boolean => matchMedia(MEDIA.REDUCED_MOTION).matches;
export const scrolling = (): ScrollBehavior => (calm() ? 'auto' : 'smooth');

// The page changed as a view transition, which settles once change has run (its finished), and fails only if change
// failed. A transition the browser skips before it animates (another one began: an AbortError; the window changed size:
// an InvalidStateError) rejects its ready, which current browsers report as unhandled; the change is made all the same
// and only the motion is lost, so no skip is a fault: ready is waited on by nothing and its end left unsaid.
const unanimated = (): void => undefined;
export async function transition(change: () => void): Promise<void> {
  const t = document.startViewTransition(change);
  t.ready.catch(unanimated);
  await t.finished;
}

export const flag = (cc: string | null | undefined): string =>
  cc?.length === 2
    ? String.fromCodePoint(...Array.from(cc.toUpperCase(), (c) => 0x1_f1_e6 + c.charCodeAt(0) - 65))
    : '';

// where a festival is: its country's flag and its city
export const place = (e: { readonly country_code: string | null; readonly city: string | null }): string[] => [
  flag(e.country_code),
  ' ',
  e.city ?? 'Place not given',
];
// a festival's name where there is little room: what comes before its first dash ("Prague Kwanza Festival – 9.edition")
export const shortTitle = (e: { readonly title: string }): string => e.title.split(' – ')[0] ?? e.title;
let names: Map<string, string> | undefined;
export function countryName(cc: string | null | undefined): string {
  names ??= new Map(q({ code: str, name: str }, sql`SELECT code, name FROM countries`).map((r) => [r.code, r.name]));
  return cc == null || cc === '' ? '—' : (names.get(cc) ?? cc);
}

const DM = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });
const DY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
const MY = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric' });
const WD = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
const MS = new Intl.DateTimeFormat('en-GB', { month: 'short' });
const asDay = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00`); // dates are days; meta.built_at is a timestamp
export const dayMonth = (iso: string) => DM.format(asDay(iso)); // 23 Oct
export const dayYear = (iso: string) => DY.format(asDay(iso)); // 23 Oct 2026
export const monthYear = (iso: string) => MY.format(asDay(iso)); // October 2026
export const weekDay = (iso: string) => WD.format(asDay(iso)).replace(',', ''); // Thu 19 Nov
// the days of a stay, each way on one line: "out Thu 28 Jan, back Mon 1 Feb"
const unbroken = (words: string): string => words.replaceAll(' ', '\u00a0');
export const stayDays = (out: string, back: string): string =>
  `${unbroken(`out ${weekDay(out)}`)}, ${unbroken(`back ${weekDay(back)}`)}`;
export const monthShort = (iso: string) => MS.format(asDay(iso)); // Nov
// " 2027" for a day of another year than the visitor's, '' for one of theirs
export const otherYear = (iso: string): string =>
  iso.slice(0, 4) === today().slice(0, 4) ? '' : ` ${iso.slice(0, 4)}`;
// a festival's days in parts, each day's number and month, for the ways they are laid out ("6–9 Nov", a date box)
export function dayParts(start: string, end: string): { d1: string; m1: string; d2: string; m2: string } {
  const [d1 = '', m1 = ''] = dayMonth(start).split(' '),
    [d2 = '', m2 = ''] = dayMonth(end).split(' ');
  return { d1, m1, d2, m2 };
}
// "6–9 Nov", or "26 Nov – 1 Dec" across a month end
export function dayRange(start: string, end: string): string {
  const { d1, m1, d2, m2 } = dayParts(start, end);
  return start === end ? `${d1} ${m1}` : m1 === m2 ? `${d1}–${d2} ${m1}` : `${d1} ${m1} – ${d2} ${m2}`;
}

// a weekend's days, in full: "15–17 January", or "30 January – 1 February" across a month end
const DL = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long' });
export const weekendDays = (from: string, to: string): string =>
  from.slice(0, 7) === to.slice(0, 7)
    ? `${asDay(from).getDate()}–${DL.format(asDay(to))}`
    : `${DL.format(asDay(from))} – ${DL.format(asDay(to))}`;

// a distance, on one line: "1 297 km"
export const km = (n: number): string => `${grouped(n)}\u00a0km`;

// how long a trip takes, an estimate to the nearest five minutes, on one line: "about 40 min", "about 1 h 55"
export function about(minutes: number): string {
  const m = Math.max(5, Math.round(minutes / 5) * 5);
  const [h, left] = [Math.floor(m / 60), m % 60];
  const said = h === 0 ? `${m}\u00a0min` : `${h}\u00a0h${left === 0 ? '' : `\u00a0${String(left).padStart(2, '0')}`}`;
  return `about\u00a0${said}`;
}

// Flights leave from the home airport (the one pipeline/airports.csv marks home).
export const home = () => site().home;

// A search of Google Flights by its token, which holds its days and its airports (pipeline/flight_link.py; the build
// writes each festival's, event_searches), priced in the visitor's currency.
export const flightsUrl = (token: string): string =>
  `https://www.google.com/travel/flights?tfs=${token}&curr=${currency}`;
