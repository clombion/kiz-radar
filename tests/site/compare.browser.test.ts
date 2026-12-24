// Comparing two festivals, on the page as a visitor uses it on 1 November 2026: from a weekend's line of the festival
// list to the page two are chosen on, to their comparison, and back. Five of the fixture's festivals are kept: KUOF at
// 700 kr and Paris on the same weekend, Glasgow alone on its own, Prague GOLD at 1 000 kr with a code of ours for 10%
// off, and Prague Kwanza with no price yet.
import { expect, test, vi } from 'vitest';
import { compareHref, festivalsHref } from '../../site/routes.ts';
import { startSite } from './app.ts';
import { GLASGOW, KUOF, KWANZA, PARIS, PRAGUE_GOLD, titleOf } from './community.fixture.ts';
import { owners } from './owned.ts';
import { listedAlone, priced, unpriced } from './planted.ts';
import { atWidth, back, buttonOf, cardTitled, heard, said, shownDialog } from './seen.ts';

const short = (id: number) => titleOf(id).split(' – ')[0];
const app = await startSite({
  now: '2026-11-01',
  plant: (db) => {
    const passes = [
      [GLASGOW, 690],
      [KUOF, 700],
      [PARIS, 710],
      [PRAGUE_GOLD, 1000],
    ] as const;
    for (const [id, kroner] of passes) priced(db, id, kroner, 'NOK');
    unpriced(db, KWANZA);
    listedAlone(db, [GLASGOW, KUOF, PARIS, PRAGUE_GOLD, KWANZA]);
    db.run('UPDATE event_promos SET percent_off = 10');
  },
});
function theMain(): HTMLElement {
  const el = document.querySelector('main');
  if (el === null) throw new Error('the page has no <main>');
  return el;
}
const address = () => location.hash.split('?')[1] ?? '';
const rows = () => [...theMain().querySelectorAll<HTMLButtonElement>('.picks button')];
const names = () => rows().map((r) => said(r.querySelector('b')));
const chosenNames = () =>
  rows()
    .filter((r) => r.getAttribute('aria-pressed') === 'true')
    .map((r) => said(r.querySelector('b')));
function row(id: number): HTMLButtonElement {
  const found = rows().find((r) => said(r.querySelector('b')) === short(id));
  if (found === undefined) throw new Error(`no row of ${titleOf(id)} among ${names().join(', ')}`);
  return found;
}
const bar = () => said(theMain().querySelector('.compare-bar'));
function select(label: string): HTMLSelectElement {
  const el = [...theMain().querySelectorAll('select')].find(
    (s) => s.getAttribute('aria-label') === label || said(s.closest('label')?.querySelector('span')) === label,
  );
  if (el === undefined) throw new Error(`the page has no choice ${label}`);
  return el;
}
function choose(label: string, value: string): void {
  const el = select(label);
  el.value = value;
  expect(el.value).toBe(value);
  el.dispatchEvent(new Event('change', { bubbles: true }));
}
async function type(words: string): Promise<void> {
  const box = theMain().querySelector<HTMLInputElement>('input[type="search"]');
  if (box === null) throw new Error('the page has no search field');
  const before = address();
  box.value = words;
  box.dispatchEvent(new InputEvent('input', { bubbles: true }));
  await expect.poll(address).not.toBe(before);
}
// the comparison open, and a row of it by its heading ("From " for the one of the home city): what each festival has, as heard but for its name
const comparison = () => shownDialog('.peek-close');
function versus(dialog: Element, heading: string): (string | undefined)[] | null {
  const found = [...dialog.querySelectorAll('.versus')].find(
    (r) => said(r.querySelector('h3'))?.replace(/^From .+/u, 'From ') === heading,
  );
  return found === undefined ? null : [...found.querySelectorAll('.sides > div')].map((c) => said(c));
}
const spaced = (words: string | undefined) => words?.replaceAll('\u00a0', ' ');
const compareLink = (words: string) => theMain().querySelector<HTMLAnchorElement>(`a[aria-label="${words}"]`);

test('from a weekend’s line to its festivals, and back to the same line', async () => {
  await app.open(festivalsHref({ when: 'year' }));
  compareLink('Compare, Weekend of 20–22 November')?.click();
  await expect.poll(names).toEqual([short(PARIS), short(KUOF)]);
  expect(address()).toBe('at=weekend&from=2026-11-20');
  expect(bar()).toBe('Tap two festivals');
  expect(document.title).toBe('Compare festivals · Kiz Radar');
  buttonOf(theMain(), '‹ Back').click();
  await expect
    .poll(() => document.activeElement?.getAttribute('aria-label'))
    .toBe('Compare, Weekend of 20–22 November');
  expect(address()).toBe('when=year');
});

test('two are chosen, a third replaces neither, and × takes one off', async () => {
  await app.open(compareHref());
  row(KUOF).click();
  await expect.poll(bar).toBe(`${short(KUOF)}×Tap another one`);
  row(GLASGOW).click();
  await expect.poll(bar).toBe(`${short(KUOF)}×${short(GLASGOW)}×Compare`);
  expect(address()).toBe(`a=${KUOF}&b=${GLASGOW}`);
  row(PARIS).click();
  await expect.poll(bar).toContain('Two are chosen. Remove one with × to choose another.');
  expect(chosenNames()).toEqual([short(GLASGOW), short(KUOF)]);
  theMain()
    .querySelector<HTMLButtonElement>(`.slot button[aria-label="Remove ${short(KUOF) ?? ''}"]`)
    ?.click();
  await expect.poll(chosenNames).toEqual([short(GLASGOW)]);
  expect(bar()).not.toContain('Two are chosen');
});

test('an address with both opens their comparison: the key points, then everything', async () => {
  await app.open(compareHref({ a: KUOF, b: PRAGUE_GOLD }));
  const dialog = comparison();
  expect(said(dialog.querySelector('h2'))).toBe('More than 4 weeks apart: you could do both');
  expect(versus(dialog, 'Friends')).toEqual(['Cédric & Christina are teaching', 'Cédric & Christina are going']);
  expect(versus(dialog, 'Full pass')?.map(spaced)).toEqual([
    expect.stringMatching(/^700 kr200 kr cheaper/u),
    expect.stringMatching(/^900 krwith FIXTURE10(?!.*1 000 kr)/u),
  ]);
  expect(versus(dialog, 'From ')?.map(spaced)).toEqual(['305 km1 000 km closer', '1 300 km']);
  expect(versus(dialog, 'Dates')).toBeNull();
  buttonOf(dialog, 'Compare everything').click();
  await expect
    .poll(() => versus(dialog, 'Dates'))
    .toEqual([expect.stringContaining('Fri 20 Nov'), expect.stringContaining('Thu 14 Jan')]);
  buttonOf(dialog, 'Show only the key points').click();
  await expect.poll(() => versus(dialog, 'Dates')).toBeNull();
  // each side is told apart by its festival's name for who cannot see the columns
  expect(heard(dialog.querySelector('.versus .sides > div'))).toMatch(new RegExp(`^${short(KUOF) ?? ''}: `, 'u'));
  await back();
  expect(dialog.open).toBe(false);
  expect(chosenNames()).toContain(short(KUOF));
});

test('the best-known teachers and DJs are apart, and a name leads to its artist', async () => {
  await app.open(compareHref({ a: KUOF, b: PRAGUE_GOLD }));
  const dialog = comparison();
  expect(versus(dialog, 'Headliners: teachers')).toHaveLength(2);
  expect(versus(dialog, 'Headliners: DJs')).toHaveLength(2);
  buttonOf(dialog, 'Compare everything').click();
  await vi.waitUntil(() => versus(dialog, 'Teachers'));
  const everyone = [...dialog.querySelectorAll<HTMLAnchorElement>('.in-full a.artist')];
  const [first] = everyone;
  if (first === undefined) throw new Error('no name of the line-up is a link');
  first.click();
  await expect.poll(() => location.hash).toBe(first.getAttribute('href'));
  expect(dialog.open).toBe(false);
  await expect.poll(() => said(theMain().querySelector('h1'))).toBe(said(first));
});

test('on the same weekend, about the same price is no advantage, and a price not known says why', async () => {
  await app.open(compareHref({ a: KUOF, b: PARIS }));
  const same = comparison();
  expect(said(same.querySelector('h2'))).toBe('Same weekend: it is one or the other');
  expect(versus(same, 'Full pass: about the same price')?.join(' ')).not.toMatch(/cheaper/u);
  await back();
  await app.open(compareHref({ a: KUOF, b: KWANZA }));
  const unknown = versus(comparison(), 'Full pass');
  expect(unknown?.join(' ')).not.toMatch(/cheaper/u);
  expect(unknown?.[1]).not.toMatch(/\d/u);
  await back();
});

test('a festival alone on its weekend is chosen, among its whole month', async () => {
  await app.open(festivalsHref({ when: 'year' }));
  compareLink('Compare, Weekend of 6–8 November')?.click();
  await expect.poll(chosenNames).toEqual([short(GLASGOW)]);
  expect(names()).toEqual([short(GLASGOW), short(PARIS), short(KUOF)]);
  const why = 'Only one festival is on that weekend, so here is all of November 2026.';
  expect(said(theMain())).toContain(why);
  choose('Where', 'FR');
  await expect.poll(names).toEqual([short(PARIS)]);
  expect(said(theMain())).not.toContain(why);
});

test('alone in a search, it says the search is dropped', async () => {
  await app.open(festivalsHref({ country: 'FR' }));
  compareLink('Compare, Weekend of 20–22 November')?.click();
  await expect.poll(chosenNames).toEqual([short(PARIS)]);
  expect(said(theMain())).toContain(
    'Only one festival matches your search that weekend, so here is all of November 2026, anywhere, at any price.',
  );
});

test('the days are those around the festival chosen: its weekend, its month, four weeks, or all', async () => {
  await app.open(compareHref());
  const offered = () => [...select('When').options].map((o) => o.text);
  expect(offered()).toEqual(['All festivals']); // around none yet
  row(GLASGOW).click();
  await expect.poll(offered).toEqual(['Same weekend', 'Same month', 'Within 4 weeks', 'All festivals']);
  choose('When', 'weekend');
  await expect.poll(names).toEqual([short(GLASGOW)]);
  choose('When', 'month');
  await expect.poll(names).toEqual([short(GLASGOW), short(PARIS), short(KUOF)]);
  expect(said(theMain().querySelector('.compare-sum p'))).toBe('3 festivals November 2026');
  choose('When', 'near');
  await expect.poll(address).toBe(`at=near&a=${GLASGOW}`);
  expect(names()).toEqual([short(GLASGOW), short(PARIS), short(KUOF)]);
  row(KUOF).click();
  await expect.poll(chosenNames).toEqual([short(GLASGOW), short(KUOF)]);
  buttonOf(theMain(), 'Compare').click();
  expect(said(comparison().querySelector('h2'))).toBe('Same month: you could do both, on the same month’s pay');
  await back();
  row(KUOF).click();
  row(GLASGOW).click();
  await expect.poll(offered).toEqual(['All festivals']);
  expect(names()).toHaveLength(5);
});

test('a name typed is found past the weekend, which clearing it gives back', async () => {
  await app.open(compareHref({ at: 'weekend', from: '2026-11-20' }));
  await type('glasgow');
  await expect.poll(names).toEqual([short(GLASGOW)]);
  expect(select('When').value).toBe('all');
  await type('');
  await expect.poll(names).toEqual([short(PARIS), short(KUOF)]);
  await type('no such festival');
  await expect.poll(names).toEqual([]);
  expect(said(theMain())).toContain('No festival like that.');
});

test('the orders: friends first, the pass as it is paid, the nearest', async () => {
  await app.open(compareHref());
  choose('Sort by', 'pass');
  await expect.poll(names).toEqual([GLASGOW, KUOF, PARIS, PRAGUE_GOLD, KWANZA].map(short));
  expect(spaced(said(row(PRAGUE_GOLD).lastElementChild?.previousElementSibling))).toBe('900 krwith FIXTURE10');
  choose('Sort by', 'near');
  await expect.poll(() => names()[0]).toBe(short(KUOF));
  choose('Sort by', 'friends');
  await expect.poll(names).toEqual([GLASGOW, KUOF, PRAGUE_GOLD, PARIS, KWANZA].map(short));
  expect(said(row(KUOF))).toContain('Cédric & Christina are teaching');
  expect(said(row(KWANZA))).not.toContain('Siân'); // only maybe going
});

test('an open card of the list compares its festival with others, with the list’s search', async () => {
  await app.open(festivalsHref({ when: 'year' }));
  const card = cardTitled(titleOf(KUOF));
  card.querySelector<HTMLElement>('button[aria-expanded]')?.click();
  const link = await vi.waitUntil(() => [...card.querySelectorAll('a')].find((a) => said(a) === 'Compare with…'));
  expect(link.getAttribute('href')).toBe(compareHref({ at: 'weekend', from: '2026-11-20', a: KUOF }));
  link.click();
  await expect.poll(chosenNames).toEqual([short(KUOF)]);
});

test('a choice draws the rows again holding no more, and keeps the focus on the row used', async () => {
  await app.open(compareHref());
  row(KUOF).focus();
  row(KUOF).click();
  await expect.poll(chosenNames).toEqual([short(KUOF)]);
  expect(document.activeElement).toBe(row(KUOF));
  row(KUOF).click();
  await expect.poll(chosenNames).toEqual([]);
  const held = owners();
  for (const by of ['pass', 'date', 'pass', 'date']) choose('Sort by', by);
  await expect.poll(owners).toBe(held);
});

test.each([375, 1200])(
  'nothing is wider than a %ipx page, the place and price behind a button on a phone',
  async (width) => {
    const phone = width === 375;
    await atWidth(width);
    await app.open(compareHref({ a: KUOF, b: PRAGUE_GOLD }));
    const dialog = comparison();
    expect(dialog.scrollWidth).toBeLessThanOrEqual(dialog.clientWidth);
    await back();
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(width);
    const shown = () => select('Where').checkVisibility();
    expect(shown()).toBe(!phone);
    expect(select('When').checkVisibility()).toBe(true);
    expect(select('Sort by').getBoundingClientRect().top).toBe(select('When').getBoundingClientRect().top);
    buttonOf(theMain(), 'Filters').click(); // drawn on a computer too, unseen
    await expect.poll(shown).toBe(true);
  },
);
