// The design with flight prices, and the one without that the same data becomes once its last price is too old, from
// 1 November 2026, in kroner at 10 to the euro (a pass and flight are cheap under 3 000 kr, reasonable under 5 000 kr).
// Four of the fixture's festivals are kept: Glasgow's full pass at 690 kr, with flights to three airports: €208 to GLA
// seen three days before, €150 to EDI seen fourteen days before, and none to ABZ; Prague Kwanza's at 1 000 kr, €350 on
// a reseller's one ticket and €290 on separate ones; Paris's at 500 kr, its flights listed without a price; KUOF's in
// the home city at 900 kr, which needs no flight.
import { expect, test } from 'vitest';
import {
  compareHref,
  countriesHref,
  eventOnMapHref,
  festivalsHref,
  mapHref,
  sourcesHref,
  sqlHref,
} from '../../site/routes.ts';
import { KEY } from '../../site/states.ts';
import { startSite } from './app.ts';
import { GLASGOW, KUOF, KWANZA, PARIS, titleOf } from './community.fixture.ts';
import { atHome, flies, homeOf, kroner, listedAlone, newAirport, priced, searched } from './planted.ts';
import { atWidth, back, cardTitled, cardTitles, mapCardOf, said, shownDialog } from './seen.ts';

const [GLA, OSLO, PAR, PRAGUE] = [titleOf(GLASGOW), titleOf(KUOF), titleOf(PARIS), titleOf(KWANZA)];
let home = '';
const app = await startSite({
  now: '2026-11-01',
  plant: (db) => {
    home = homeOf(db).name;
    kroner(db, 10);
    listedAlone(db, [GLASGOW, KUOF, PARIS, KWANZA]);
    newAirport(db, 'EDI', 'Edinburgh', { name: 'Edinburgh', country: 'GB', at: [55.95, -3.373] });
    newAirport(db, 'ABZ', 'Aberdeen', { name: 'Aberdeen', country: 'GB', at: [57.202, -2.198] });
    flies(db, GLASGOW, [
      ['GLA', 11],
      ['EDI', 55],
      ['ABZ', 199],
    ]);
    flies(db, KWANZA, [['PRG', 12]]);
    flies(db, PARIS, [['CDG', 23]]);
    atHome(db, KUOF);
    for (const [id, amount] of [
      [GLASGOW, 690],
      [KWANZA, 1000],
      [PARIS, 500],
      [KUOF, 900],
    ] as const)
      priced(db, id, amount, 'NOK');
    searched(db, GLASGOW, 'GLA', { on: '2026-10-29', price: 208, out: 1 });
    searched(db, GLASGOW, 'EDI', { on: '2026-10-18', price: 150, out: 0, back: 2 });
    searched(db, GLASGOW, 'ABZ', { on: '2026-10-31', standing: KEY.fare_standing.NO_FLIGHT });
    searched(db, KWANZA, 'PRG', {
      on: '2026-11-01',
      price: 350,
      resold: 'KLM',
      transfer: [290, 'Norwegian and Ryanair'],
    });
    searched(db, PARIS, 'CDG', { on: '2026-10-31', standing: KEY.fare_standing.LISTED });
  },
});
const main = () => document.querySelector('main');
const ALL = { when: 'year' } as const;
const choice = (within = '.sentence-hero') =>
  main()?.querySelector<HTMLSelectElement>(`${within} select[aria-label="For what price"]`);
// what a card says of prices, a line each
const pricesOf = (title: string) =>
  [...cardTitled(title).querySelectorAll('.pass-price, .with-flight')].map((p) => said(p));
const plain = (words: string) => words.replaceAll('\u00a0', ' ');
// what a festival's Getting there says under each airport's distance, its link left out, and at its foot; read, then
// closed, its history entry gone with it
async function gettingThere(
  id: number,
  day?: `${number}-${number}-${number}`,
): Promise<{ checks: (string | undefined)[][]; foot: string | undefined }> {
  const card = await mapCardOf(app, id, day);
  card.querySelector<HTMLButtonElement>('.flights-btn')?.click();
  const dialog = shownDialog('.peek-close');
  const read = {
    checks: [...dialog.querySelectorAll('.peek-flights li')].map((li) =>
      [...li.querySelectorAll('p:not(.flight-where, .flight-link)')].slice(1).map((p) => said(p)),
    ),
    foot: said(dialog.querySelector('.peek-foot')),
  };
  const gone = new Promise((done) => {
    addEventListener('popstate', done, { once: true });
  });
  dialog.querySelector<HTMLButtonElement>('.peek-close')?.click();
  await gone;
  return read;
}

test('a card says its pass with the cheapest flight seen, and the flight, where one has a price', async () => {
  await app.open(festivalsHref(ALL));
  expect(pricesOf(GLA)).toEqual([
    '🎟 Full pass 690 kr',
    'With the flight: about 2 190 kr',
    'flight ~1 500 kr to EDI, seen 14 days ago',
  ]);
  expect(pricesOf(PRAGUE)).toEqual([
    '🎟 Full pass 1 000 kr',
    'With the flight: about 4 500 kr',
    'flight ~3 500 kr to PRG, seen today',
  ]);
  // no price seen, and no flight needed
  expect([pricesOf(PAR), pricesOf(OSLO)]).toEqual([['🎟 Full pass 500 kr'], ['🎟 Full pass 900 kr']]);
});

test('a price fifteen days old is shown no more, and the next cheapest is', async () => {
  await app.open(festivalsHref(ALL), '2026-11-02');
  expect(pricesOf(GLA).slice(1)).toEqual([
    'With the flight: about 2 770 kr',
    'flight ~2 080 kr to GLA, seen 4 days ago',
  ]);
});

test('Getting there says what the latest search to each airport found, and when', async () => {
  const { checks, foot } = await gettingThere(GLASGOW);
  expect(checks).toEqual([
    ['~2 080 kr · 1 stop out · seen 3 days ago'],
    ['~1 500 kr · direct out, 2 stops back · seen 14 days ago'],
    ['no flight found on these dates · checked yesterday'],
  ]);
  expect(foot).toBe(
    'The links open Google Flights on these dates; change them there. A price here is one we saw on the day named, not today’s.',
  );
  expect((await gettingThere(PARIS)).checks).toEqual([['flights, none with a price · checked yesterday']]);
  // a reseller's price said as one, and its cheaper trip on separate tickets
  const [[one, apart] = []] = (await gettingThere(KWANZA)).checks;
  expect(one).toMatch(/^~3 500 kr · seen today · .*KLM$/u);
  expect(apart).toMatch(/^~2 900 kr · .* · .*Norwegian and Ryanair$/u);
  // a search too old says nothing
  expect((await gettingThere(GLASGOW, '2026-11-02')).checks[1]).toEqual([]);
});

test('the sentence asks the price of a pass, or of a pass and flight, the words before the blank with it', async () => {
  await app.open(festivalsHref(ALL));
  const select = choice();
  expect(
    [...(select?.querySelectorAll('optgroup') ?? [])].map((g) => [plain(g.label), [...g.children].map(said)]),
  ).toEqual([
    ['a full pass', ['at any price', 'at a reasonable price', 'at a cheap price']],
    ['a pass and flight', ['at a reasonable price', 'at a cheap price']],
  ]);
  expect([...(choice('.sticky-bar')?.options ?? [])].map((o) => plain(o.text))).toEqual([
    'Any price',
    'Reasonable (under 1 200 kr)',
    'Cheap (under 700 kr)',
    'Reasonable with flight (under 5 000 kr)',
    'Cheap with flight (under 3 000 kr)',
  ]);
  const sentence = () => plain(main()?.querySelector('.sentence')?.textContent ?? '');
  expect(sentence()).toContain('with a full pass');
  if (select == null) throw new Error('the sentence asks no price');
  select.selectedIndex = 4;
  select.dispatchEvent(new Event('change', { bubbles: true }));
  expect(location.hash).toContain('price=trip_cheap');
  expect(sentence()).toContain('with a pass and flight');
  expect(sentence()).not.toContain('with a full pass');
});

test('a price of a trip keeps those under it together, says how many have a flight price, and can keep the rest', async () => {
  await app.open(festivalsHref({ ...ALL, price: 'trip_cheap' }));
  expect(cardTitles()).toEqual([GLA, OSLO]); // the pass alone at home; Paris's flight has no price
  expect(said(main()?.querySelector('.list-summary'))).toBe('2 of 3 have a flight price');
  const box = [...(main()?.querySelectorAll<HTMLLabelElement>('label.check') ?? [])].find(
    (l) => said(l) === 'Include festivals with no flight price',
  );
  box?.querySelector('input')?.click();
  expect(cardTitles()).toEqual([GLA, PAR, OSLO]);
  await app.open(festivalsHref({ ...ALL, price: 'trip_fair' }));
  expect(cardTitles()).toEqual([GLA, OSLO, PRAGUE]);
  // of a pass alone, nothing is said of flights
  await app.open(festivalsHref({ ...ALL, price: 'cheap' }));
  expect(main()?.querySelector('.list-summary')).toBeNull();
});

test('the festivals are ordered by the pass and the flight together, those without a flight price last', async () => {
  await app.open(festivalsHref({ ...ALL, sort: 'trip' }));
  expect(cardTitles()).toEqual([OSLO, GLA, PRAGUE, PAR]);
  expect(said(main()?.querySelector('.list-summary'))).toBe('2 of 3 have a flight price');
});

test('the map is coloured by the cheapest flight, and says how many festivals have one, on a phone too', async () => {
  await app.open(mapHref({ color: 'flight' }));
  const legend = () => document.querySelector('.map-legend');
  expect(said(legend()?.querySelector('strong'))).toBe(`Cheapest flight seen from ${home}`);
  expect([...(legend()?.querySelectorAll('span:not(.size, .priced)') ?? [])].map((s) => said(s))).toEqual([
    'under 1 500 kr',
    '1 500–2 500 kr',
    'over 2 500 kr',
    'no flight price',
  ]);
  await atWidth(390);
  const covered = legend()?.querySelector('.priced');
  expect(said(covered)).toBe('2 of 3 have a flight price');
  expect(covered?.checkVisibility()).toBe(true);
});

test('a country says the cheapest flight seen to it, and sorts by it', async () => {
  await app.open(countriesHref({ sort: 'flight' }));
  const rows = [...(main()?.querySelectorAll('.country-row') ?? [])];
  expect(rows.map((r) => r.querySelector('h2')?.lastChild?.textContent).slice(0, 2)).toEqual([
    'United Kingdom',
    'Czechia',
  ]);
  expect([...(rows[0]?.querySelectorAll('.flight') ?? [])].map((p) => said(p))).toContain(
    '✈ seen from ~1 500 kr to Edinburgh',
  );
});

test('the sources and the SQL page tell of flight prices', async () => {
  await app.open(sourcesHref());
  expect([...(main()?.querySelectorAll('h3') ?? [])].map((h) => h.textContent)).toContain('Flight prices');
  await app.open(sqlHref());
  const [example] = [...(main()?.querySelectorAll('select') ?? [])].flatMap((select) =>
    [...select.options].flatMap((o) => (o.text === 'Flight prices seen in the last 14 days' ? [{ select, o }] : [])),
  );
  if (example === undefined) throw new Error('the SQL page has no example of flight prices');
  example.select.selectedIndex = example.o.index;
  example.select.dispatchEvent(new Event('change', { bubbles: true }));
  expect(main()?.querySelectorAll('.sql-out tbody tr')).toHaveLength(3);
});

// The last price (Prague's, seen on 1 November) is fresh through the 15th.
const LAST = '2026-11-15',
  AFTER = '2026-11-16';
test('the day after the last fresh price the site is the design without flight prices, its links told so', async () => {
  await app.open(festivalsHref({ ...ALL, price: 'trip_cheap' }), LAST);
  expect(main()?.querySelector('.left-out')).toBeNull();
  await app.open(festivalsHref({ ...ALL, price: 'trip_cheap', sort: 'trip' }), AFTER);
  const left = said(main()?.querySelector('.left-out'));
  expect(left).toContain('price=trip_cheap');
  expect(left).toContain('sort=trip');
  expect(choice()?.querySelector('optgroup')).toBeNull();
  expect(pricesOf(PRAGUE)).toEqual(['🎟 Full pass 1 000 kr']);
  await app.open(eventOnMapHref(KWANZA), AFTER);
  expect(said(main())).not.toMatch(/flight price|seen from|With the flight/iu);
  await app.open(sourcesHref(), AFTER);
  expect(said(main())).not.toContain('Flight prices');
});

test('two festivals compared say the cheapest flight seen to each, none where no price was, or none needed', async () => {
  const flights = async (a: number, b: number) => {
    await app.open(compareHref({ a, b }));
    const flight = [...shownDialog('.peek-close').querySelectorAll('.versus')].find(
      (r) => said(r.querySelector('h3')) === 'Flight',
    );
    const read = flight && [...flight.querySelectorAll('.sides > div')].map((side) => plain(said(side) ?? ''));
    await back();
    return read;
  };
  expect(await flights(GLASGOW, KUOF)).toEqual([
    expect.stringMatching(/^~1 500 krto EDI, seen /u),
    `In ${home}, no flight needed`,
  ]);
  expect(await flights(GLASGOW, PARIS)).toEqual([expect.stringMatching(/^~1 500 kr/u), 'No price seen']);
  expect(await flights(KUOF, PARIS)).toBeUndefined(); // no price seen to either: no row
});
