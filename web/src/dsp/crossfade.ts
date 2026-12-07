/** Equal-power crossfade curves and their two timings (ADR-0459 Tier 1, BF-0459-02).
 *
 * The curves match the Python engine (`src/selecta/render/script.py`): a rising gain of
 * sin(x * pi / 2) and a falling gain of cos(x * pi / 2), each sampled at 48 steps and
 * interpolated linearly between points, with a tiny leading zero point so a fade-in is silent
 * until it starts. The two timings match the local player (`web/src/player.ts`): a seam starts
 * on the exact sample its song reaches it with a 30 ms crossfade, and when no seam is ready
 * the next song fades in over 3 seconds so a set is never silent.
 */

export const CROSSFADE_IMPLEMENTATION = 'equal-power-crossfade-v1';

/** The 30 ms seam crossfade of the local player (`SEAM_FADE` in web/src/player.ts). */
export const SEAM_FADE_SECONDS = 0.03;
/** The 3 s fallback fade when a seam is not ready (`END_FADE` in web/src/player.ts). */
export const FALLBACK_FADE_SECONDS = 3;
/** The reference curve resolution (`steps` in src/selecta/render/script.py). */
export const CURVE_STEPS = 48;

/** One scheduled gain point: a time in seconds and the gain to reach there by linear ramp. */
export type GainPoint = readonly [timeSeconds: number, gain: number];

export function equalPowerIn(position: number): number {
  return Math.sin(Math.min(Math.max(position, 0), 1) * (Math.PI / 2));
}

export function equalPowerOut(position: number): number {
  return Math.cos(Math.min(Math.max(position, 0), 1) * (Math.PI / 2));
}

/** Equal-power rise from `start` to `end` seconds, as the Python `fade_in` builds it. */
export function fadeInPoints(start: number, end: number, steps = CURVE_STEPS): GainPoint[] {
  const points: GainPoint[] = [[start - 1e-6, 0]];
  for (let step = 0; step <= steps; step += 1) {
    const x = step / steps;
    points.push([start + (end - start) * x, equalPowerIn(x)]);
  }
  return points;
}

/** Equal-power fall from `start` to `end` seconds, as the Python `fade_out` builds it. */
export function fadeOutPoints(start: number, end: number, steps = CURVE_STEPS): GainPoint[] {
  const points: GainPoint[] = [];
  for (let step = 0; step <= steps; step += 1) {
    const x = step / steps;
    points.push([start + (end - start) * x, equalPowerOut(x)]);
  }
  points.push([end + 1e-6, 0]);
  return points;
}
