import { useEffect, useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { mergePlace, nearestPlace, sameOrder, type PlayingPlace, type SongKey } from '../engine/programmeMerge';
import { liveMergeOn } from '../devices/liveMergeFlag';

export { LIVE_MERGE_FLAG, liveMergeOn } from '../devices/liveMergeFlag';

/** cloud.live_merge in the Cloud browser player (deviceMusicPlayer.ts).
 *
 * When the mix this device plays from changes (an edit here, or a change from another device or
 * Lucy taken into this device's mix), the speaker is told the new order and merges it into what
 * plays (engine/scheduler.ts merge): the playing song keeps playing, and the right next song is
 * planned. What this device keeps by mix position (the music path and file of each song, and the
 * seams it planned) follows each song to its new place first, so the planner, the device studio
 * and the cloud studio are asked about the playing song and its new next one, never about the
 * songs that used to sit at those positions.
 */

/** A seam planned for two songs, by position (deviceMusicPlayer.ts PlayedRecord). */
type Placed = { fromIndex: number; toIndex: number; pair?: readonly [number | null, number | null] };

/** What is kept by position, moved to where each song now is; a song no longer in the mix goes. */
export function remapByIndex<T>(kept: ReadonlyMap<number, T>, before: readonly SongKey[], order: readonly SongKey[]): Map<number, T> {
  const moved = new Map<number, T>();
  for (const [index, value] of kept) {
    const at = nearestPlace(order, before[index], index);
    if (at >= 0) moved.set(at, value);
  }
  return moved;
}

/** A planned seam's positions in the new order, when its two songs still follow each other there. */
export function remapRecord<T extends Placed>(record: T, order: readonly SongKey[]): T {
  const [fromId, toId] = record.pair ?? [null, null];
  if (fromId === null || toId === null) return record;
  const from = nearestPlace(order, fromId, record.fromIndex);
  if (from < 0 || order[from + 1] !== toId) return record;
  return from === record.fromIndex ? record : { ...record, fromIndex: from, toIndex: from + 1 };
}

/** The song that comes next once `mix` is merged into what plays, or null. */
export function mergedNext<T extends { song_id: number }>(mix: readonly T[], playing: PlayingPlace | null, before?: readonly SongKey[]): T | null {
  if (!playing) return null;
  const place = mergePlace(mix.map((item) => item.song_id), playing, before);
  return place ? mix[place.next] ?? null : null;
}

/** The short note a speaker shows when a change from elsewhere was merged into what plays. */
export function mixUpdatedWords(next: { artist?: string | null; title?: string | null } | null): string {
  const named = next ? [next.artist, next.title].filter((part) => !!part && String(part).trim()).join(' - ') : '';
  return named ? `Mix updated. Next: ${named}` : 'Mix updated.';
}

/** The speaker side of a merge; null before this device has a speaker. */
type Merging = { merge(order: readonly SongKey[], before?: readonly SongKey[]): unknown } | null;

/** Each change of the mix's order is merged into what plays here (cloud.live_merge). Declared
 * before the studio and cloud seam effects, so they follow the merged position. */
export function useLiveMerge<R extends Placed>({ mix, speaker, held, sources, setSeams, cloud }: {
  mix: readonly { song_id: number }[];
  speaker: Merging;
  /** The cloud studio (cloudSeams.ts), told its seams by position are stale until it follows again. */
  cloud?: { mixChanged(): void };
  /** Kept by position: the file each position plays from, and its music path. */
  held: MutableRefObject<Map<number, unknown>>;
  sources: MutableRefObject<Map<number, unknown>>;
  setSeams: Dispatch<SetStateAction<R[]>>;
}): void {
  const last = useRef<readonly number[] | null>(null);
  useEffect(() => {
    const order = mix.map((item) => item.song_id);
    const before = last.current;
    last.current = order;
    if (!before || sameOrder(before, order) || !liveMergeOn()) return;
    for (const kept of [held.current, sources.current]) {
      const moved = remapByIndex(kept, before, order);
      kept.clear();
      moved.forEach((value, index) => kept.set(index, value));
    }
    setSeams((kept) => kept.map((record) => remapRecord(record, order)));
    cloud?.mixChanged();
    speaker?.merge(order, before);
  }, [mix, speaker, held, sources, setSeams, cloud]);
}
