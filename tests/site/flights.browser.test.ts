// Getting to a festival, its card and its Getting there opened on the map (or the Festivals page), on 1 November
// 2026. Glasgow's and KUOF's fly to the same three airports, Glasgow's own (11 km away), Edinburgh (55 km) and
// Aberdeen (199 km), with the searches of Google Flights the build writes for a festival's stay: one that compares its
// three airports, and each airport's own (planted.ts searchToken). Public transport takes 27 minutes into Glasgow from its
// own airport, by bus alone, and 118 from Edinburgh's, by tram and two trains; from Aberdeen's no trip is known. Albania's is near Glasgow's airport and flies to
// none; Riga's is within reach of no airport; Cloudkiz is in the home city. The site shows no flight price (pipeline/site.toml).
import { expect, test } from 'vitest';
import { userEvent } from 'vitest/browser';
import { eventOnMapHref, festivalsHref } from '../../site/routes.ts';
import { startSite } from './app.ts';
import { ALBANIA, CLOUDKIZ, GLASGOW, KUOF, RIGA, titleOf } from './community.fixture.ts';
import { atHome, flies, fliesToNone, homeOf, nearNoAirport, newAirport, searchToken } from './planted.ts';
import { cardTitled, heard, mapCardOf, said, shownDialog } from './seen.ts';

const AIRPORTS = ['GLA', 'EDI', 'ABZ'];
let home = ''; // the home city's name, read as the data is planted
const app = await startSite({
  now: '2026-11-01',
  plant: (db) => {
    home = homeOf(db).name;
    newAirport(db, 'EDI', 'Edinburgh', { name: 'Edinburgh', country: 'GB', at: [55.95, -3.373] });
    newAirport(db, 'ABZ', 'Aberdeen', { name: 'Aberdeen', country: 'GB', at: [57.202, -2.198] });
    for (const id of [GLASGOW, KUOF])
      flies(db, id, [
        ['GLA', 11, [27, 0, 'bus']],
        ['EDI', 55, [118, 2, 'tram', 'regional_rail', 'suburban']],
        ['ABZ', 199],
      ]);
    fliesToNone(db, ALBANIA, 'GLA');
    nearNoAirport(db, RIGA);
    atHome(db, CLOUDKIZ);
  },
});

// a festival's card, opened on the map, on the day given or else the start's
const cardOf = async (id: number, day?: `${number}-${number}-${number}`) => await mapCardOf(app, id, day);
// a search of Google Flights by its token, as a link's address has it: the search page, the token, and the visitor's
// currency
const searchOf = (token: string) => ['www.google.com', '/travel/flights', `?tfs=${token}&curr=NOK`];
// where a link leads, in the same parts; none of a link the page has not
function leadsTo(link: { readonly href: string } | null | undefined): string[] | null {
  if (link == null) return null;
  const { host, pathname, search } = new URL(link.href);
  return [host, pathname, search];
}
// the link of a card to the search of its stay's flights; none when the card has none
const compareOf = (card: Element) => card.querySelector<HTMLAnchorElement>('a.compare');
// a card's Getting there button; a card without one is an error
function flightsButton(card: Element): HTMLButtonElement {
  const button = card.querySelector<HTMLButtonElement>('.flights-btn');
  if (button === null) throw new Error(`no Getting there button on the card of ${said(card.querySelector('h3'))}`);
  return button;
}
// what each airport of a Getting there dialog says under its name: how far it is, and the trip from it
const linesUnder = (dialog: HTMLDialogElement) =>
  [...dialog.querySelectorAll('.peek-flights li .flight-where + p')].map((p) => said(p));
// Escape pressed where the focus is, awaited until the dialog's history entry is gone with it
async function escaped(): Promise<void> {
  const gone = new Promise((done) => addEventListener('popstate', done, { once: true }));
  await userEvent.keyboard('{Escape}');
  await gone;
}

test('a festival’s card says how far it is from home, links to its flights and counts its airports, with no price', async () => {
  const line = (await cardOf(GLASGOW)).querySelector('.flight');
  expect(said(line)).toBe(`✈ 703 km from ${home} · Compare flights ↗ · Getting there · 3`);
  // the distance on one line, and each separator at the end of the line before it
  expect(line?.textContent.startsWith(`✈ 703\u00a0km from ${home}\u00a0· Compare flights`)).toBe(true);
  expect(said((await cardOf(KUOF)).querySelector('.flight'))).toBe(
    `✈ 305 km from ${home} · Compare flights ↗ · Getting there · 3`,
  );
});

test('a card links to the search of its stay’s flights to all its airports', async () => {
  const card = await cardOf(GLASGOW);
  const link = compareOf(card);
  expect(leadsTo(link)).toEqual(searchOf(searchToken(GLASGOW, AIRPORTS)));
  expect([link?.target, link?.rel]).toEqual(['_blank', 'noopener']);
  expect(said(link)).toBe('Compare flights ↗');
  // read out with the festival and where it leads, the arrow left unsaid
  expect(heard(link)).toBe(`Compare flights to ${titleOf(GLASGOW)}, on Google Flights, new tab ↗`);
  expect(link?.querySelector('[aria-hidden="true"]')?.textContent).toBe(' ↗');
  expect([...card.querySelectorAll('.flight a')]).toEqual([link]);
});

test('a card links to the search through the day its stay flies out on, and says how far it is alone after', async () => {
  // Glasgow's starts on Friday 6 November
  expect(leadsTo(compareOf(await cardOf(GLASGOW, '2026-11-05')))).toEqual(searchOf(searchToken(GLASGOW, AIRPORTS)));
  const leaving = await cardOf(GLASGOW, '2026-11-06');
  expect(said(leaving.querySelector('.flight'))).toBe(`✈ 703 km from ${home} · Compare flights ↗ · Getting there · 3`);
  const started = await cardOf(GLASGOW, '2026-11-07');
  expect(said(started.querySelector('.flight'))).toBe(`✈ 703 km from ${home}`);
  expect(compareOf(started)).toBeNull();
  expect(started.querySelector('.flights-btn')).toBeNull();
});

test('Getting there says the stay and lists every airport with its distance, its trip and its search, as a dialog', async () => {
  // on the Festivals page, as the dialog is the same wherever its card is; Escape over the map is the next test's
  await app.open(festivalsHref({ country: 'GB' }));
  const opener = flightsButton(cardTitled(titleOf(GLASGOW)));
  expect([opener.getAttribute('aria-haspopup'), opener.ariaLabel, said(opener)]).toEqual([
    'dialog',
    `Getting to ${titleOf(GLASGOW)}: 3 airports`,
    'Getting there · 3',
  ]);
  opener.focus();
  opener.click();
  const dialog = shownDialog('.peek-close');
  expect(said(dialog.querySelector('#flights-title'))).toBe(`Getting to ${titleOf(GLASGOW)}`);
  // out on its first day, Friday 6 November, and back the day after its last, each way unbroken and the separator
  // kept at the end of the line before it
  const sub = dialog.querySelector('.peek-head .sub');
  expect(said(sub)).toBe(`From ${home} · out Fri 6 Nov, back Tue 10 Nov`);
  expect(sub?.textContent).toBe(`From ${home}\u00a0· out\u00a0Fri\u00a06\u00a0Nov, back\u00a0Tue\u00a010\u00a0Nov`);
  // over the airports, the search that compares them all, in their order
  const all = dialog.querySelector<HTMLAnchorElement>('.flight-all a');
  expect([said(all), all?.target]).toEqual(['Compare all 3 airports on Google Flights ↗', '_blank']);
  expect(leadsTo(all)).toEqual(searchOf(searchToken(GLASGOW, AIRPORTS)));
  expect(dialog.contains(document.activeElement)).toBe(true); // the focus is in the dialog
  const rows = [...dialog.querySelectorAll('.peek-flights li')];
  expect(rows.map((r) => said(r.querySelector('.flight-where')))).toEqual([
    'Glasgow (GLA)',
    'Edinburgh (EDI)',
    'Aberdeen (ABZ)',
  ]);
  // the trip into the city to five minutes, a train said once whatever its kinds; none said where none is known
  expect(linesUnder(dialog)).toEqual([
    '11 km from Glasgow · about 25 min by bus',
    '55 km from Glasgow · about 2 h by tram and train, 2 changes',
    '199 km from Glasgow',
  ]);
  // each airport's own search for the stay
  const links = rows.map((r) => r.querySelector<HTMLAnchorElement>('.flight-link a'));
  expect(links.map((l) => [said(l), leadsTo(l)])).toEqual(
    AIRPORTS.map((code) => [`Flights to ${code} ↗`, searchOf(searchToken(GLASGOW, [code]))]),
  );
  // no price anywhere in it, and what its links open said under them
  expect(said(dialog)).not.toMatch(/\d\s?(?:kr|€|\$)|checked|stop/u);
  expect(said(dialog.querySelector('.peek-foot'))).toBe(
    'The links open Google Flights on these dates; change them there.',
  );
  // Escape closes it, its history entry with it, and the focus goes back to the button
  await escaped();
  expect(dialog.open).toBe(false);
  expect(document.activeElement).toBe(opener);
});

test('Escape closes Getting there over the map and leaves its festival picked, the focus back on its button', async () => {
  const opener = flightsButton(await cardOf(GLASGOW));
  opener.focus();
  opener.click();
  const dialog = shownDialog('.peek-close');
  await escaped();
  expect(dialog.open).toBe(false);
  // the festival still picked: the address its, its card in the panel, with the button the focus went back to
  expect(location.hash.startsWith(eventOnMapHref(GLASGOW))).toBe(true);
  expect(said(document.querySelector('main .festival-card h3'))).toBe(titleOf(GLASGOW));
  expect(document.activeElement).toBe(opener);
  expect(opener.isConnected).toBe(true);
});

test('a card of a festival that flies to no airport says how far it is, and that none is within reach when none is', async () => {
  for (const [id, line] of [
    [ALBANIA, `✈ 2 334 km from ${home}`], // near an airport, its city decided not served
    [RIGA, `✈ 1 054 km from ${home} · no airport within 250 km`],
  ] as const) {
    const card = await cardOf(id);
    expect(said(card.querySelector('.flight'))).toBe(line);
    expect(card.querySelector('.flights-btn')).toBeNull();
    expect(compareOf(card)).toBeNull();
  }
});

test('a card of a festival in the home city says no flight is needed', async () => {
  const card = await cardOf(CLOUDKIZ);
  expect(said(card.querySelector('.flight'))).toBe(`In ${home}, no flight needed`);
  expect(compareOf(card)).toBeNull();
});
