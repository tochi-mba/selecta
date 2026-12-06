/** One stem worker for the page (ADR-0459 Tier 3). The player's prefetcher (prefetch.ts) and the
 * device studio's named windows (named.ts) take turns in it, one split at a time: a phone never
 * holds two copies of the model, and the worker never runs two splits at once on one session.
 * The worker starts with the first split, so a page that never splits never runs one. */

import { abortError, spawnStemsWorker, workerSeparator, type StemSeparator } from '../workers/stemsSpawn';

let held: { sha256: string; worker: Worker; separate: StemSeparator } | null = null;
let turn: Promise<unknown> = Promise.resolve();

/** The page's splitter for the model with this fingerprint. A caller that stops waiting gives up
 * its turn; a split already running is cancelled through its own signal (stemsSpawn.ts). */
export function pageSeparator(sha256: string, spawn: () => Worker = spawnStemsWorker): StemSeparator {
  return (channels, options) => {
    const signal = options?.signal;
    const run = turn.then(() => {
      if (signal?.aborted) throw abortError();
      if (!held || held.sha256 !== sha256) {
        held?.worker.terminate();
        const worker = spawn();
        held = { sha256, worker, separate: workerSeparator(worker, { sha256 }) };
      }
      return held.separate(channels, options);
    });
    turn = run.catch(() => undefined); // the turn only orders splits; this caller gets run and its failure
    if (!signal) return run;
    return Promise.race([
      run,
      new Promise<never>((_, reject) => {
        if (signal.aborted) reject(abortError());
        else signal.addEventListener('abort', () => reject(abortError()), { once: true });
      }),
    ]);
  };
}

/** Ends the page's stem worker (tests, and a page that turns stems off). */
export function endPageSeparator(): void {
  held?.worker.terminate();
  held = null;
  turn = Promise.resolve();
}
