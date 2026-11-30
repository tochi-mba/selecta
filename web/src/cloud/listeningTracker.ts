import { noteListening, type ListeningEvent } from './taste';

// What the Cloud player heard (`learning.listening_events`): while this device makes the sound,
// each song is followed from its first second to the song after it. When the mix moves on to the
// next song, the song is said to be:
//
// - skipped, when the person left it in its first 30 seconds: pressed Next, or jumped ahead to
//   its transition, before half a minute of it had played;
// - complete, when most of it played as it was (at least 60% of its length and 30 seconds),
//   with no jump ahead.
//
// Anything else says nothing: a song cut short later on, a different mix chosen, a song this
// device could not play (it never started), or another device taking over. "Heard" is the time
// that really played: the song's clock moving with the wall clock, never a jump.

export const EARLY_SKIP_SECONDS = 30;
/** The share of a song that counts as heard to the end; mixes blend out before the last bar. */
export const COMPLETE_SHARE = 0.6;
/** A song's clock may run this far ahead of the wall clock and still be listening. */
const SLACK_SECONDS = 1.5;
/** Ahead by more than this at once, and it is a jump. */
const JUMP_SECONDS = 5;
/** A song with no known length counts as complete after this long. */
const UNKNOWN_LENGTH_SECONDS = 120;

export type HeardState = { phase: string; position: number; songTime: number; duration: number };

type Following = {
  position: number; songId: number; nextId: number | null; heard: number; last: number; at: number;
  duration: number; jumpedAt: number | null; started: boolean;
};

export class ListeningTracker {
  private following: Following | null = null;

  constructor(private readonly note: (event: ListeningEvent) => void = noteListening, private readonly clock: () => number = () => Date.now()) {}

  /** The player's state each time it is published. `speaking`: this device makes the sound. */
  observe(speaking: boolean, state: HeardState, mix: readonly { song_id?: number }[]): void {
    if (!speaking) { this.following = null; return; }
    const songId = mix[state.position]?.song_id ?? null;
    const now = this.clock();
    const was = this.following;
    if (was && (was.position !== state.position || was.songId !== songId)) {
      // moved on to the song that was next: the one before gets its verdict
      if (songId !== null && songId === was.nextId && state.position === was.position + 1) this.verdict(was);
      this.following = null;
    }
    if (songId === null || songId < 1) return;
    const nextId = mix[state.position + 1]?.song_id ?? null;
    const known = this.following;
    if (!known) {
      this.following = { position: state.position, songId, nextId, heard: 0, last: state.songTime, at: now, duration: state.duration, jumpedAt: null, started: state.phase === 'playing' };
      return;
    }
    known.nextId = nextId;
    if (state.duration > 0) known.duration = state.duration;
    const step = state.songTime - known.last;
    const wall = Math.max(0, (now - known.at) / 1000);
    if (state.phase === 'playing') known.started = true;
    if (state.phase === 'playing' && step > 0 && step <= wall + SLACK_SECONDS) known.heard += step;
    else if (step > wall + JUMP_SECONDS && known.jumpedAt === null) known.jumpedAt = known.heard;
    known.last = state.songTime;
    known.at = now;
  }

  private verdict(song: Following): void {
    if (!song.started || (song.heard < 1 && song.jumpedAt === null)) return;
    const early = song.jumpedAt ?? song.heard;
    if (early < EARLY_SKIP_SECONDS && (song.jumpedAt !== null || song.duration <= 0 || song.last < song.duration - EARLY_SKIP_SECONDS)) {
      this.note({ song_id: song.songId, event: 'skip', heard_seconds: early });
      return;
    }
    const enough = song.duration > 0 ? Math.max(EARLY_SKIP_SECONDS, song.duration * COMPLETE_SHARE) : UNKNOWN_LENGTH_SECONDS;
    if (song.jumpedAt === null && song.heard >= enough) this.note({ song_id: song.songId, event: 'complete', heard_seconds: song.heard });
  }
}
