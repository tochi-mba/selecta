/** The bounds of the landing page's blend of two songs (cloud.try_blend), kept apart from the engine
 * so the page can say them before the engine has been fetched. */

/** How much of the first song plays before the blend begins, and of the second after it ends. */
export const LEAD_SECONDS = 12;
export const TAIL_SECONDS = 10;
/** The largest file and the longest song this page opens: the same bounds a member's library is
 * measured within (cloud/tonalProfiles.ts MAX_BYTES and MAX_SECONDS). */
export const MAX_BYTES = 120 * 1024 * 1024;
export const MAX_SECONDS = 15 * 60;
/** A blend needs a song to settle into (30 s, dsp/seams.ts LEAVE_AFTER_SECONDS) and room to overlap. */
export const MIN_SECONDS = 60;
/** The rate the key profile is measured at (cloud/tonalProfiles.ts PROFILE_RATE). */
export const PROFILE_RATE = 22050;
/** What the file picker offers. A browser decodes what it can; a file it cannot is said plainly. */
export const ACCEPT = 'audio/*,.mp3,.m4a,.aac,.flac,.wav,.ogg,.opus,.aiff,.aif';
