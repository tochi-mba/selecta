import { randomId } from '../ids';
import { answerWithin, ApiError } from '../api';
import type { PlayerLike } from '../playerContract';
import { lucy } from './client';
import { runOnPage, type RunAnswer } from './runOnPage';
import type { ActionOptionId, ActionRefusalCode, ChatAction } from './types';

/** Pressing a button on one of Lucy's action cards (lucy.actions). Accept and Undo are each sent
 * under a key kept in sessionStorage until they are answered, as `LucyApprove` keeps a commit's: a
 * reply lost on the way back is sent again under the same key, so the server never does it twice.
 * The page's own part of an accepted action (`run_on_page`) is done once: what it did is kept with
 * the key, so a lost `/done` reply is told again, never done again. */

const HELD_KEY = 'selecta.lucy.actions';

type Op = 'accept' | 'undo';
export type Held = { op: Op; key: string; option?: ActionOptionId; ran?: RunAnswer };

/** What became of a press: the action as the server now has it, a refusal in its own words, or no
 * answer at all (then Try again sends the same thing under the same key). */
export type Sent =
  | { kind: 'done'; action: ChatAction }
  | { kind: 'refused'; code: ActionRefusalCode | 'refused'; status: number; message: string }
  | { kind: 'lost'; message: string };

const REFUSALS: readonly ActionRefusalCode[] = ['stale', 'not_waiting', 'expired', 'not_allowed', 'flag_off', 'lucy_off'];
export const LOST_WORDS = 'SelectaDJ didn’t answer, so it may not have happened. Try again: nothing happens twice.';

function readAll(): Record<string, Held> {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(HELD_KEY) ?? 'null') as Record<string, Held> | null;
    return saved && typeof saved === 'object' ? saved : {};
  } catch {
    return {};
  }
}

/** Kept in memory instead, for as long as this page is open, by a browser that refuses
 * sessionStorage. */
let memory: Record<string, Held> | null = null;

function writeAll(next: Record<string, Held>) {
  if (memory) {
    memory = next;
    return;
  }
  try {
    if (Object.keys(next).length) window.sessionStorage.setItem(HELD_KEY, JSON.stringify(next));
    else window.sessionStorage.removeItem(HELD_KEY);
  } catch {
    memory = next;
  }
}

function all(): Record<string, Held> {
  return memory ?? readAll();
}

/** The press on this action still waiting for its answer, if any. */
export function heldFor(id: string): Held | null {
  const found = all()[id];
  return found && typeof found.key === 'string' && (found.op === 'accept' || found.op === 'undo') ? found : null;
}

function hold(id: string, held: Held) {
  writeAll({ ...all(), [id]: held });
}

/** The answer is in: the key is done with. */
export function release(id: string) {
  const next = { ...all() };
  delete next[id];
  writeAll(next);
}

function refusalOf(error: unknown): Sent | null {
  if (!(error instanceof ApiError)) return null;
  // a 408 is this page giving up on the wait, not the server saying no
  if (error.status < 400 || error.status >= 500 || error.status === 408) return null;
  const code = REFUSALS.find((known) => known === error.code) ?? 'refused';
  return { kind: 'refused', code, status: error.status, message: error.message || 'SelectaDJ didn’t take that.' };
}

async function sendHeld(id: string, held: Held, send: () => Promise<ChatAction>): Promise<Sent> {
  hold(id, held);
  try {
    const action = await answerWithin(send());
    return { kind: 'done', action };
  } catch (error) {
    const refused = refusalOf(error);
    if (refused) {
      release(id);
      return refused;
    }
    return { kind: 'lost', message: LOST_WORDS };
  }
}

/** Accept, with the option chosen. The same press again (a lost reply) goes under the same key;
 * `fresh` starts a new one, for Try again after the server said it failed. */
export async function sendAccept(action: ChatAction, option?: ActionOptionId, fresh = false): Promise<Sent> {
  const was = heldFor(action.id);
  const held: Held = !fresh && was?.op === 'accept' && was.option === option ? was : { op: 'accept', key: randomId(), option };
  const sent = await sendHeld(action.id, held, () => lucy.acceptAction(action.id, option ? { idempotency_key: held.key, option } : { idempotency_key: held.key }));
  // the page still has its own part to do: the key stays until `/done` is answered
  if (sent.kind === 'done' && !needsPage(sent.action)) release(action.id);
  return sent;
}

export async function sendUndo(action: ChatAction): Promise<Sent> {
  const was = heldFor(action.id);
  const held: Held = was?.op === 'undo' ? was : { op: 'undo', key: randomId() };
  const sent = await sendHeld(action.id, held, () => lucy.undoAction(action.id, { idempotency_key: held.key }));
  if (sent.kind === 'done') release(action.id);
  return sent;
}

/** Not now. Saying it twice changes nothing, so it carries no key. */
export async function sendDecline(action: ChatAction): Promise<Sent> {
  try {
    return { kind: 'done', action: await answerWithin(lucy.declineAction(action.id)) };
  } catch (error) {
    return refusalOf(error) ?? { kind: 'lost', message: 'SelectaDJ didn’t answer. Try again.' };
  }
}

/** An accepted action whose last part is this page's to do. */
export function needsPage(action: ChatAction): boolean {
  return action.status === 'applying' && !!action.run_on_page;
}

/** Do the page's part once, then say how it went. A second call after a lost `/done` reply only
 * says it again. */
export async function finishOnPage(action: ChatAction, player: PlayerLike | null): Promise<Sent> {
  const was = heldFor(action.id);
  let ran = was?.ran;
  if (!ran) {
    ran = action.run_on_page ? await runOnPage(action.run_on_page, player) : { outcome: 'failed', message: 'There was nothing for this page to do.' };
    hold(action.id, { ...(was ?? { op: 'accept', key: randomId() }), ran });
  }
  const told = ran;
  try {
    const done = await answerWithin(lucy.actionDone(action.id, { outcome: told.outcome, message: told.message }));
    release(action.id);
    return { kind: 'done', action: done };
  } catch (error) {
    const refused = refusalOf(error);
    if (refused) {
      release(action.id);
      return refused;
    }
    return { kind: 'lost', message: told.outcome === 'applied' ? `${told.message} SelectaDJ didn’t hear back yet. Try again to tell it.` : LOST_WORDS };
  }
}
