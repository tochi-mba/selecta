import type { MixItem } from '../api';

/** Keep the playing *occurrence*, not the first matching recording ID.
 * An artist can deliberately repeat the same track later in a set. If the
 * sequence changes while playing, prefer the nearest remaining occurrence
 * instead of jumping to the first copy of that track.
 */
export function audiblePosition(mix: Pick<MixItem, 'song_id'>[], songId: number, previous: number): number {
  if (mix[previous]?.song_id === songId) return previous;
  let nearest = -1;
  let gap = Infinity;
  for (let index = 0; index < mix.length; index += 1) {
    if (mix[index].song_id !== songId) continue;
    const distance = Math.abs(index - previous);
    if (distance < gap) {
      gap = distance;
      nearest = index;
    }
  }
  return nearest;
}
