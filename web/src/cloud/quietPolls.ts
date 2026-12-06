import { useSyncExternalStore } from 'react';
import { flagListed, onFlagsChange } from '../flags';

/** Quieter reads while the Cloud event stream is live (T-20261130-8c24, flag `cloud.quiet_polls`).
 *
 * The server says on the stream when room requests (`requests.room`) and device holdings
 * (`devices.holdings`, `devices.default_speaker`) change, and the shell reads them again then.
 * While the stream is live those lists, and the member's own Requests list, are otherwise read on
 * a slow look, and at once when the tab is looked at again (useVisiblePoll). With the stream down
 * or the flag off, each keeps its old pace. The playback session's poll is not one of them: its
 * lease and device presence rules are its own. */

let live = false;
const listeners = new Set<() => void>();

/** The Cloud event stream says whether it is live (cloud/events.ts). */
export function setStreamLive(next: boolean): void {
  if (next === live) return;
  live = next;
  for (const listener of Array.from(listeners)) listener();
}

/** Lists the stream announces are read on its events and a slow look. */
export const quietPolls = (): boolean => live && flagListed('cloud.quiet_polls');

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const off = onFlagsChange(listener);
  return () => { listeners.delete(listener); off(); };
}

export function useQuietPolls(): boolean {
  return useSyncExternalStore(subscribe, quietPolls, () => false);
}

/** The member's own requests: every 30 s instead of 4. */
export const QUIET_REQUESTS_MS = 30_000;
/** A room's accepted requests and device holdings: every minute instead of 6 and 15 s. */
export const QUIET_ROOM_REQUESTS_MS = 60_000;
export const QUIET_HOLDINGS_MS = 60_000;
