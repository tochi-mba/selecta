import { heardLengthOf, heardOf, sourceOf, type HeardSpan } from './playMap';

/** A playing song's clock on the sound card's timeline (scheduler.ts): where in the song the
 * listener is at a moment of `context.currentTime`, and when a second of the song is heard.
 *
 * A layer's source started at context second `startedAt`, from song second `offset`, and the song
 * is `duration` seconds long. Every conversion between song seconds and context seconds in the
 * scheduler goes through these. A song that plays an edit (planner.song_edits, playMap.ts,
 * schedulerEdits.ts) carries `edits.spans`, the whole song as it plays; a song second then maps to
 * the heard second of its span. Without an edit each returns exactly the double the scheduler
 * worked out before.
 */

/** What the clock reads from a layer. */
export type LayerClock = { startedAt: number; offset: number; duration: number; edits?: { spans: readonly HeardSpan[] } };
type Started = Pick<LayerClock, 'startedAt' | 'offset' | 'edits'>;

/** The heard second the layer's source started from: its song second, before any join. */
function startHeard(clock: Started): number {
  return clock.edits ? heardOf(clock.edits.spans, clock.offset, 'first') : clock.offset;
}

/** The context second song second `songSecond` is heard at (song second 0 for the song's origin,
 * which may be before the layer started). In an edit, a second heard twice (a loop) answers its
 * last time, and a skipped second the next span's start. */
export function heardAt(clock: Started, songSecond: number): number {
  if (!clock.edits) return clock.startedAt - clock.offset + songSecond;
  return clock.startedAt - startHeard(clock) + heardOf(clock.edits.spans, songSecond, 'last');
}

/** The song second heard at context second `now`; the second it started from, before it starts. */
export function sourceAt(clock: Started, now: number): number {
  if (!clock.edits) return clock.offset + Math.max(0, now - clock.startedAt);
  return sourceOf(clock.edits.spans, heardSecond(clock, now));
}

/** How far into the song as it plays the listener is at `now`, in heard seconds: the song second
 * itself without an edit. */
export function heardSecond(clock: Started, now: number): number {
  return startHeard(clock) + Math.max(0, now - clock.startedAt);
}

/** The context second the song's last second ends. */
export function endsAt(clock: LayerClock): number {
  return clock.startedAt + (heardLength(clock) - startHeard(clock));
}

/** How long the whole song plays for, in heard seconds: its duration, while every second of it plays. */
export function heardLength(clock: Pick<LayerClock, 'duration' | 'edits'>): number {
  return clock.edits ? heardLengthOf(clock.edits.spans) : clock.duration;
}

/** The context second of song second 0 on the line the song leaves on: its last span's. Every
 * time of the transition out of the song is this plus a song second (`heardAt(clock, 0)`
 * without an edit). */
export function origin(clock: LayerClock): number {
  if (!clock.edits) return clock.startedAt - clock.offset;
  return heardAt(clock, clock.duration) - clock.duration;
}
