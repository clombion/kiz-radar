// Which design the site is drawn in: with flight prices, or without. Flight prices are off (pipeline/site.toml: the
// build publishes no fare), so there is one. What differs by design is a table with a row for each (byMode), so that a
// design added has every such table to fill.
export type Mode = { readonly kind: 'without' };
const mode = (): Mode => ({ kind: 'without' });
// the row of a table for the design the site is drawn in
export const byMode = <const T>(table: Readonly<Record<Mode['kind'], T>>): T => table[mode().kind];
