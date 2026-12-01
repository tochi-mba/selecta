import { MOVE_TO_DEVICE_EVENT, type MoveToDevice } from '../devices/controller';
import type { PlayerLike } from '../playerContract';
import type { PageRun } from './types';

/** The part of an accepted action only the page can do (lucy.actions `run_on_page`): skip to a song
 * in the mix that plays, or move the music to another device. It uses the same player and the same
 * move the page's own buttons use, and answers in words for the card and for `/done`. */

export type RunAnswer = { outcome: 'applied' | 'failed'; message: string };

const SKIP_KINDS = new Set(['mix.skipTo', 'skip_to', 'skipTo', 'seek']);
const MOVE_KINDS = new Set(['playback.moveTo', 'move_to', 'moveTo']);
/** How long the device move may take to be asked before the card stops waiting on it. */
export const MOVE_WAIT_MS = 15_000;

const whole = (value: unknown) => (typeof value === 'number' && Number.isInteger(value) ? value : null);
const words = (value: unknown) => (typeof value === 'string' && value.trim() ? value.trim() : null);

/** Where to skip to, counted from 0 as the player counts. `song_index` and `index` already count
 * from 0; `position` counts from 1, as Lucy and people number songs ("song 9"). */
export function songIndexOf(args: Record<string, unknown>): number | null {
  const zero = whole(args.song_index) ?? whole(args.index);
  if (zero !== null) return zero >= 0 ? zero : null;
  const one = whole(args.position);
  return one !== null && one >= 1 ? one - 1 : null;
}

async function skipTo(args: Record<string, unknown>, player: PlayerLike | null): Promise<RunAnswer> {
  const at = songIndexOf(args);
  if (at === null) return { outcome: 'failed', message: 'Lucy didn’t say which song to skip to.' };
  if (!player) return { outcome: 'failed', message: 'There’s no player on this page to skip with.' };
  try {
    // the app's own player: it steers the speaker when another device makes the sound
    await player.playFrom(at);
  } catch (error) {
    return { outcome: 'failed', message: (error as Error)?.message || 'The player couldn’t skip there.' };
  }
  const title = words(args.title);
  return { outcome: 'applied', message: title ? `Skipped to ${title}.` : `Skipped to song ${at + 1}.` };
}

function moveTo(args: Record<string, unknown>): Promise<RunAnswer> {
  const deviceId = words(args.device_id);
  const name = words(args.device) ?? words(args.name) ?? words(args.device_name);
  if (!deviceId && !name) return Promise.resolve({ outcome: 'failed', message: 'Lucy didn’t say which device to move the music to.' });
  return new Promise((resolve) => {
    let settled = false;
    const finish = (answer: RunAnswer) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      resolve(answer);
    };
    const timer = window.setTimeout(() => finish({ outcome: 'failed', message: `${name ?? 'That device'} didn’t answer in time. Try again.` }), MOVE_WAIT_MS);
    const detail: MoveToDevice = { deviceId, name, reply: ({ ok, message }) => finish({ outcome: ok ? 'applied' : 'failed', message }) };
    const event = new CustomEvent<MoveToDevice>(MOVE_TO_DEVICE_EVENT, { detail, cancelable: true });
    // nobody on this page can move the music (devices off, or a page without the player)
    if (window.dispatchEvent(event)) finish({ outcome: 'failed', message: 'The music can’t be moved from this page. Choose the device from Listen.' });
  });
}

export async function runOnPage(run: PageRun, player: PlayerLike | null): Promise<RunAnswer> {
  const args = run.args ?? {};
  if (SKIP_KINDS.has(run.kind)) return skipTo(args, player);
  if (MOVE_KINDS.has(run.kind)) return moveTo(args);
  return { outcome: 'failed', message: 'This copy of SelectaDJ can’t do that. Reload the page, then try again.' };
}
