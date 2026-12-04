/** When the device studio may try a seam again after it failed (engine audit D2).
 *
 * A seam the studio could not make (no clip: the planner had no answer, a song could not be read,
 * the render ran out of time or its worker stopped) used to stay in hand for as long as the seam
 * was wanted, answering every ask with the same failure, and a clip that failed its checks was kept
 * on the device and played again on every later visit. Now:
 * - a failure is tried again after a bounded backoff (15 s, then 1 min), at most MAX_TRIES makings
 *   per seam in a visit, so a passing hiccup does not cost the transition and a lasting one does
 *   not keep the device busy;
 * - a new planner answer (another fingerprint) or another renderer is a new version: it clears the
 *   failures, and the seam gets its tries again;
 * - only a clip that passed its checks, or a near miss, is kept on the device (`keepable`); a clip
 *   that failed is played for the seam in hand when it is the best there is, and never again.
 * Pure: the studio owns the timers and the clock. */

import type { MadeSeam, NoSeam } from '../dsp/render/seamMaker';

/** How long after each failed making the seam may be made again. */
export const RETRY_BACKOFF_MS: readonly number[] = [15_000, 60_000];
/** At most this many makings of one seam in a visit, the first included. */
export const MAX_TRIES = 3;

/** A failed seam: how often it was made, when it may be made again (null: not in this visit),
 * and the version (planner fingerprint and renderer) it failed at. */
export type Failure = { tries: number; retryAt: number | null; version: string };

/** Whether an outcome is a failure the studio tries again: no clip, unless it was simply no
 * longer wanted. A clip that failed its checks is not made again in the visit (the same songs and
 * answer render the same clip), but it is never kept on the device either (`keepable`). */
export function retryable(outcome: MadeSeam | NoSeam | null, abandoned: boolean): boolean {
  return !!outcome && !abandoned && outcome.status === 'none' && outcome.reason !== 'it was no longer wanted';
}

/** Whether a clip may be kept on the device and served again: it passed, or it was a near miss. */
export function keepable(made: Pick<MadeSeam, 'passed' | 'nearMiss'>): boolean {
  return made.passed || made.nearMiss;
}

/** The failure after one more failed making at `now`. A new version (another planner answer's
 * fingerprint; "" when no answer came) starts the count again; a failure with no answer at all
 * keeps counting, so a planner that never answers is asked at most MAX_TRIES times. */
export function nextFailure(before: Failure | undefined, version: string, now: number): Failure {
  const changed = !!before && !!before.version && !!version && before.version !== version;
  const tries = before && !changed ? before.tries + 1 : 1;
  const wait = tries < MAX_TRIES ? RETRY_BACKOFF_MS[Math.min(tries, RETRY_BACKOFF_MS.length) - 1] : null;
  return { tries, retryAt: wait === null ? null : now + wait, version: version || before?.version || '' };
}

/** Whether a seam that failed may be made again now. */
export function mayRetry(failure: Failure | undefined, now: number): boolean {
  return !failure || (failure.retryAt !== null && now >= failure.retryAt);
}
