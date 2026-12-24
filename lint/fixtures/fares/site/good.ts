// The intended way: the design's fares, from site/mode.ts; and a state's point, which is no table.
import { byMode } from '../../../../site/mode.ts';

export const read = byMode({ without: () => false, with: () => true });
export const point = 'fare_standing';
