// The recipe code derives from the tickets a page is known to show (pipeline/derive.js, which derive.py runs in a page's
// copy), in Chromium on pages made for each shape a ticket site has: what it derives is read by pipeline/rows.js, as any
// recipe is.
import { afterEach, expect, test } from 'vitest';
import derive, { type Known } from '../../pipeline/derive.js';
import rows from '../../pipeline/rows.js';

afterEach(() => {
  document.body.replaceChildren();
});
const MARKS = ['€', '$', 'kr'];
const ticket = (name: string, base: number, more: Partial<Known> = {}): Known => ({
  name,
  base,
  fee: null,
  marks: ['EUR', '€'],
  sold_out: false,
  second: false,
  key: null,
  ...more,
});
const derived = (html: string, tickets: readonly Known[]) => {
  document.body.innerHTML = html;
  return derive({ tickets, marks: MARKS });
};
// the values the derived recipe reads on a page, row by row
const read = (html: string, tickets: readonly Known[], other = html) => {
  const d = derived(html, tickets);
  if (d.found !== 'row' || d.missing.length > 0) return d;
  document.body.innerHTML = other;
  return rows([d.row, d.fields]).map((r) => [r['key'], r['name'], r['amount'], r['currency'], r['fee'], r['sold_out']]);
};

const line = (id: number, name: string, price: string, left = '<select><option>0</option></select>') =>
  `<tr data-id="${String(id)}"><td class="name">${name}</td><td class="price">${price}</td><td>${left}</td></tr>`;
const table = (...lines: readonly string[]) =>
  `<h1>Kizz &amp; Fun</h1><table><tr><th>Ticket</th><th>Price</th></tr>${lines.join('')}</table><p>Total 0,00 €</p>`;
const LISTED = [
  ['51', 'Full pass', '90,00', '€', null, null],
  ['73', 'Party pass', '1 040,50', '€', null, null],
];
const TWO = table(line(51, 'Full pass', '90,00 €'), line(73, 'Party pass', '1 040,50 €', 'Sold out'));

test('a table’s rows, their ids, prices and the words that say one is sold out, and not its heading', () => {
  expect(read(TWO, [ticket('Full pass', 90), ticket('PARTY PASS', 1040.5, { sold_out: 'Sold out' })])).toEqual([
    ['51', 'Full pass', '90,00', '€', null, null],
    ['73', 'Party pass', '1 040,50', '€', null, 'Sold out'],
  ]);
});

test('a recipe derived from one page reads another of its site', () => {
  const other = table(line(8, 'Day pass', '35,00 €'), line(9, 'Night', '15,00 €'), line(12, 'Gala', '60,00 €'));
  expect(read(TWO, [ticket('Full pass', 90), ticket('Party pass', 1040.5)], other)).toEqual([
    ['8', 'Day pass', '35,00', '€', null, null],
    ['9', 'Night', '15,00', '€', null, null],
    ['12', 'Gala', '60,00', '€', null, null],
  ]);
});

const card = (id: string, name: string, [price, fee, pays]: readonly [string, string, string]) =>
  `<div class="p-6 border"><div class="text-lg font-bold">${name}</div><div class="text-xl font-semibold">${price} €</div>
   <div class="mt-1">${pays} € (${fee} € fee)</div><span data-ticket="${id}">+</span></div>`;

test('cards of layout classes alone, and a fee beside the total it makes', () => {
  const html = `<div class="p-6">Book now</div><div>${card('a-1f', 'Full', ['80,00', '2,80', '82,80'])}${card('b-2e', 'VIP', ['160,00', '5,60', '165,60'])}</div>`;
  expect(read(html, [ticket('Full', 80, { fee: 2.8 }), ticket('VIP', 160, { fee: 5.6 })])).toEqual([
    ['a-1f', 'Full', '80,00', '€', '2,80', null],
    ['b-2e', 'VIP', '160,00', '€', '5,60', null],
  ]);
});

test('a page that holds its tickets twice, once for a narrow screen', () => {
  const list = (kind: string) =>
    `<ul id="${kind}">${['Full', 'Party'].map((n, i) => `<li class="offer" data-ref="r${String(i * 7 + 3)}"><b>${n}</b> <i>€${String(90 - i * 50)}</i></li>`).join('')}</ul>`;
  const html = `<div hidden>${list('narrow')}</div>${list('wide')}`;
  expect(read(html, [ticket('Full', 90), ticket('Party', 40)])).toEqual([
    ['r3', 'Full', '90', '€', null, null],
    ['r10', 'Party', '40', '€', null, null],
  ]);
});

const PRODUCTS = `<ul><li class="product post-3418 instock"><h2>Full</h2><span>€25</span></li>
  <li class="product post-977 instock"><h2>Party</h2><span>€10</span></li></ul>`;

test('an id known beforehand is found among a row’s classes, and the name stands for one that is not', () => {
  const known = [ticket('Full', 25, { key: '3418' }), ticket('Party', 10)];
  expect(read(PRODUCTS, known)).toEqual([
    ['3418', 'Full', '25', '€', null, null],
    ['977', 'Party', '10', '€', null, null],
  ]);
  expect(read(PRODUCTS, [ticket('Full', 25), ticket('Party', 10)])).toEqual([
    ['Full', 'Full', '25', '€', null, null],
    ['Party', 'Party', '10', '€', null, null],
  ]);
});

test('an id the site has changed since is no longer looked for', () => {
  const known = [ticket('Full pass', 90, { key: '51' }), ticket('Party pass', 1040.5, { key: '72' })];
  expect(read(TWO, known)).toEqual(LISTED);
});

test('a free ticket shows a word, and its currency is the page’s', () => {
  const html = table(line(51, 'Full pass', '90,00 €'), line(73, 'Child', 'Free'));
  const got = derived(html, [ticket('Full pass', 90), ticket('Child', 0)]);
  expect(got.found === 'row' && rows([got.row, got.fields])).toMatchObject([
    { price: '90,00 €', amount: '90,00', currency: '€' },
    { price: 'Free', amount: null, currency: '€' },
  ]);
});

test('one ticket alone, whose id is known', () => {
  expect(read(table(line(51, 'Full pass', '90,00 €')), [ticket('Full pass', 90, { key: '51' })], TWO)).toEqual(LISTED);
});

test('what cannot be derived is said', () => {
  expect(derived(TWO, [ticket('Full pass', 90), ticket('Gala', 60)])).toEqual({ found: 'not_on_page' });
  expect(
    derived('<div><b>Full</b> <i>€90</i> <b>Gala</b> <i>€60</i></div>', [ticket('Full', 90), ticket('Gala', 60)]),
  ).toEqual({
    found: 'no_rows',
  });
  const [full, party] = [ticket('Full pass', 90), ticket('Party pass', 1040.5)];
  expect(derived(TWO, [full, { ...party, fee: 7 }])).toMatchObject({ found: 'row', missing: ['fee'] });
  expect(derived(TWO, [full, { ...party, sold_out: true }])).toMatchObject({ missing: ['sold_out'] }); // in no word
  expect(derived(TWO, [full, { ...party, second: true }])).toMatchObject({
    missing: ['alt_price', 'alt_amount', 'alt_currency'],
  });
});
