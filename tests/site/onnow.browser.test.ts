// A festival on now, on Friday 6 November 2026: its days, its card's tag, and the Festivals page's On now filter. The
// fixture's festivals: Glasgow, on from Friday 6 to Monday 9 November; KUOF, to come on 20–22 November; Paris's row
// pinned in Oslo on Saturday 7 and Sunday 8 November; Prague Kwanza, from Thursday 11 February 2027; and Cloudkiz,
// unpriced, on 26–28 February. Every other festival is moved to 2031. Each of the first four has one full pass of
// 1 240 kr on sale.
import { expect, test } from 'vitest';
import { festivalsHref } from '../../site/routes.ts';
import { startSite } from './app.ts';
import { CLOUDKIZ, GLASGOW, KUOF, KWANZA, PARIS, pinFestival, titleOf } from './community.fixture.ts';
import { flies, homeOf, movedAway, priced, unpriced } from './planted.ts';
import { cardTitled, cardTitles, mapCardOf, said } from './seen.ts';

const SATURDAY = PARIS;
let home = ''; // the home city's name, read as the data is planted
const app = await startSite({
  now: '2026-11-06',
  plant: (db) => {
    home = homeOf(db).name;
    movedAway(db, [GLASGOW, KUOF, SATURDAY, KWANZA, CLOUDKIZ]);
    pinFestival(db, [SATURDAY, titleOf(SATURDAY), '2026-11-07', '2026-11-08', 'Oslo', 'NO', 305]);
    for (const id of [GLASGOW, SATURDAY, KUOF, KWANZA]) priced(db, id, 1240, 'NOK');
    unpriced(db, CLOUDKIZ);
    flies(db, GLASGOW, [['GLA', 11]]);
    flies(db, SATURDAY, [['OSL', 37]]);
    flies(db, KUOF, [['OSL', 37]]);
    flies(db, KWANZA, [['PRG', 12]]);
  },
});

// a festival's card opened on the map, on the day given or else the start's
const cardOf = async (id: number, day?: `${number}-${number}-${number}`) => await mapCardOf(app, id, day);
const main = () => document.querySelector('main');
// what a card says of its pass and of getting there, and its tag
const passOf = (card: Element) => said(card.querySelector('.pass-price'));
const travelOf = (card: Element) => said(card.querySelector('.flight'));
const tagOf = (card: Element) => said(card.querySelector('.now-tag'));

test('a festival is on from its first day to its last, both included, and still to attend while it is', async () => {
  // Glasgow on the Festivals page of its country, on a day: its tag, untagged, or not listed
  const glasgowOn = async (day: `${number}-${number}-${number}`) => {
    await app.open(festivalsHref({ country: 'GB' }), day);
    return cardTitles().includes(titleOf(GLASGOW)) ? (tagOf(cardTitled(titleOf(GLASGOW))) ?? 'untagged') : 'not listed';
  };
  expect(await glasgowOn('2026-11-05')).toBe('untagged'); // the day before
  expect(await glasgowOn('2026-11-06')).toBe('On now'); // its first day
  expect(await glasgowOn('2026-11-09')).toBe('On now'); // its last
  expect(await glasgowOn('2026-11-10')).toBe('not listed'); // the day after
  // ended, not only unlisted: opened on the map, it widens the map's When from Upcoming to All dates, as a festival
  // with no day still to come does, where on its last day it leaves it
  const whenOnMap = async (day: `${number}-${number}-${number}`) => {
    await cardOf(GLASGOW, day);
    return said(main()?.querySelector('select[aria-label="When"] option:checked'));
  };
  expect(await whenOnMap('2026-11-09')).toBe('Upcoming');
  expect(await whenOnMap('2026-11-10')).toBe('All dates');
});

test('a festival on now has an On now tag before its place on its card, and one to come none', async () => {
  const glasgow = await cardOf(GLASGOW);
  expect(said(glasgow.querySelector('.where .now-tag'))).toBe('On now');
  expect(said(glasgow.querySelector('.where'))).toMatch(/^On now /u);
  expect(tagOf(await cardOf(KUOF))).toBeUndefined();
});

test('a festival on now says its pass and how far it is as one to come does, its flights linked while it flies out', async () => {
  const glasgow = await cardOf(GLASGOW);
  // the search of its stay's flights is linked through the day it flies out on, which is today
  expect([tagOf(glasgow), passOf(glasgow), travelOf(glasgow)]).toEqual([
    'On now',
    '🎟 Full pass 1 240 kr',
    `✈ 703 km from ${home} · Compare flights ↗ · Getting there · 1`,
  ]);
  const kuof = await cardOf(KUOF);
  expect([tagOf(kuof), passOf(kuof), travelOf(kuof)]).toEqual([
    undefined,
    '🎟 Full pass 1 240 kr',
    `✈ 305 km from ${home} · Compare flights ↗ · Getting there · 1`,
  ]);
  // past the day it flies out on, how far it is alone, with a price or none
  const thursday = await cardOf(KWANZA, '2027-02-12');
  expect([tagOf(thursday), passOf(thursday), travelOf(thursday)]).toEqual([
    'On now',
    '🎟 Full pass 1 240 kr',
    `✈ 1 300 km from ${home}`,
  ]);
  const unpricedOn = await cardOf(CLOUDKIZ, '2027-02-27');
  expect([tagOf(unpricedOn), travelOf(unpricedOn)]).toEqual(['On now', `✈ 889 km from ${home}`]);
});

// the Festivals page's On now box, its label, and the tags under the sentence
const onNow = () =>
  [...(main()?.querySelectorAll<HTMLLabelElement>('label.check') ?? [])].find(
    (l) => said(l)?.startsWith('On now only') === true,
  );
const box = () => onNow()?.querySelector('input');
const sentenceTags = () => [...(main()?.querySelectorAll('.sentence-hero .with-tag .tag') ?? [])].map((t) => said(t));
// by their first day: Glasgow, Saturday's, KUOF
const ALL = [titleOf(GLASGOW), titleOf(SATURDAY), titleOf(KUOF)];

test('the filters keep only the festivals on today, shown as an On now tag and kept in the address', async () => {
  await app.open(festivalsHref());
  expect(cardTitles()).toEqual(ALL);
  expect([box()?.checked, box()?.disabled]).toEqual([false, false]);
  box()?.click(); // in a panel the page shows only once opened: a click of the DOM's
  expect([cardTitles(), sentenceTags()]).toEqual([[titleOf(GLASGOW)], ['On now ×']]);
  expect(location.hash).toContain('onnow=1');
  // from the address again
  await app.open(location.hash);
  expect([box()?.checked, cardTitles(), sentenceTags()]).toEqual([true, [titleOf(GLASGOW)], ['On now ×']]);
  // the tag's × takes it off
  main()?.querySelector<HTMLButtonElement>('.sentence-hero .with-tag button[aria-label="Remove “On now”"]')?.click();
  expect([cardTitles(), sentenceTags(), location.hash.includes('onnow')]).toEqual([ALL, [], false]);
  // an address asking for what the filter is not leaves it off
  await app.open(festivalsHref({ onnow: 2 }));
  expect([box()?.checked, cardTitles()]).toEqual([false, ALL]);
});

test('with no festival on today among those the other choices keep, the filter is off and says why', async () => {
  await app.open(festivalsHref({ country: 'NO' }));
  expect(box()?.disabled).toBe(true);
  expect(said(onNow())).toBe('On now only (none on today)');
  expect(cardTitles()).toEqual([titleOf(SATURDAY), titleOf(KUOF)]);
});
