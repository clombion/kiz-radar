// Loads the site summary (small, so the page can show itself straight away), and alongside it sql.js and the
// database, and exposes the query helpers: each reads its rows by a shape (rows.ts). The two data files come from one
// build: both are asked again of the server each visit, and a database of another build than the summary's (a
// publish between the two requests) is refused.

import type { BindParams, Database, QueryExecResult } from 'sql.js';
import { today } from './days.ts';
import { int, list, nullable, pair, record, text } from './json.ts';
import { get } from './net.ts';
import { read, type RowOf, type Shape, str } from './rows.ts';
import { SCHEMA } from './schema.ts';

const SQLJS = new URL(/* @vite-ignore */ '../vendor/', import.meta.url); // sql-wasm.wasm, beside the script index.html loads
const DATA = new URL(/* @vite-ignore */ '../data/', import.meta.url);

// site.json, written by the same build as kiz.sqlite: home airport, destinations, the price steps of a full pass, and
// of a pass and its flight, in each currency the site shows (pipeline/site.toml), the last day the site shows flight
// prices (null: none), dates covered, build time
const PLACE = record({ code: text, name: text });
const STEPS = record({ cheap: int, fair: int });
const BY_CURRENCY = record({ NOK: STEPS, EUR: STEPS, USD: STEPS });
const SUMMARY = record({
  home: record({ code: text, city: text, city_key: text }), // the home airport, and the city it is in (cities)
  destinations: list(PLACE),
  pass_steps: BY_CURRENCY,
  trip_steps: BY_CURRENCY,
  prices_until: nullable(text),
  events_range: pair(text),
  built_at: text,
});
type Summary = ReturnType<typeof SUMMARY>;
export const summaryOf = (v: unknown): Summary => SUMMARY(v, 'data/site.json');

let db: Database | undefined;
let openCopy: (() => Database) | undefined; // another database from the same file, for the SQL page
let copy: Database | undefined;
let summary: Summary | undefined;

export async function loadSite(): Promise<void> {
  summary = summaryOf(await (await get(new URL('site.json', DATA), { revalidate: true })).json());
}
export const site = (): Summary => {
  if (summary === undefined) throw new Error('site.json is not loaded yet');
  return summary;
};

// a library index.html loads as a script, which a failed load leaves undefined: said by the file that did not load
export function needs(name: string, file: string): void {
  if (!Reflect.has(globalThis, name)) throw new Error(`${file} did not load`);
}

// The site is mid-update for this browser: its files came from two builds (site.json and the database, or the scripts
// and the database). GitHub Pages' cache holds each file up to ten minutes, so they can disagree for that long after a
// publish, whatever a reload asks for; updating.tsx says so and loads the page again.
export class SiteUpdating extends Error {}
// the database is of the tables these scripts read, or they are cached from before it changed (or after)
export function sameSchema(found: unknown): void {
  if (found !== SCHEMA) throw new SiteUpdating('the scripts and the database are of two builds');
}

// The visitor's day, the one the site reads where a festival stands by (the database's today): set as the database
// loads, and again once the visitor's own day has moved on (a page left open past midnight), as each view shows.
let day = '';
export function freshDay(): string {
  const now = today();
  if (db !== undefined && now !== day) {
    db.run('UPDATE today SET day = ?', [now]);
    day = now;
  }
  return now;
}

// the database, once it and the summary are in (siteLoaded)
export async function load(siteLoaded: Promise<void>): Promise<Database> {
  needs('initSqlJs', 'vendor/sql-wasm.js');
  // its WebAssembly asked through get(), with its deadline, rather than by sql.js, which would wait on it for ever
  const engine = async () =>
    initSqlJs({ wasmBinary: await (await get(new URL('sql-wasm.wasm', SQLJS))).arrayBuffer() });
  const data = async () => (await get(new URL('kiz.sqlite', DATA), { revalidate: true })).arrayBuffer();
  const [SQL, dbBuf] = await Promise.all([engine(), data()]);
  const bytes = new Uint8Array(dbBuf);
  // the festivals as seen from the visitor's own day (event_rows)
  const open = (): Database => {
    const d = new SQL.Database(bytes);
    d.run('UPDATE today SET day = ?', [today()]);
    return d;
  };
  const opening = open();
  await siteLoaded;
  const [built] = opening.exec("SELECT value FROM meta WHERE key = 'built_at'")[0]?.values[0] ?? [];
  if (built !== site().built_at) throw new SiteUpdating('site.json and the database are of two builds');
  const [schema] = opening.exec("SELECT value FROM meta WHERE key = 'schema'")[0]?.values[0] ?? [];
  sameSchema(schema);
  db = opening;
  day = today();
  openCopy = open;
  return db;
}

const opened = (): Database => {
  if (!db) throw new Error('the database is not loaded yet');
  return db;
};

// SQL written in the code. A query is one, joined only from others (sql`… ${other} …`, Sql.joined), so a value from
// outside is never part of its text: it is bound to a ? instead.
export class Sql {
  readonly #text: string;
  private constructor(query: string) {
    this.#text = query;
  }
  static of(parts: TemplateStringsArray, ...between: readonly Sql[]): Sql {
    return new Sql(String.raw({ raw: parts.raw }, ...between.map((s) => s.#text)));
  }
  static joined(parts: readonly Sql[], by: Sql): Sql {
    return new Sql(parts.map((s) => s.#text).join(by.#text));
  }
  get text(): string {
    return this.#text;
  }
}
export const sql = (parts: TemplateStringsArray, ...between: readonly Sql[]): Sql => Sql.of(parts, ...between);

// the query's rows, each read by the shape (rows.ts)
export function q<S extends Shape>(shape: S, query: Sql, params: BindParams = []): readonly RowOf<S>[] {
  const st = opened().prepare(query.text);
  st.bind(params);
  const rows: RowOf<S>[] = [];
  while (st.step()) rows.push(read(shape, st.getAsObject()));
  st.free();
  return rows;
}

export const one = <S extends Shape>(shape: S, query: Sql, params?: BindParams): RowOf<S> | undefined =>
  q(shape, query, params)[0];

// a query someone types (the SQL page): its columns and values as they are. It runs on a copy of the database, opened
// on the first one, so what it changes (a DELETE, say) changes nothing the other pages read.
export function exec(typed: string): QueryExecResult[] {
  if (!openCopy) throw new Error('the database is not loaded yet');
  copy ??= openCopy();
  return copy.exec(typed);
}

// the day the database reads where a festival stands by (its today, event_rows): the visitor's, set as it loads, or
// the one a test sets; a view that also counts days itself reads this one, so both say the same day
export function dbDay(): string {
  const set: string | undefined = one({ day: str }, sql`SELECT day FROM today`)?.day;
  return set ?? today();
}
