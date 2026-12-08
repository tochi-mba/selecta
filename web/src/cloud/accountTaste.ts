import type { Request } from '../api';
import { askWithin, planningOn } from './accountFacts';

const TASTE_WITHIN_MS = 5_000;
const TASTE_TTL_MS = 60_000;

type AccountTaste = {
  taste: Record<string, number>;
  summary?: {
    tried: number;
    clean: number;
    warned: number;
    failed: number;
    liked: number;
    disliked: number;
    crowd_blends?: number;
  };
};

type RatingsAnswer = {
  taste?: Record<string, number>;
  summary?: AccountTaste['summary'];
};

let currentTaste: Record<string, number> = {};

/** Current per-account move taste factors (`move -> multiplier around 1.0`) for browser-side
 * move selection. Empty object when no ratings have been loaded yet or offline. */
export function currentMoveTaste(): Readonly<Record<string, number>> {
  return currentTaste;
}

/** Update the in-memory move taste factors (called after loading or rating a transition). */
export function setMoveTaste(taste: Record<string, number>): void {
  currentTaste = { ...taste };
}

/** Cached reader for the account's learned transition taste (`GET /api/memory/ratings`).
 * Silently returns an empty map when planning is off or the server cannot be reached. */
export function accountTasteReader(request: Request, within = TASTE_WITHIN_MS): (force?: boolean) => Promise<Record<string, number>> {
  let cached: Record<string, number> | null = null;
  let loadedAt = 0;
  return async (force = false) => {
    if (!planningOn()) return {};
    if (!force && cached && Date.now() - loadedAt < TASTE_TTL_MS) return cached;
    try {
      const answer = await askWithin<RatingsAnswer>(request, '/memory/ratings', {}, within);
      const next = answer?.taste && typeof answer.taste === 'object' ? answer.taste : {};
      cached = next;
      loadedAt = Date.now();
      setMoveTaste(next);
      return next;
    } catch {
      return cached ?? {};
    }
  };
}
