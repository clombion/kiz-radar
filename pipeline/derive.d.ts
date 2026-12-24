// pipeline/derive.js, as its test calls it: the tickets a page is known to show, and the recipe's row and fields
import type { Find } from './rows.js';

export interface Known {
  readonly name: string;
  readonly base: number; // its price, before the fee
  readonly fee: number | null;
  readonly marks: readonly string[]; // how its currency may be written, its code first
  readonly sold_out: string | boolean; // the page's words that say so, true when it says so in none
  readonly second: boolean; // whether it shows a price in a second currency
  readonly key: string | null; // its id, when an earlier read knew it
}
export type Derived =
  | { readonly found: 'not_on_page' | 'no_rows' }
  | {
      readonly found: 'row';
      readonly row: string;
      readonly missing: readonly string[];
      readonly fields: Readonly<Record<string, Find | null>>;
    };
declare const derive: (known: { readonly tickets: readonly Known[]; readonly marks: readonly string[] }) => Derived;
export default derive;
