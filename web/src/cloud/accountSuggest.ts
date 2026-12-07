import type { Request } from '../api';
import type { Suggestion } from '../api';
import { warnFailed } from '../errors';
import { askWithin, planningOn } from './accountFacts';

const SUGGEST_WITHIN_MS = 8_000;

type SuggestQuery = {
  before: number | null;
  after: number | null;
  inMix: readonly number[];
  songs: readonly number[];
  mixName: string;
  q: string;
  limit: number;
};

export type AccountSuggester = (query: SuggestQuery) => Promise<Suggestion[] | null>;

type SuggestAnswer = { songs?: Suggestion[] };

/** Ask the Cloud planning brain (`POST /api/planning/suggest`) to rank candidate songs for a slot
 * in a mix (both incoming `before -> X` and outgoing `X -> after` transitions). Returns null when
 * planning is off, no songs are available, or the server cannot answer in time. */
export function accountSuggester(request: Request, within = SUGGEST_WITHIN_MS): AccountSuggester {
  return async (query) => {
    if (!planningOn() || query.songs.length === 0) return null;
    try {
      const body: Record<string, unknown> = {
        before: query.before,
        after: query.after,
        in_mix: [...query.inMix],
        songs: [...query.songs],
        mix_name: query.mixName,
        q: query.q,
        limit: query.limit,
      };
      const answer = await askWithin<SuggestAnswer>(request, '/planning/suggest', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      }, within);
      return Array.isArray(answer?.songs) ? answer.songs : null;
    } catch (error) {
      warnFailed('song suggestions', error);
      return null;
    }
  };
}
