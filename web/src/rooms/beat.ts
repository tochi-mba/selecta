// The playing marks at the song's measured tempo (T-20261125-3a03, flag `rooms.feed_tempo`).
// The room's pulse says `beat`: the playing song's tempo and when its play started on the
// server's clock. The bars pulse at that tempo, at most three times a second (a fast song
// pulses on every other beat), anchored to the play's start, so every phone and the screen
// pulse together. Reduced motion stops every animation on both pages, so the bars stand still.

export type Beat = { bpm: number; since: number };
export const MOST_PER_SECOND = 3;

/** How long one pulse lasts and where in it the song is now, in seconds; null when there is
 * no measured tempo to follow. `serverNow` is the server's clock, in seconds. */
export function beatTiming(beat: Beat | null | undefined, serverNow: number): { period: number; delay: number } | null {
  if (!beat || !Number.isFinite(beat.bpm) || beat.bpm <= 0 || !Number.isFinite(beat.since)) return null;
  let period = 60 / beat.bpm;
  while (1 / period > MOST_PER_SECOND) period *= 2;
  const into = Math.max(0, serverNow - beat.since);
  return { period, delay: -(into % period) };
}

/** The custom properties the bars' animation reads. Rounded to the millisecond, so a fresh
 * read of the same song changes nothing the eye can see. */
export function beatStyle(timing: { period: number; delay: number } | null): string | undefined {
  if (!timing) return undefined;
  return `--beat-period:${timing.period.toFixed(3)}s;--beat-delay:${timing.delay.toFixed(3)}s`;
}
