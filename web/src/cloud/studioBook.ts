/** How much clip audio the device studio holds in memory (engine audit D9).
 *
 * Every clip the studio made in a visit was kept with its audio for the Seam Inspector, sixteen of
 * them: about 180 MB of float audio on a phone. Clips are on the device already (clipStore.ts), so
 * memory needs only the ones about to play. Now all clip audio in memory (the seams in hand and the
 * inspector's book) is bounded by bytes: CLIP_MEMORY_BYTES, or PHONE_CLIP_MEMORY_BYTES on a phone
 * or a device with little memory. Over the bound, audio goes in this order:
 * 1. clips whose seam has played or is no longer coming (oldest first): the inspector keeps their
 *    checks and story, without a preview;
 * 2. clips made for a waiting request or the inspector, then the seam after next;
 * never the next seam's clip, which is what plays soonest. A seam in hand whose audio went is made
 * again when it is asked for: from the clip kept on the device when there is one, so no render.
 * Pure: the studio hands in what it holds. */

import type { MadeSeam } from '../dsp/render/seamMaker';

/** All clip audio in memory, on a computer: about six 30 s stereo clips. */
export const CLIP_MEMORY_BYTES = 64 * 1024 * 1024;
/** ...and on a phone or a device reporting 4 GB of memory or less: about three. */
export const PHONE_CLIP_MEMORY_BYTES = 32 * 1024 * 1024;

type NavigatorLike = { deviceMemory?: number; userAgent?: string; userAgentData?: { mobile?: boolean } };

/** Whether this looks like a phone or a small device, by what the browser says of itself. */
export function phoneLike(nav: NavigatorLike | undefined = typeof navigator !== 'undefined' ? (navigator as unknown as NavigatorLike) : undefined): boolean {
  if (!nav) return false;
  if (nav.userAgentData?.mobile === true) return true;
  if (typeof nav.deviceMemory === 'number' && nav.deviceMemory > 0 && nav.deviceMemory <= 4) return true;
  return /Mobi|Android|iPhone|iPod/i.test(nav.userAgent ?? '');
}

/** The byte bound for clip audio on this device. */
export function clipMemoryBudget(nav?: NavigatorLike): number {
  return phoneLike(nav) ? PHONE_CLIP_MEMORY_BYTES : CLIP_MEMORY_BYTES;
}

/** The bytes of one clip's audio in memory. */
export function clipBytes(made: Pick<MadeSeam, 'rendered'> | null | undefined): number {
  return made?.rendered.channels.reduce((total, channel) => total + channel.byteLength, 0) ?? 0;
}

/** A made seam without its audio, for the inspector's book. */
export function withoutAudio(made: MadeSeam): MadeSeam {
  return { ...made, rendered: { ...made.rendered, channels: [] } };
}

/** One holder of clip audio: `rank` 0 goes first (played, not coming), higher goes later, and
 * `Infinity` never (the next seam). `age` orders equal ranks, oldest (smallest) first. */
export type Holding = { id: string; made: MadeSeam; rank: number; age: number };

/** Which holders lose their audio so the distinct clips left fit `budget`. A clip held twice (the
 * book and a seam in hand share one) is counted once and goes only when every holder of it goes. */
export function overBudget(holdings: readonly Holding[], budget: number): string[] {
  const owners = new Map<Float32Array, number>();
  let total = 0;
  for (const one of holdings) {
    const first = one.made.rendered.channels[0];
    if (!first) continue;
    const seen = owners.get(first) ?? 0;
    if (!seen) total += clipBytes(one.made);
    owners.set(first, seen + 1);
  }
  const dropped: string[] = [];
  const order = [...holdings].filter((one) => one.made.rendered.channels.length && Number.isFinite(one.rank))
    .sort((one, two) => one.rank - two.rank || one.age - two.age);
  for (const one of order) {
    if (total <= budget) break;
    dropped.push(one.id);
    const first = one.made.rendered.channels[0];
    const left = (owners.get(first) ?? 1) - 1;
    owners.set(first, left);
    if (left === 0) total -= clipBytes(one.made);
  }
  return dropped;
}
