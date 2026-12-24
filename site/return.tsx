// The links to the page that compares two festivals, and the way back from it: where on the festival list the visitor
// left, kept in the list's own history entry, and on the comparing page's entry that it was reached from a page of the
// site, so its Back steps back. Both are read from the entry, so a reload and the browser's back button keep them.
import type { JSX } from 'kiz-jsx/jsx-runtime';
import { compareHref, go, type Params } from './routes.ts';

// The place left on the list: the weekend, by its Friday, whose line or card was used, or the top of a list with no
// weekends (LIST).
export const LIST = 'list';
const ofEntry = (key: 'left' | 'reached'): unknown => {
  const state: unknown = history.state;
  return typeof state === 'object' && state !== null ? Reflect.get(state, key) : undefined;
};
const keep = (state: Readonly<Record<string, unknown>> | null): void => history.replaceState(state, '');
export const placeLeft = (): string | null => {
  const left = ofEntry('left');
  return typeof left === 'string' ? left : null;
};
// the place left no longer that of the list, whose choices have changed
export const forgetPlace = (): void => {
  if (placeLeft() !== null) keep(null);
};
export const reachedHere = (): boolean => ofEntry('reached') === true;

// A link to the comparing page, which a new tab opens as any link; left is the place to come back to.
export const compareLink = (
  to: Params,
  words: string,
  {
    label,
    left = null,
    button = false,
  }: { readonly label?: string; readonly left?: string | null; readonly button?: boolean } = {},
): JSX.Element => {
  const href = compareHref(to);
  return (
    <a
      href={href}
      class={button ? 'compare-btn' : undefined}
      aria-label={label}
      onClick={(ev) => {
        if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
        ev.preventDefault();
        if (left !== null) keep({ left });
        go(href);
        keep({ reached: true });
      }}
    >
      {words}
    </a>
  );
};
