// A page recipe's row and fields, derived from the tickets a page is known to show, with no model
// (pipeline/derive.py runs it in a page's copy, without this module's export;
// tests/site/derive.browser.test.ts runs it in Chromium). It finds each ticket's name and price in the page, the
// elements around them that could be its row, and for the row and each field the first selector that gives every ticket
// what it is known to have, an attribute a site means to keep before a class, and a class before a layout's.
// What it gives is what pipeline/rows.js reads by: derive.d.ts has the shapes.
export default ({ tickets, marks }) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const same = (a, b) => a != null && b != null && Math.abs(a - b) < 0.005;
  const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const quoted = v => `'${v.replace(/[\\']/g, '\\$&')}'`;
  const first = (list, f) => {
    for (const x of list) {
      const got = f(x);
      if (got != null) return got;
    }
    return null;
  };
  // a number as tickets_reading.number reads it: the last separator before one or two digits is the decimal point
  const number = s => {
    const t = s.replace(/\s/g, '');
    const [, whole, dec] = /^(.*)[.,](\d{1,2})$/.exec(t) || [null, t, ''];
    return /\d/.test(t) ? Number(`${whole.replace(/\D/g, '')}.${dec || 0}`) : null;
  };
  const NUMBER = '(\\d+(?:[.,]\\d+)*)';
  const SPACED = '(\\d+(?:[.,]\\d+|[ \\u00a0\\u202f]\\d{3}(?!\\d))*)'; // 1 800,00 too
  const numbers = t => [SPACED, NUMBER].flatMap(p => [...t.matchAll(new RegExp(p, 'g'))].map(m => number(m[1])));

  // ---- the page's elements and their texts
  const els = [...document.body.querySelectorAll('*')].filter(e => !e.closest('script,style,noscript,template,svg'));
  const texts = new Map(els.map(e => [e, norm(e.innerText)]));
  const text = e => texts.get(e) ?? norm(e.innerText);
  const shown = e => e.getClientRects().length > 0;
  const deepest = list => {
    const all = new Set(list);
    const holds = new Set();
    for (const e of list) for (let x = e.parentElement; x; x = x.parentElement) if (all.has(x)) holds.add(x);
    return list.filter(e => !holds.has(e));
  };
  const visible = list => (list.some(shown) ? list.filter(shown) : list);
  const priced = els.filter(e => text(e).length < 400).map(e => [e, numbers(text(e))]);
  const FREE = /^(free|gratuit|gratis|gratuito|kostenlos)$/i; // as tickets_reading.FREE
  const costs = (t, e, ns) => ns.some(n => same(n, t.base)) || (t.base === 0 && FREE.test(text(e)));
  const called = s => norm(s).toLowerCase();
  const named = tickets.map(t => visible(deepest(els.filter(e => called(text(e)) === called(t.name)))));
  const costing = tickets.map(t => deepest(priced.filter(([e, ns]) => costs(t, e, ns)).map(([e]) => e)));

  // ---- each ticket's elements that could be its row: from the smallest holding its name beside its price (and its id,
  // when that is known and in the page) to the largest holding no other ticket's
  const attributed = (e, key) => [...e.attributes].some(a => a.value.includes(key));
  const keyed = tickets.map(t => (t.key ? els.filter(e => attributed(e, t.key)) : []));
  const taken = new Set();
  if (tickets.some((_, i) => !named[i].length || !costing[i].length)) return { found: 'not_on_page' };
  const cores = tickets.map((_, i) => {
    const around = named[i].map(n => {
      let x = n;
      while (x && !costing[i].some(p => x.contains(p))) x = x.parentElement;
      return x;
    });
    const near = around.filter(x => x && !taken.has(x)).sort((a, b) => text(a).length - text(b).length)[0];
    if (near) taken.add(near);
    return near;
  });
  if (cores.some(c => !c)) return { found: 'no_rows' };
  const chains = cores.map((core, i) => {
    const chain = [];
    for (let x = core; x && x !== document.body; x = x.parentElement) {
      if (cores.some((o, j) => j !== i && x.contains(o))) break;
      chain.push(x);
    }
    const from = chain.findIndex(x => keyed[i].some(k => x.contains(k)));
    return chain.slice(Math.max(from, 0));
  });

  // ---- the selectors an element could be found by, each with how likely a site is to keep it (lower is likelier)
  const LAYOUT =
    /[:[\]/!]|^-?(m|p)[trblxy]?-|^(w|h|min|max|size|text|font|bg|border|flex|grid|gap|items|justify|self|content|rounded|space|inline|block|shrink|grow|basis|uppercase|align|leading|tracking|opacity|cursor|overflow|z|top|left|right|bottom|absolute|relative|fixed|sticky|static|hidden|shadow|transition|duration|col|row|order|float|clear|truncate|whitespace|break|container|d)(-|$)/;
  const KEPT = /^(id|name|for|itemprop|property|role|type|data-.*|aria-controls)$/;
  const selectors = e => {
    const tag = e.tagName.toLowerCase();
    const out = [[tag, /^(div|span|p|td|li|a)$/.test(tag) ? 6 : 3]];
    for (const { name, value } of e.attributes) {
      if (!KEPT.test(name)) continue;
      const stem = value.replace(/\d[\w-]*$/, ''); // ticket-17 is a ticket's own: ticket- is the site's
      if (value && value.length < 60 && !/[\d\s]/.test(value)) out.push([`${tag}[${name}=${quoted(value)}]`, 0]);
      if (stem.length > 2 && stem !== value && stem.length < 60) out.push([`${tag}[${name}^=${quoted(stem)}]`, 1]);
      out.push([`${tag}[${name}]`, 1]);
    }
    const layout = [];
    for (const c of e.classList) {
      if (/\d{3}/.test(c)) continue; // one ticket's own, such as post-1234
      if (LAYOUT.test(c)) layout.push(c);
      else out.push([`${tag}.${CSS.escape(c)}`, 2]);
    }
    layout.forEach((c, i) => {
      out.push([`${tag}.${CSS.escape(c)}`, 4]);
      for (const d of layout.slice(i + 1)) out.push([`${tag}.${CSS.escape(c)}.${CSS.escape(d)}`, 5]);
    });
    return out;
  };
  const ranked = list => [...list].sort((a, b) => a[1] - b[1]);
  const placed = (e, row) => {
    // by its parent, or the element before it, when nothing of its own tells it apart
    const own = selectors(e);
    const by = (other, joint, more) =>
      other && row.contains(other) && other !== row
        ? selectors(other).slice(0, 12).flatMap(([p, k]) => own.slice(0, 6).map(([s, l]) => [`${p} ${joint} ${s}`, Math.max(k, l) + more]))
        : [];
    return ranked([...own, ...by(e.parentElement, '>', 1), ...by(e.previousElementSibling, '+', 2)]);
  };

  // ---- the fields of these rows
  const fieldsOf = rows => {
    const missing = [];
    const at = (row, css) => (css ? row.querySelector(css) : row);
    const candidates = targets =>
      [...new Map(targets.flatMap((e, i) => (e ? (e === rows[i] ? [[null, 6]] : placed(e, rows[i])) : [])).map(c => [c[0], c])).values()];
    // the first of these elements' selectors by which every row's text passes, with what it passes as
    const field = (name, targets, passes) => {
      const got = first(ranked(candidates(targets)), ([css]) => passes(rows.map(r => at(r, css)), css));
      if (!got) missing.push(name);
      return got;
    };
    const raw = e => (e ? e.innerText : null);
    // the pattern whose first group is each row's value (none, where it is null), by what is written before the number
    const pattern = (ts, values) => {
      const i = values.findIndex(v => v != null);
      const gives = p => {
        const re = new RegExp(p);
        return ts.every((t, j) => {
          const m = t == null ? null : re.exec(t);
          return values[j] == null ? !m : m != null && same(number(m[1]), values[j]);
        });
      };
      const tried = [SPACED, NUMBER].flatMap(group =>
        [...(ts[i] ?? '').matchAll(new RegExp(group, 'g'))]
          .filter(m => same(number(m[1]), values[i]))
          .flatMap(m => {
            const before = ts[i].slice(Math.max(0, m.index - 14), m.index);
            const after = ts[i].slice(m.index + m[0].length).match(/^\s*\S{0,12}/)[0];
            const kept = s => s.split(/\s+/).map(escRe).join('\\s*');
            const led = [...Array(before.length + 1).keys()].map(n => before.slice(before.length - n)).filter(b => !/\d/.test(b));
            return [...led.map(b => kept(b) + group), ...(/\d/.test(after) ? [] : led.map(b => kept(b) + group + kept(after)))];
          }),
      );
      return tried.find(gives) ?? null;
    };
    const inside = (i, test) => {
      const all = [rows[i], ...rows[i].querySelectorAll('*')].filter(e => texts.has(e) && test(e));
      return deepest(all).sort((a, b) => text(a).length - text(b).length)[0];
    };
    const find = (css, match = null, attr = null) => ({ css, attr, match });

    const name = field('name', rows.map((r, i) => named[i].find(n => r.contains(n))), (es, css) =>
      es.every((e, i) => e && called(raw(e)) === called(tickets[i].name)) ? find(css) : null,
    );
    const prices = rows.map((r, i) => costing[i].filter(p => r.contains(p)).sort((a, b) => text(a).length - text(b).length)[0]);
    const amount = field('amount', prices, (es, css) => {
      if (es.some(e => !e || !norm(raw(e)))) return null;
      const free = es.map((e, i) => tickets[i].base === 0 && FREE.test(norm(raw(e))));
      const match = free.every(Boolean) ? SPACED : pattern(es.map(raw), tickets.map((t, i) => (free[i] ? null : t.base)));
      return match && find(css, match);
    });
    const price = amount && find(amount.css);

    const known = tickets.map(t => t.marks);
    const mark = `(${[...marks].sort((a, b) => b.length - a.length).map(escRe).join('|')}|[A-Z]{3})`;
    const marked = p => t => t.match(new RegExp(p))?.[1] ?? null;
    const own = `(${[...new Set(known.flat())].sort((a, b) => b.length - a.length).map(escRe).join('|')})`;
    const marking = (es, css) =>
      first([mark, own], p => (es.every((e, i) => e && known[i].includes(marked(p)(raw(e)))) ? find(css, p) : null));
    const holding = rows.map((_, i) => inside(i, e => known[i].some(m => text(e).includes(m))));
    let currency = first(ranked([...candidates(prices.slice(0, 1)), ...candidates(holding.slice(0, 1))]), ([css]) => marking(rows.map(r => at(r, css)), css));
    if (!currency && known.every(k => k[0] === known[0][0]) && price?.css) {
      // a free ticket's row shows none: the first any price on the page shows
      const all = rows.map(r => at(r, price.css)).map(raw).join('\n');
      const p = [mark, own].find(x => known[0].includes(marked(x)(all)));
      if (p) currency = { ...find(price.css, p), page: true };
    }
    if (!currency) missing.push('currency');

    let fee = null;
    const fees = tickets.map(t => t.fee);
    if (fees.some(f => f != null)) {
      const targets = rows.map((_, i) => (fees[i] == null ? null : inside(i, e => numbers(text(e)).some(n => same(n, fees[i])))));
      fee = field('fee', targets, (es, css) => {
        const match = pattern(es.map(raw), fees);
        return match && find(css, match);
      });
    }

    let soldOut = null;
    const over = tickets.map(t => t.sold_out);
    if (over.some(Boolean)) {
      const words = [...new Set(over.filter(w => typeof w === 'string'))].map(escRe).join('|');
      const told = over.every((w, i) => new RegExp(words || '$^').test(raw(rows[i])) === Boolean(w));
      if (told) soldOut = find(null, words);
      else missing.push('sold_out');
    }
    if (tickets.some(t => t.second)) missing.push('alt_price', 'alt_amount', 'alt_currency'); // none is derived

    const key = keyOf(rows, at, candidates);
    if (!key) missing.push('key');
    return { missing, fields: { key: key || name, name, price, amount, currency, fee, sold_out: soldOut } };
  };

  // ---- a ticket's id: where the ids known are, or, none known, what each row has another of and looks like an id
  const keyOf = (rows, at, candidates) => {
    const byName = tickets.every(t => !t.key || called(t.key) === called(t.name)); // as where a site shows no id
    const known = tickets.map((t, i) => (byName || keyed[i].some(e => rows[i].contains(e)) ? t.key : null)); // or it changed
    const reads = (css, attr, match) => {
      const vs = rows.map(r => at(r, css)?.getAttribute(attr) ?? null).map(v => (v == null || !match ? v : (v.match(new RegExp(match))?.[1] ?? null)));
      return vs.every(Boolean) && new Set(vs).size === vs.length ? vs : null;
    };
    const across = (css, attr, match, right) => {
      const vs = reads(css, attr, match);
      return vs && right(vs) ? { css, attr, match } : null;
    };
    const within = i => [rows[i], ...rows[i].querySelectorAll('*')];
    const alone = (e, i) => ranked(candidates(rows.map((_, j) => (j === i ? e : null)))).map(([css]) => css);
    const i = known.findIndex(Boolean);
    if (i >= 0) {
      if (byName && new Set(tickets.map(t => called(t.name))).size === rows.length)
        return fieldOfName(rows, candidates, at);
      const right = vs => vs.every((v, j) => !known[j] || v === known[j]);
      return first(within(i), e =>
        first([...e.attributes].filter(a => a.name !== 'style' && a.value.includes(known[i])), a => {
          const word = a.value.split(/\s+/).find(w => w.includes(known[i]));
          if (!word) return null;
          const [pre, post] = [word.slice(0, word.indexOf(known[i])), word.slice(word.indexOf(known[i]) + known[i].length)];
          const match = a.value === known[i] ? null : `(?:^|\\s)${escRe(pre)}(\\S+?)${escRe(post)}(?:\\s|$)`;
          return first(alone(e, i), css => across(css, a.name, match, right));
        }),
      );
    }
    const idlike = vs =>
      !vs.every((v, j) => costs(tickets[j], rows[j], [number(v)])) && // its price
      vs.every(v => /\d/.test(v) && v.length <= 80 && !/\s/.test(v)) &&
      !(vs.length > 1 && vs.every((v, j) => Number(v.match(/\d+$/)?.[0]) - Number(vs[0].match(/\d+$/)?.[0]) === j && Number(vs[0].match(/\d+$/)?.[0]) < 2)); // its place in the list
    const found = first(within(0), e =>
      first([...e.attributes].filter(a => !/^(style|class|href|src|srcset|alt|title|width|height|aria-label)$/.test(a.name)), a =>
        first(alone(e, 0), css => {
          const vs = reads(css, a.name, null);
          if (!vs || !idlike(vs)) return null;
          let stem = vs[0];
          for (const v of vs) while (!v.startsWith(stem)) stem = stem.slice(0, -1);
          stem = vs.length > 1 ? stem.replace(/[0-9a-z]*$/i, '') : (vs[0].match(/^\D*[_-](?=\d)/)?.[0] ?? '');
          return { css, attr: a.name, match: stem ? `^${escRe(stem)}(.+)$` : null };
        }),
      ),
    );
    return found || (new Set(tickets.map(t => called(t.name))).size === rows.length ? fieldOfName(rows, candidates, at) : null);
  };
  const fieldOfName = (rows, candidates, at) =>
    first(ranked(candidates(rows.map((r, i) => named[i].find(n => r.contains(n))))), ([css]) =>
      rows.every((r, i) => called(at(r, css)?.innerText) === called(tickets[i].name)) ? { css, attr: null, match: null } : null,
    );

  // ---- the row: a selector whose matches that hold no other match are one of each ticket's elements, and no more
  const leaves = s => [...document.querySelectorAll(s)].filter(e => !e.querySelector(s));
  const rowsBy = s => {
    const all = leaves(s);
    const rows = chains.map(chain => all.filter(e => chain.includes(e)));
    return rows.every(r => r.length === 1) ? { rows: rows.map(r => r[0]), exact: all.length === rows.length } : null;
  };
  const levels = tickets.length > 1 ? [...chains[0]].reverse() : chains[0]; // one ticket alone: nothing bounds its row
  const tried = new Set();
  let best = null;
  let whole = 0;
  const consider = (s, rows) => {
    whole += 1;
    const got = { row: s, ...fieldsOf(rows) };
    if (!best || got.missing.length < best.missing.length) best = got;
    return got.missing.length === 0 ? got : null;
  };
  const options = ranked(levels.flatMap((e, depth) => selectors(e).map(([s, k]) => [s, k + depth / 100, e])));
  const narrowed = ([s, , e]) => {
    const holds = [...keyed[0], ...costing[0], ...named[0]].filter(x => x !== e && e.contains(x)).flatMap(x => selectors(x).filter(([, k]) => k < 3).map(([h]) => `${s}:has(${h})`));
    const boxes = [];
    for (let x = e.parentElement; x && x !== document.body; x = x.parentElement) boxes.push(...selectors(x).filter(([, k]) => k < 3).map(([b]) => `${b} ${s}`));
    return [...holds, ...boxes];
  };
  const MOST = 12; // rows whose fields are tried
  const attempt = s => {
    if (whole >= MOST || tried.has(s)) return null;
    tried.add(s);
    const got = rowsBy(s);
    return got?.exact ? consider(s, got.rows) : null;
  };
  const complete =
    first(options, ([s]) => attempt(s)) ?? first(options.filter(([s]) => rowsBy(s)), option => first(narrowed(option), attempt));
  const got = complete ?? best;
  return got ? { found: 'row', ...got } : { found: 'no_rows' };
}
