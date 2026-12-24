// site/mode.ts, the one module that reads them.
import { sql } from '../../../../site/db.ts';

export const fresh = sql`SELECT price FROM fresh_checks`;
