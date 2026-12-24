// What a full pass costs, wherever festivals are compared by it, on 1 November 2026 in kroner (the steps of
// pipeline/site.toml: cheap under 700 kr, reasonable under 1 200 kr). Four of the fixture's festivals are kept, every
// other no longer listed: Glasgow's full pass at 690 kr, KUOF's at 700 kr, Paris's at €120 (converted, so approximate)
// and Prague Kwanza's with no price yet, held over the end of April.
import { expect, test } from 'vitest';
import { countriesHref, festivalsHref } from '../../site/routes.ts';
import { startSite } from './app.ts';
import { GLASGOW, KUOF, KWANZA, PARIS, titleOf } from './community.fixture.ts';
import { held, listedAlone, priced, unpriced } from './planted.ts';
import { cardTitled, cardTitles, said } from './seen.ts';

const GLA = titleOf(GLASGOW),
  OSLO = titleOf(KUOF),
  PAR = titleOf(PARIS),
  PRAGUE = titleOf(KWANZA);
const app = await startSite({
  now: '2026-11-01',
  plant: (db) => {
    listedAlone(db, [GLASGOW, KUOF, PARIS, KWANZA]);
    priced(db, GLASGOW, 690, 'NOK');
    priced(db, KUOF, 700, 'NOK');
    priced(db, PARIS, 120, 'EUR');
    unpriced(db, KWANZA);
    held(db, KWANZA, '2027-04-30', '2027-05-02'); // over a month end
  },
});
const main = () => document.querySelector('main');
// a choice of the page by its name, and the words of its options
const choice = (name: string, within = '.sentence-hero') =>
  main()?.querySelector<HTMLSelectElement>(`${within} select[aria-label="${name}"]`);
const options = (select: HTMLSelectElement | null | undefined) =>
  [...(select?.options ?? [])].map((o) => o.text.replaceAll('\u00a0', ' '));
const passOf = (title: string) => said(cardTitled(title).querySelector('.pass-price'));

test('the sentence asks where, when and for what price of a full pass, each blank with its own words', async () => {
  await app.open(festivalsHref());
  // the words between the blanks, each blank's own left out, and what each blank shows
  const sentence = main()?.querySelector('.sentence');
  const between = [...(sentence?.childNodes ?? [])]
    .flatMap((n) => (n instanceof HTMLElement && n.matches('.nowrap') ? [...n.childNodes] : [n]))
    .filter((n) => n instanceof Text)
    .map((n) => n.textContent.replaceAll('\u00a0', ' ').trim())
    .filter(Boolean);
  expect(between).toEqual(['I want to go to a', 'festival', ',', ',', 'with a full pass', '.']);
  expect(['Where to', 'When', 'For what price'].map((name) => choice(name)?.selectedOptions[0]?.text)).toEqual([
    'anywhere',
    'in the next 3 months',
    'at any price',
  ]);
  expect(options(choice('Where to')).slice(0, 1)).toEqual(['anywhere']);
  expect(options(choice('Where to'))).toContain('in France');
  expect(options(choice('Where to'))).toContain('in the United Kingdom');
  expect(options(choice('When'))).toEqual(['this weekend', 'in the next 3 months', 'in the next year']);
  expect(options(choice('For what price'))).toEqual(['at any price', 'at a reasonable price', 'at a cheap price']);
  // the bar's, in short, each step with the amount a pass is under
  expect(options(choice('For what price', '.sticky-bar'))).toEqual([
    'Any price',
    'Reasonable (under 1 200 kr)',
    'Cheap (under 700 kr)',
  ]);
});

test('a card says its full pass and what it costs, approximately when converted, or why it has no price', async () => {
  await app.open(festivalsHref({ when: 'year' }));
  expect([passOf(GLA), passOf(OSLO), passOf(PAR)]).toEqual([
    '🎟 Full pass 690 kr',
    '🎟 Full pass 700 kr',
    expect.stringMatching(/^🎟 Full pass ~1 \d{3} kr$/u),
  ]);
  expect(passOf(PRAGUE)).toMatch(/^🎟 /u);
  expect(passOf(PRAGUE)).not.toMatch(/kr/u);
  // nothing of a flight's price on any card
  expect(said(main()?.querySelector('.festival-cards'))).not.toMatch(/flight to|no flight price|already started/u);
});

test('a price keeps the full passes under its step, and those with no price when asked for', async () => {
  await app.open(festivalsHref({ when: 'year', price: 'cheap' }));
  expect(cardTitles()).toEqual([GLA]); // 700 kr is not under 700 kr
  await app.open(festivalsHref({ when: 'year', price: 'fair' }));
  expect(cardTitles()).toEqual([GLA, OSLO]);
  const box = [...(main()?.querySelectorAll<HTMLLabelElement>('label.check') ?? [])].find(
    (l) => said(l) === 'Include festivals with no pass price yet',
  );
  box?.querySelector('input')?.click();
  expect(cardTitles()).toEqual([GLA, OSLO, PRAGUE]);
  expect(location.hash).toContain('unchecked=1');
  // at any price there is nothing to include
  await app.open(festivalsHref({ when: 'year' }));
  expect(said(main())).not.toContain('Include festivals with no pass price yet');
});

test('the festivals are ordered by the soonest or by the cheapest full pass, those with none last', async () => {
  await app.open(festivalsHref({ when: 'year' }));
  const order = [...(main()?.querySelectorAll('#more-panel label.field') ?? [])].find(
    (l) => said(l.querySelector('span')) === 'Order',
  );
  expect(options(order?.querySelector('select'))).toEqual(['Soonest first', 'Cheapest pass first']);
  expect(cardTitles()).toEqual([GLA, PAR, OSLO, PRAGUE]);
  await app.open(festivalsHref({ when: 'year', sort: 'pass' }));
  expect(cardTitles()).toEqual([GLA, OSLO, PAR, PRAGUE]);
});

test('a link that asks for the price of a trip, or its order, is told so, and shows the festivals all the same', async () => {
  await app.open(festivalsHref({ when: 'year', reach: 'cheap', sort: 'fare' }));
  expect(said(main()?.querySelector('.left-out'))).toBe(
    'The link asks for reach=cheap, sort=fare, which are not among the choices here.',
  );
  expect(cardTitles()).toEqual([GLA, PAR, OSLO, PRAGUE]);
});

// a country's line of the Countries page, by its name
const countryLine = (name: string) =>
  said(
    [...(main()?.querySelectorAll('.country-row') ?? [])]
      .find((r) => said(r.querySelector('h2'))?.endsWith(name) === true)
      ?.querySelector('.flight'),
  );

test('a country says what its cheapest full pass costs and how far its nearest festival is', async () => {
  await app.open(countriesHref());
  expect(said(main()?.querySelector('.page-intro p'))).toMatch(
    /^Every country with festivals in the listings: how many are coming up, how far they are from \S[^,]*, what a full pass costs, and whether the line-ups are mostly local or international\.$/u,
  );
  expect([...(main()?.querySelectorAll('.map-bar .seg button') ?? [])].map((b) => said(b))).toEqual([
    'Coming up',
    'Pass',
    'Nearest',
    'Artists',
  ]);
  // one city each: its distance alone
  expect(countryLine('United Kingdom')).toBe('🎟 Full passes from 690 kr · 703 km (Glasgow)');
  expect(countryLine('Norway')).toBe('🎟 Full passes from 700 kr · 305 km (Oslo)');
  expect(countryLine('Czechia')).toBe('🎟 No pass price yet · 1 300 km (Prague)');
  // each country's name, after its flag
  const order = () => [...(main()?.querySelectorAll('.country-row h2') ?? [])].map((h) => h.lastChild?.textContent);
  await app.open(countriesHref({ sort: 'pass' }));
  expect(order()).toEqual(['United Kingdom', 'Norway', 'France', 'Czechia']);
  await app.open(countriesHref({ sort: 'near' }));
  expect(order()).toEqual(['Norway', 'United Kingdom', 'France', 'Czechia']);
});

test('the soonest first, the cards are under a line for each weekend; in another order, under one for them all', async () => {
  const lines = () =>
    [...(main()?.querySelectorAll('.festival-cards > *') ?? [])].map((el) =>
      el.matches('.weekend')
        ? [...el.querySelectorAll('h2, p, a')].map((c) => said(c)).join(', ')
        : said(el.querySelector('h3')),
    );
  await app.open(festivalsHref({ when: 'year' }));
  expect(lines()).toEqual([
    'Weekend of 6–8 November, 1 festival, Compare',
    GLA,
    'Weekend of 20–22 November, 2 festivals, Compare',
    PAR,
    OSLO,
    'Weekend of 30 April – 2 May, 1 festival, Compare',
    PRAGUE,
  ]);
  await app.open(festivalsHref({ when: 'year', sort: 'pass' }));
  expect(lines()).toEqual(['Next year, 4 festivals, Compare', GLA, OSLO, PAR, PRAGUE]);
});
