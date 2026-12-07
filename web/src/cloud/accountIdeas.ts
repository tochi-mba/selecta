import type { Request } from '../api';
import { ApiError, jsonInit, type VibeCard } from '../api';
import { warnFailed } from '../errors';
import { accountMeasured, answerWithin, askWithin, planningOn } from './accountFacts';
import { ORDER_NEEDS, ORDER_WITHIN_MS, orderBody, planReplaced, type OrderChoices } from './accountOrder';
import { rememberFeel } from './mixFeel';

type PlayableLike = { id: number; title: string; playable: boolean; never?: boolean };

export type IdeasPlanner = {
  /** The account's cards for these songs; none when planning is off or can't be had. */
  cards: (songs: readonly PlayableLike[], language?: string) => Promise<VibeCard[]>;
  /** A mix of the idea `key` from these songs: its order and the idea's name, or null when unmeasured/off. */
  order: (key: string, songs: readonly PlayableLike[], choices: OrderChoices, count: number) => Promise<{ ids: number[]; name: string } | null>;
};

/** The most song ids named explicitly before letting the server scan the full workspace catalogue. */
const IDEAS_MOST = 5_000;

/** The songs an idea is planned over: playable here, measured in the account, keeping pinned start/end. */
export function ideaSongs(
  songs: readonly PlayableLike[],
  measured: ReadonlyMap<number, unknown>,
  keep: readonly (number | null | undefined)[] = [],
): number[] {
  const pinned = new Set(keep.filter((id): id is number => id !== null && id !== undefined));
  const eligible = songs.filter(
    (song) => song.playable && measured.has(song.id) && (!song.never || pinned.has(song.id)),
  );
  const pinnedFirst = eligible.filter((song) => pinned.has(song.id)).map((song) => song.id);
  const rest = eligible
    .filter((song) => !pinned.has(song.id))
    .sort((one, other) => one.id - other.id)
    .map((song) => song.id);
  return [...pinnedFirst, ...rest].slice(0, IDEAS_MOST);
}

const LANGUAGES = new Set(['balanced', 'seamless', 'punchy', 'wordplay']);

export function accountIdeas(request: Request, workspaceId: string, within = ORDER_WITHIN_MS): IdeasPlanner {
  const post = <T,>(path: string, body: unknown, left: number) => askWithin<T>(request, path, jsonInit('POST', body), left);
  const sample = async (songs: readonly PlayableLike[], started: number, keep: readonly (number | null | undefined)[] = []) => {
    const measured = await answerWithin(accountMeasured(request, workspaceId), within);
    const totalEligible = songs.filter((song) => song.playable && !song.never && measured.has(song.id)).length;
    const ids = ideaSongs(songs, measured, keep);
    return { ids, totalEligible, left: within - (Date.now() - started) };
  };
  return {
    cards: async (songs, language) => {
      if (!planningOn()) return [];
      try {
        const { ids, totalEligible, left } = await sample(songs, Date.now());
        if (ids.length < ORDER_NEEDS || left <= 0) return [];
        const payload = totalEligible > IDEAS_MOST
          ? { ...(language && LANGUAGES.has(language) ? { language } : {}) }
          : { songs: ids, ...(language && LANGUAGES.has(language) ? { language } : {}) };
        const answer = await post<{ ideas?: VibeCard[] }>('/planning/ideas', payload, left);
        // the browser's own "pick" card stands for a run through every song here
        return (answer?.ideas ?? []).filter((card) => card && typeof card.key === 'string' && card.key !== 'pick');
      } catch (error) {
        warnFailed('mix ideas', error);
        return [];
      }
    },
    order: async (key, songs, choices, count) => {
      if (!planningOn()) return null;
      let sampled: { ids: number[]; totalEligible: number; left: number };
      try {
        sampled = await sample(songs, Date.now(), [choices.start, choices.end]);
      } catch (error) {
        warnFailed('reading the measured songs for an idea', error);
        return null;
      }
      if (sampled.ids.length < ORDER_NEEDS) return null;
      if (sampled.left <= 0) {
        throw new ApiError('Planning timed out before the mix could be built. Try again.', 504, 'planning_timeout', 'device-music:mix');
      }
      const base = orderBody(sampled.ids, { ...choices, count });
      if (sampled.totalEligible > IDEAS_MOST) {
        delete base.songs;
        if (choices.start !== null) base.start = choices.start;
        if (choices.end !== null) base.end = choices.end;
      }
      const body = { ...base, idea: key, count: Math.max(2, Math.min(count, 100)) };
      try {
        const answer = await post<{ order?: number[]; name?: string }>('/planning/order', body, sampled.left);
        if (!Array.isArray(answer?.order) || answer.order.length < 2) return null;
        rememberFeel(workspaceId, answer.order, choices.steering.mix_language);
        return { ids: answer.order, name: typeof answer.name === 'string' && answer.name ? answer.name : key };
      } catch (error) {
        const code = (error as { code?: string })?.code;
        if (code === 'too_few_measured') return null;
        if (code === 'plan_replaced') throw planReplaced();
        throw new ApiError(
          'SelectaDJ could not plan this mix right now. Your current mix was kept - try again.',
          (error as { status?: number })?.status || 503,
          code || 'planning_failed',
          'device-music:mix',
        );
      }
    },
  };
}
