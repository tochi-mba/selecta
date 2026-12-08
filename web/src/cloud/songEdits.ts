import type { Request } from '../api';
import { flagListed } from '../flags';
import { playMapFrom, type PlayMap } from '../engine/playMap';
import type { EditAsk, EditsProvider } from '../engine/schedulerEdits';
import { askWithin } from './accountFacts';

/** Song edits from the account's planner, for the shared engine in both Cloud modes
 * (planner.song_edits; engine/playMap.ts, engine/schedulerEdits.ts).
 *
 * As the scheduler plans the transition out of the playing song, it asks here for that song's
 * edit: `POST /api/planning/edits` with the song's catalogue id, where the seam into it handed
 * over and where the seam out begins (its own seconds), and how long the songs before it played
 * between their seams. Numbers only, in both modes: on this device the spans play from the file
 * decoded here and no audio leaves it; in the cloud library they play from the lossless copy the
 * player already holds. The account must have measured the song (on a device, or the cloud
 * studio for the cloud library); anything else (the flag off, a song not measured, a slow or
 * failed answer) plays the song straight, and the planner's own "no edit" is just as quiet. */

/** On, and named on by the server: the edits route answers, and the account has song facts. */
export const songEditsOn = (): boolean => flagListed('planner.song_edits') && flagListed('cloud.brain');
/** How long one ask may take; the scheduler bounds it again (schedulerEdits.ts EDITS_WITHIN_MS). */
const EDIT_WITHIN_MS = 3500;

type SongEditsSources = {
  request: Request;
  /** The catalogue song id playing at a mix position, or null when it is not known. */
  songIdAt(index: number): number | null;
  /** Read as it runs (tests pass their own). */
  on?: () => boolean;
};

/** The edits provider the speaker's scheduler asks (engine/schedulerEdits.ts EditsProvider). */
export function songEditsProvider(sources: SongEditsSources): EditsProvider {
  const on = sources.on ?? songEditsOn;
  return async (ask: EditAsk): Promise<PlayMap | null> => {
    if (!on()) return null;
    const song = sources.songIdAt(ask.index) ?? (typeof ask.songId === 'number' ? ask.songId : null);
    if (song === null || !Number.isSafeInteger(song) || song <= 0) return null;
    try {
      const answer = await askWithin<unknown>(sources.request, '/planning/edits', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          song,
          entered: round(ask.entered),
          leave: round(ask.leave),
          recent: ask.recent.slice(-10).map(round),
        }),
      }, EDIT_WITHIN_MS);
      return playMapFrom(answer, ask.entered, ask.leave, ask.duration);
    } catch {
      return null;
    }
  };
}

const round = (seconds: number): number => Math.round(seconds * 1e4) / 1e4;
