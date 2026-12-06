/** A request's stage and the words it shows: what the Requests panel, Listen, Rooms and the
 * navigation all read. Kept apart from Requests.tsx, which re-exports what other places import. */
import type { MixData, MixItem } from '../api';
import { etaWords } from '../lib';
import type { PlayerLike } from '../playerContract';

export type Stage =
  | 'adding' | 'unavailable' | 'never' | 'in_mix' | 'analysing' | 'no_cues' | 'no_mix'
  | 'waiting' | 'searching' | 'approve' | 'preparing' | 'ready';
export type Transition = { from: string; to: string; key: string; status: string; label?: string };

export type RequestRow = {
  id: number; song_id: number; title: string | null; artist: string | null;
  status: string; available: number; reason?: string;
  offer?: string; ready?: boolean; needs_approval?: boolean;
  route?: { id: number; title: string; artist?: string | null }[];
  transitions?: Transition[]; after_id?: number;
  stage?: Stage; waiting_on?: string; seconds?: number | null; after?: string | null;
  never?: boolean; no_cues?: boolean; declined?: boolean; bridge_choice?: boolean | null;
  saving?: boolean; picked?: number[] | null; behind?: string; bridge_lost?: boolean;
  /** Cloud in the browser (deviceMusicRequests.ts): what happens to this request, instead of the planner's words. */ browser_note?: string;
  plays_on?: string; where_note?: string; connect_here?: boolean; // ADR-0475: who plays it, the line saying so, and whether connecting here is the only way
  /** Cloud in the browser: the room a guest asked in, and the guest's nickname when it is known. */
  room_name?: string; asked_by?: string | null; room_request_id?: string; joined_words?: string; // ADR-0488: said when the room's pick joins
};

export type Playback = {
  mix: MixItem[]; player: PlayerLike; onMix: (data: MixData) => void;
  /** T-20261125-4891: this tab's own player makes the sound (not a remote for another speaker). */
  audible?: boolean;
};

/** T-20261125-4891: a hidden tab may join a ready request only while it is the tab people hear:
 * its own player, playing (`requests.join_while_hidden`). A remote or a paused tab waits. */
export function mayJoinWhileHidden(playback: Playback | undefined, flagged: boolean): boolean {
  return flagged && Boolean(playback?.audible) && playback?.player.state.phase === 'playing';
}

// what needs you comes first, then what's closest to happening
export const GROUP_ORDER: Record<Stage, number> = {
  approve: 0,
  ready: 1,
  preparing: 2,
  analysing: 2,
  adding: 3,
  searching: 3,
  waiting: 3,
  no_mix: 3,
  no_cues: 4,
  never: 4,
  unavailable: 4,
  in_mix: 5,
};
export const EXTRA_WORDS: Record<number, string> = { 1: 'one extra song', 2: 'two extra songs', 3: 'three extra songs' };
export type RequestGroup = 'choice' | 'coming' | 'preparing' | 'waiting';
export const GROUP_WORDS: Record<RequestGroup, { title: string; detail: string }> = {
  choice: { title: 'Needs your choice', detail: 'Nothing joins until you approve or decline the proposed route.' },
  coming: { title: 'Coming up', detail: 'These routes are ready and will join when their guarded position is still valid.' },
  preparing: { title: 'Preparing', detail: 'SelectaDJ is analysing or rendering what these requests need.' },
  waiting: { title: 'Waiting', detail: 'These are still looking for a safe place and are not a promise of strict order.' },
};

export function groupOf(stage: Stage): RequestGroup {
  if (stage === 'approve') return 'choice';
  if (stage === 'ready') return 'coming';
  if (stage === 'preparing' || stage === 'analysing' || stage === 'adding') return 'preparing';
  return 'waiting';
}

export function playingNow(playback?: Playback): boolean {
  return !!playback && ['playing', 'paused'].includes(playback.player.state.phase);
}

export function stageOf(row: RequestRow, playback?: Playback): Stage {
  if (row.saving && row.id < 0) return 'adding';
  if (!row.available) return 'unavailable';
  if (row.never) return 'never';
  if (playback?.mix.some((item) => item.song_id === row.song_id)) return 'in_mix';
  if (row.waiting_on === 'analysis') return 'analysing';
  if (row.no_cues) return 'no_cues';
  if (playback && !playback.mix.length) return 'no_mix';
  if (!playingNow(playback) || !row.stage) return 'waiting';
  // an answer counts from the moment it's given, whatever the last check said
  if (row.stage === 'approve' && row.bridge_choice === true && !row.bridge_lost) return 'preparing';
  if (row.stage === 'approve' && row.bridge_choice === false) return 'searching';
  return row.stage;
}

/** What a request is up to, in the words someone waiting for their song would want. */
export function requestWords(row: RequestRow, stage: Stage): { label: string; tone: string; detail: string } {
  const wait = row.seconds && row.seconds > 0 ? ` Estimated audio preparation: ${etaWords(row.seconds)}. This is not a scheduled play time.` : '';
  const route = row.route ?? [];
  const extras = route.filter((song) => song.id !== row.song_id);
  const extraNames = extras.map((song) => song.title).join(' and ');
  const requested = route.findIndex((song) => song.id === row.song_id);
  const coming = route.slice(0, Math.max(requested, 0)).map((song) => song.title).join(' and ');
  const going = route.slice(requested + 1).map((song) => song.title).join(' and ');
  const leading = [coming && `with ${coming} leading in`, going && `${coming ? 'and' : 'with'} ${going} leading out`].filter(Boolean).join(' ');
  const place = row.after ? `Joins after ${row.after}${leading ? `, ${leading}` : ''}.` : 'A spot has been found.';
  const together = extras.length ? ` They all join together once every transition is ready, and none of them can play before that.` : '';
  // Cloud in the browser can't look for a spot, so it says in its own words what happens instead
  if (row.browser_note && (stage === 'waiting' || stage === 'searching' || stage === 'no_mix')) {
    const label = stage === 'no_mix' ? 'Waiting for a mix' : stage === 'searching' ? 'Add it yourself' : 'Requested · waiting';
    return { label, tone: 'quiet', detail: row.browser_note };
  }
  switch (stage) {
    case 'adding':
      return { label: 'Adding', tone: 'active', detail: 'Saving your request.' };
    case 'unavailable':
      return { label: 'Needs attention', tone: 'stuck', detail: 'It’s gone from your library, so it can’t join.' };
    case 'never':
      return { label: 'Needs attention', tone: 'stuck', detail: 'You’ve set this song to never play. Change that in your Library and it can join.' };
    case 'in_mix':
      return { label: 'In your mix', tone: 'quiet', detail: 'This song is already in your mix.' };
    case 'analysing':
      return { label: 'Getting ready', tone: 'active', detail: `SelectaDJ needs to listen to it first.${wait}` };
    case 'no_cues':
      return { label: 'Needs attention', tone: 'stuck', detail: 'No lyrics were found for it, so SelectaDJ can’t tell where the singing is and won’t risk cutting off a line.' };
    case 'no_mix':
      return { label: 'Waiting for a mix', tone: 'quiet', detail: 'Start a mix and SelectaDJ will find a spot.' };
    case 'waiting':
      return { label: 'Requested · waiting', tone: 'quiet', detail: 'This recording was requested, not scheduled. SelectaDJ looks for a suitable opening while your mix plays; there is no known play time or queue position.' };
    case 'searching':
      return {
        label: 'Finding a place',
        tone: 'quiet',
        detail: row.behind
          ? `It would go in the same spot as ${row.behind}, so it’s waiting for that to join first. Then it finds its own.`
          : row.bridge_lost
            ? 'The bridge you chose stopped fitting. Find another, or it keeps looking for a spot where it fits directly.'
            : row.declined || row.bridge_choice === false
              ? 'You said no to an extra song, so it’s waiting for a spot where it fits directly.'
              : 'Nothing fits well yet. It won’t force a bad transition, and it rechecks every time the mix changes.',
      };
    case 'approve':
      return {
        label: 'Needs your choice',
        tone: 'attention',
        detail: `${row.bridge_lost ? 'The bridge you chose stopped fitting. ' : ''}Getting to it takes ${EXTRA_WORDS[extras.length] ?? 'one extra song'}${extraNames ? `: ${extraNames}` : ''}.`,
      };
    case 'preparing':
      return { label: 'Getting ready', tone: 'active', detail: `${place}${together}${wait}` };
    case 'ready':
      return { label: 'Ready for an opening', tone: 'active', detail: `${place} Its transitions are ready, but a play time is not guaranteed.` };
  }
}

/** GP-0262-07: how many requests are waiting, counted the same way by the Requests panel, Listen and
 * the navigation. A pick counts from the moment it is pressed (every press shows straight away), and
 * one whose save fails leaves every count together. */
export function waitingRequestCount(rows: RequestRow[] | null | undefined): number {
  return rows?.length ?? 0;
}
