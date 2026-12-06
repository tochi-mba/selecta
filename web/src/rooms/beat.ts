// The playing marks on each beat of the song's measured tempo (T-20261125-3a03, flag
// `rooms.feed_tempo`). The room's pulse says `beat`: the playing song's tempo and when its play
// started on the server's clock. Nothing that follows the music loops in CSS (gp-0257), so this
// marks each beat by script: every bar group with `data-beat` gets `data-hit` for a moment, at
// most three times a second (a fast song is marked on every other beat), anchored to the play's
// start so every phone and the screen jump together. Under reduced motion, or in a hidden tab,
// nothing is marked and the bars stand still.

export type Beat = { bpm: number; since: number };
export type BeatTiming = { period: number; delay: number };
export const MOST_PER_SECOND = 3;
const HIT_SHARE = 0.3;
const RESYNC_S = 0.04;

/** How long one mark lasts and where in it the song is now, in seconds; null when there is no
 * measured tempo to follow. `serverNow` is the server's clock, in seconds. */
export function beatTiming(beat: Beat | null | undefined, serverNow: number): BeatTiming | null {
  if (!beat || !Number.isFinite(beat.bpm) || beat.bpm <= 0 || !Number.isFinite(beat.since)) return null;
  let period = 60 / beat.bpm;
  while (1 / period > MOST_PER_SECOND) period *= 2;
  const into = Math.max(0, serverNow - beat.since);
  return { period, delay: -(into % period) };
}

let anchor = 0; // the time of a beat, on this device's clock, in seconds
let period = 0;
let timer = 0;

const still = (): boolean => typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Whether a new reading moves the beat by more than the eye would see. */
export function needsResync(old: { anchor: number; period: number }, next: { anchor: number; period: number }): boolean {
  if (!old.period || Math.abs(old.period - next.period) > 1e-6) return true;
  const off = (((next.anchor - old.anchor) % next.period) + next.period) % next.period;
  return Math.min(off, next.period - off) > RESYNC_S;
}

function schedule(): void {
  window.clearTimeout(timer);
  const now = Date.now() / 1000;
  const next = anchor + Math.ceil((now - anchor) / period) * period;
  timer = window.setTimeout(mark, Math.max(0, (next - now) * 1000));
}

function mark(): void {
  if (!document.hidden && !still()) {
    for (const bars of document.querySelectorAll('[data-beat]')) {
      bars.setAttribute('data-hit', '');
      window.setTimeout(() => bars.removeAttribute('data-hit'), period * 1000 * HIT_SHARE);
    }
  }
  schedule();
}

/** Follow this reading of the beat (null: stop). Called on every draw; a reading that agrees
 * with the beat already followed changes nothing. */
export function keepBeat(timing: BeatTiming | null, clientNow = Date.now() / 1000): void {
  if (!timing || still()) { stopBeat(); return; }
  const next = { anchor: clientNow + timing.delay, period: timing.period };
  if (timer && !needsResync({ anchor, period }, next)) return;
  anchor = next.anchor;
  period = next.period;
  schedule();
}

export function stopBeat(): void {
  window.clearTimeout(timer);
  timer = 0;
  period = 0;
}
