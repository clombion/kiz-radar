// What house/fares refuses: the tables of flight prices named in a string or a template's text, outside site/mode.ts.
import { sql } from '../../../../site/db.ts';

export const all = 'SELECT * FROM fare_checks'; // refused
export const fresh = sql`SELECT price FROM fresh_checks`; // refused
export const until = `SELECT day FROM prices_until`; // refused
