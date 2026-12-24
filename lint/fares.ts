// What a search of flight prices found is read by site/mode.ts, which knows whether the site shows it and how old it may
// be: a query of the fares anywhere else could show a price in the design without them, or a stale one.
import { textRule } from './texts.ts';

export const fares = textRule(
  'fares',
  'Flight prices are read by site/mode.ts alone: ask its mode() or byMode for them.',
  /\b(?:fare|fresh)_checks\b|\bprices_until\b/u,
);
