/** How much clip audio the device studio holds in memory (engine audit D9).
 *
 * Every clip the studio made in a visit was kept with its audio for the Seam Inspector, sixteen of
 * them: about 180 MB of float audio on a phone. Clips are on the device already (clipStore.ts), so
 * memory needs only the ones about to play. Now all clip audio in memory (the seams in hand and the
 * inspector's book) is bounded by bytes: CLIP_MEMORY_BYTES, or PHONE_CLIP_MEMORY_BYTES on a device
 * with little memory or one that does not say, judged only from the memory the browser measures,
 * never from who the browser is. Over the bound, audio goes in this order:
 * 1. clips whose seam has played or is no longer coming (oldest first): the inspector keeps their
 *    checks and story, without a preview;
 * 2. clips made for a waiting request or the inspector, then the seam after next;
 * never the next seam's clip, which is what plays soonest. A seam in hand whose audio went is made
 * again when it is asked for: from the clip kept on the device when there is one, so no render.
 * Pure: the studio hands in what it holds. */

import type { MadeSeam } from '../dsp/render/seamMaker';

/** All clip audio in memory, on a device known to have room: about six 30 s stereo clips. */
export const CLIP_MEMORY_BYTES = 64 * 1024 * 1024;
/** ...and on a device with little memory, or one that does not say: about three. */
export const PHONE_CLIP_MEMORY_BYTES = 32 * 1024 * 1024;
/** A device reporting this much memory or less is small (`navigator.deviceMemory`, in GB). */
const SMALL_DEVICE_GB = 4;
/** A page whose script heap may grow to this or less is on a small device (`performance.memory`). */
const SMALL_HEAP_BYTES = 1.5 * 1024 * 1024 * 1024;

/** What the browser measures of its own memory, where it says: `navigator.deviceMemory` and
 * Chromium's `performance.memory.jsHeapSizeLimit`. Never who the browser is. */
export type MemorySignals = { deviceMemory?: number; heapLimit?: number };

function measuredSignals(): MemorySignals {
  const nav = typeof navigator !== 'undefined' ? (navigator as unknown as { deviceMemory?: number }) : undefined;
  const heap = typeof performance !== 'undefined' ? (performance as unknown as { memory?: { jsHeapSizeLimit?: number } }).memory : undefined;
  return { deviceMemory: nav?.deviceMemory, heapLimit: heap?.jsHeapSizeLimit };
}

/** Whether this device has little memory for clips, by what it measures of itself: its reported
 * memory where it says, else how far its script heap may grow, else (nothing known) small, so the
 * bound errs on the side of keeping a phone's tab alive. */
export function smallMemory(signals: MemorySignals = measuredSignals()): boolean {
  if (typeof signals.deviceMemory === 'number' && signals.deviceMemory > 0) return signals.deviceMemory <= SMALL_DEVICE_GB;
  if (typeof signals.heapLimit === 'number' && signals.heapLimit > 0) return signals.heapLimit <= SMALL_HEAP_BYTES;
  return true;
}

/** The byte bound for clip audio on this device. */
export function clipMemoryBudget(signals?: MemorySignals): number {
  return smallMemory(signals) ? PHONE_CLIP_MEMORY_BYTES : CLIP_MEMORY_BYTES;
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
