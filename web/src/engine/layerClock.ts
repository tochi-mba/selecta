/** A playing song's clock on the sound card's timeline (scheduler.ts): where in the song the
 * listener is at a moment of `context.currentTime`, and when a second of the song is heard.
 *
 * A layer's source started at context second `startedAt`, from song second `offset`, and the song
 * is `duration` seconds long. Every conversion between song seconds and context seconds in the
 * scheduler goes through these, so a song that plays with parts of it left out (planner.song_edits,
 * engine/playMap.ts) changes this file and the places that read it, not the arithmetic scattered
 * through the scheduler. Each returns exactly the double the scheduler worked out before.
 */

/** What the clock reads from a layer. */
export type LayerClock = { startedAt: number; offset: number; duration: number };

/** The context second song second `songSecond` is heard at (song second 0 for the song's origin,
 * which may be before the layer started). */
export function heardAt(clock: Pick<LayerClock, 'startedAt' | 'offset'>, songSecond: number): number {
  return clock.startedAt - clock.offset + songSecond;
}

/** The song second heard at context second `now`; the second it started from, before it starts. */
export function sourceAt(clock: Pick<LayerClock, 'startedAt' | 'offset'>, now: number): number {
  return clock.offset + Math.max(0, now - clock.startedAt);
}

/** The context second the song's last second ends. */
export function endsAt(clock: LayerClock): number {
  return clock.startedAt + (clock.duration - clock.offset);
}

/** How long the whole song plays for, in heard seconds: its duration, while every second of it plays. */
export function heardLength(clock: Pick<LayerClock, 'duration'>): number {
  return clock.duration;
}
