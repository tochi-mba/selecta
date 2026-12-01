import { ApiError, type Status } from '../api';
import { accountMeasured, answerWithin, askWithin, planningOn, type Request } from './accountFacts';
import { rememberFeel } from './mixFeel';
import { noteSeamScores } from '../views/firstListen';

/** The planner's own least (`planner_core.vibes.MIN_SONGS`); fewer measured songs cannot run the server planner. */
export const ORDER_NEEDS = 6;
/** Legacy single-request array cap; the server handles larger libraries musically (`planning_routes._best_suited`). */
export const ORDER_MOST = 60;
/** Planning budget aligned with the UI build timeout so cold metadata reads don't abort planning. */
export const ORDER_WITHIN_MS = 45_000;

const LANGUAGES = new Set(['balanced', 'seamless', 'punchy', 'wordplay']);
const STEMS = new Set(['never', 'sometimes', 'often']);

/** `never`: songs set to Never play, which the planner leaves out; one chosen as the start or
 * ending keeps its place. `loved`: soft Rooms preference weights. */
export type OrderChoices = {
  start: number | null;
  end: number | null;
  steering: Status['steering'];
  never?: ReadonlySet<number>;
  loved?: ReadonlyMap<number, number>;
  count?: number;
};
/** The order for `ids`, or null when planning is off / too few songs are measured. */
export type OrderPlanner = (ids: readonly number[], choices: OrderChoices) => Promise<number[] | null>;

type OrderAnswer = { order: number[]; steps?: { from: number; to: number; score?: number }[]; not_measured?: number[]; never_play?: number[] };

/** The request body: the measured songs and the choices the planner understands. */
export function orderBody(measured: readonly number[], choices: OrderChoices): Record<string, unknown> {
  const { steering } = choices;
  const requested = choices.count !== undefined ? Math.max(2, Math.min(choices.count, 100)) : measured.length;
  const body: Record<string, unknown> = { songs: measured, idea: 'pick', count: requested };
  if (choices.start !== null && measured.includes(choices.start)) body.start = choices.start;
  if (choices.end !== null && measured.includes(choices.end)) body.end = choices.end;
  if (LANGUAGES.has(steering.mix_language)) body.language = steering.mix_language;
  if (STEMS.has(steering.stems)) body.stems = steering.stems;
  const arc = steering.energy_arc;
  if (arc && arc.length >= 2 && arc.length <= 16 && arc.every((point) => Number.isFinite(point) && point >= 0 && point <= 100)) body.energy_arc = arc;
  if (choices.loved && choices.loved.size > 0) {
    const allowed = new Set(measured);
    const loved: Record<number, number> = {};
    for (const [id, rooms] of choices.loved) {
      if (allowed.has(id) && rooms > 0) loved[id] = rooms;
    }
    if (Object.keys(loved).length > 0) body.loved = loved;
  }
  return body;
}

/** The final order: the chosen first song, the planned run, any remaining songs if needed,
 * then the chosen ending. */
export function mergeOrder(ids: readonly number[], planned: readonly number[], choices: Pick<OrderChoices, 'start' | 'end' | 'count'>): number[] {
  const wanted = new Set(ids);
  const first = choices.start !== null && wanted.has(choices.start) ? choices.start : null;
  const last = choices.end !== null && wanted.has(choices.end) && choices.end !== first ? choices.end : null;
  const placed = new Set<number>([first, last].filter((id): id is number => id !== null));
  const run: number[] = [];
  for (const id of planned) {
    if (!wanted.has(id) || placed.has(id)) continue;
    placed.add(id);
    run.push(id);
  }
  if (choices.count !== undefined) {
    const cap = Math.max(2, choices.count) - (first === null ? 0 : 1) - (last === null ? 0 : 1);
    return [...(first === null ? [] : [first]), ...run.slice(0, Math.max(0, cap)), ...(last === null ? [] : [last])];
  }
  const rest = ids.filter((id) => !placed.has(id));
  return [...(first === null ? [] : [first]), ...run, ...rest, ...(last === null ? [] : [last])];
}

/** The Cloud API plans one mix at a time per account (`cloud_brain/plan_runs.py`): a newer press,
 * here or on another device, replaced this one, and that press's mix is the one being made. */
export function planReplaced(): ApiError {
  return new ApiError('A newer request is planning this mix, so this one stopped.', 409, 'plan_replaced', 'device-music:mix');
}

/** The planner for one workspace's mixes. */
export function accountOrderPlanner(request: Request, workspaceId: string, within = ORDER_WITHIN_MS): OrderPlanner {
  return async (ids, choices) => {
    if (!planningOn() || ids.length < 2) return null;
    const started = Date.now();
    let account: ReadonlyMap<number, unknown>;
    try {
      account = await answerWithin(accountMeasured(request, workspaceId), within);
    } catch {
      return null;
    }
    const measured = ids.filter((id) => account.has(id) && !choices.never?.has(id));
    if (measured.length < ORDER_NEEDS) return null;
    const left = within - (Date.now() - started);
    if (left <= 0) {
      throw new ApiError('Planning timed out before the mix could be built. Try again.', 504, 'planning_timeout', 'device-music:mix');
    }
    try {
      const answer = await askWithin<OrderAnswer>(request, '/planning/order', {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(orderBody(measured, choices)),
      }, left);
      if (!Array.isArray(answer?.order) || !answer.order.length) return null;
      // the planner's own score for each hand-off it planned, for the first-listen recap
      noteSeamScores(answer.steps);
      const order = mergeOrder(ids, answer.order, choices);
      // its transitions are made later on the device, in the feel it was ordered with (mixFeel.ts)
      rememberFeel(workspaceId, order, choices.steering.mix_language);
      return order;
    } catch (error) {
      const code = (error as { code?: string })?.code;
      // Expected refusal (e.g. too_few_measured for a genre/vibe) lets the caller report readiness clearly.
      if (code === 'too_few_measured') return null;
      if (code === 'plan_replaced') throw planReplaced();
      throw new ApiError(
        'SelectaDJ could not plan this mix right now. Your current mix was kept - try again.',
        (error as { status?: number })?.status || 503,
        code || 'planning_failed',
        'device-music:mix',
      );
    }
  };
}
