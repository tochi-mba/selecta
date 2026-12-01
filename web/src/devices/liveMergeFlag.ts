import { flagOn } from '../flags';

/** cloud.live_merge: a change to the mix while a song plays is merged into what plays. The song
 * keeps playing, the next song is the new next one, and nothing restarts from the top. Off: the
 * player plans as before and a speaker follows a changed programme by starting again. */
export const LIVE_MERGE_FLAG = 'cloud.live_merge';

/** Read as it runs, so a change of the flag needs no new speaker. */
export const liveMergeOn = (): boolean => flagOn(LIVE_MERGE_FLAG);
