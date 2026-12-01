/** Where the playing song stands once the mix it plays from has changed (cloud.live_merge).
 *
 * The same rule as local mode's player.ts (audiblePosition and its removed-song handling):
 * - the playing song is found in the new order by song id, at the place nearest its old index;
 * - a playing song that was removed keeps playing untouched, and the song that slid into its
 *   place comes next. With the order it was playing from (`before`), that place is just after the
 *   nearest song before it that is still in the mix, so an edit that both removes songs before it
 *   and replaces it still names the right next song. Without `before`, its old index stands.
 * Pure, so the engine, the session follow and the shell agree on one answer.
 */

export type SongKey = number | string | null | undefined;

/** The song that plays and where it stood. `detached`: it was already removed from that order,
 * and sits just before the song at `index`. */
export type PlayingPlace = { songId: SongKey; index: number; detached?: boolean };

/** `index`: the playing song's place in the new order. `detached`: it is no longer in it, so it
 * plays out and the song at `index` comes next. `next`: the place of the song that comes next,
 * which may be past the end (the mix ends after this song, as it always has). */
export type MergedPlace = { index: number; detached: boolean; next: number };

/** The place of `id` in `order` nearest `near`, or -1. */
export function nearestPlace(order: readonly SongKey[], id: SongKey, near: number): number {
  if (id === null || id === undefined) return -1;
  if (order[near] === id) return near;
  let found = -1;
  let gap = Infinity;
  for (let index = 0; index < order.length; index += 1) {
    if (order[index] !== id) continue;
    const distance = Math.abs(index - near);
    if (distance < gap) {
      gap = distance;
      found = index;
    }
  }
  return found;
}

/** Where the playing song is in `order`; null when the song that plays is not known. */
export function mergePlace(order: readonly SongKey[], playing: PlayingPlace, before?: readonly SongKey[]): MergedPlace | null {
  if (playing.songId === null || playing.songId === undefined || !Number.isFinite(playing.index)) return null;
  const found = nearestPlace(order, playing.songId, playing.index);
  if (found >= 0) return { index: found, detached: false, next: found + 1 };
  // removed: it plays out, and whatever slid into its place comes next
  let place = Math.max(0, Math.min(playing.index, order.length));
  if (before) {
    place = 0;
    for (let at = Math.min(playing.index, before.length) - 1; at >= 0; at -= 1) {
      const kept = nearestPlace(order, before[at], at);
      if (kept >= 0) {
        place = kept + 1;
        break;
      }
    }
  }
  return { index: place, detached: true, next: place };
}

/** Whether two orders are the same songs in the same order. */
export function sameOrder(one: readonly SongKey[], other: readonly SongKey[]): boolean {
  return one.length === other.length && one.every((id, index) => id === other[index]);
}
