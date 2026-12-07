// T-20261124-ea27: a guest saw "Accepted" for about 15 seconds after the host pressed Add to
// mix. The page read the room every five seconds, so the host's browser putting the song in the
// mix and the next read could be a whole poll apart. While one of this guest's requests has just
// been accepted (it is about to go into the mix), the page reads every QUICK_MS instead, for at
// most QUICK_FOR_MS from when it was first seen accepted, then settles back to the usual pace.
// Two reads every three seconds, with the pulse, stays well inside the room's read limit.

export const QUICK_MS = 1500;
export const QUICK_FOR_MS = 90_000;

type Mine = { request_id: string; status: string };

/** Whether the next read should come quickly. `since` remembers when each request was first
 * seen accepted, and forgets requests that are no longer accepted. */
export function quickPoll(mine: readonly Mine[] | undefined, now: number, since: Map<string, number>): boolean {
  const accepted = new Set((mine ?? []).filter((item) => item.status === 'accepted').map((item) => item.request_id));
  for (const id of [...since.keys()]) if (!accepted.has(id)) since.delete(id);
  let quick = false;
  for (const id of accepted) {
    if (!since.has(id)) since.set(id, now);
    if (now - (since.get(id) ?? now) < QUICK_FOR_MS) quick = true;
  }
  return quick;
}
