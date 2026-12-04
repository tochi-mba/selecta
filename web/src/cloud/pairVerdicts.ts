import type { Request } from './accountFacts';

/** The member's Good and Bad for a pair's transitions, sent with each planning request (engine
 * audit D13), as the cloud library's planning reads them (`hosted_brain.pair_preferences`).
 *
 * `GET /api/seams?a=&b=` lists the transitions the account knows for the two songs, each with its
 * move and rating. A move rated Bad and never Good is avoided (`avoid_moves`); a move rated Good is
 * preferred (`preferred_moves`). Only catalogue song ids are sent and only moves come back: no
 * audio, nothing about the songs. Read once per pair in a while (ratings change when the member
 * rates, which forgets them here), and bounded in time: no answer is no verdicts. */

export type PairVerdicts = { avoid_moves?: string[]; preferred_moves?: string[] };

/** One read of a pair's ratings is used for this long. */
export const VERDICTS_FRESH_MS = 60_000;
/** The ratings read may take this long; a slower one plans without them. */
export const VERDICTS_WITHIN_MS = 4_000;
const KEPT = 32;

type Rated = { seams?: { move?: string | null; rating?: string | null }[] };
const BAD = new Set(['bad', 'dislike', 'down']);
const GOOD = new Set(['good', 'like', 'up']);

/** The verdicts in a list of rated transitions. */
export function verdictsOf(answer: Rated | null | undefined): PairVerdicts {
  const avoid = new Set<string>();
  const prefer = new Set<string>();
  for (const seam of answer?.seams ?? []) {
    const move = typeof seam.move === 'string' ? seam.move : '';
    const rating = String(seam.rating ?? '').toLowerCase();
    if (!move || !rating) continue;
    if (BAD.has(rating)) avoid.add(move);
    else if (GOOD.has(rating)) prefer.add(move);
  }
  const avoided = [...avoid].filter((move) => !prefer.has(move)).sort();
  const preferred = [...prefer].sort();
  return { ...(avoided.length ? { avoid_moves: avoided } : {}), ...(preferred.length ? { preferred_moves: preferred } : {}) };
}

const kept = new Map<string, { at: number; verdicts: Promise<PairVerdicts> }>();

/** A rating was given here: the next plan reads the pair's ratings again. */
export function forgetVerdicts(): void {
  kept.clear();
}

/** The member's verdicts for transitions from song `a` into song `b`. Never throws. */
export function pairVerdicts(request: Request, a: number, b: number, now = Date.now()): Promise<PairVerdicts> {
  const key = `${a}>${b}`;
  const found = kept.get(key);
  if (found && now - found.at < VERDICTS_FRESH_MS) return found.verdicts;
  const read = async (): Promise<PairVerdicts> => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const late = new Promise<null>((done) => { timer = setTimeout(() => done(null), VERDICTS_WITHIN_MS); });
      return verdictsOf(await Promise.race([request<Rated>(`/seams?a=${a}&b=${b}`), late]));
    } catch {
      return {};
    } finally {
      clearTimeout(timer);
    }
  };
  const verdicts = read();
  kept.delete(key);
  kept.set(key, { at: now, verdicts });
  while (kept.size > KEPT) kept.delete(kept.keys().next().value as string);
  return verdicts;
}
