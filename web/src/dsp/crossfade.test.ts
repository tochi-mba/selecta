import { describe, expect, it } from 'vitest';
import {
  equalPowerIn,
  equalPowerOut,
  fadeInPoints,
  fadeOutPoints,
  FALLBACK_FADE_SECONDS,
  SEAM_FADE_SECONDS,
} from './crossfade';

describe('equal-power crossfade curves', () => {
  it('keeps constant power along the whole crossfade', () => {
    for (let step = 0; step <= 20; step += 1) {
      const x = step / 20;
      const power = equalPowerIn(x) ** 2 + equalPowerOut(x) ** 2;
      expect(power).toBeCloseTo(1, 9);
    }
  });

  it('matches the Python engine timing constants', () => {
    expect(SEAM_FADE_SECONDS).toBe(0.03); // SEAM_FADE in web/src/player.ts
    expect(FALLBACK_FADE_SECONDS).toBe(3); // END_FADE in web/src/player.ts
  });

  it('fade-in starts silent and ends at unity, fade-out mirrors it', () => {
    const rise = fadeInPoints(1, 2);
    expect(rise[0][1]).toBe(0);
    expect(rise[0][0]).toBeLessThan(1); // the tiny leading zero point
    expect(rise[rise.length - 1][1]).toBeCloseTo(1, 9);
    const fall = fadeOutPoints(1, 2);
    expect(fall[0][1]).toBeCloseTo(1, 9);
    expect(fall[fall.length - 1][1]).toBe(0);
    expect(fall[fall.length - 1][0]).toBeGreaterThan(2); // the trailing zero point
  });
});
