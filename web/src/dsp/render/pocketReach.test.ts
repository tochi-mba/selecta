/** How far the pocket nudge searches (T-20261204-d98f), on the same hits as
 * tests/test_pocket_reach.py: 20 ms each way by default, 45 ms with `render.pocket_reach` on. */
import { describe, expect, it } from 'vitest';
import { onsetOffset } from './envelope';
import { POCKET_REACH, POCKET_REACH_WIDE, RENDER_IMPLEMENTATION, rendererId } from './ids';
import { SAMPLE_RATE } from './script';

/** A kick and a click every half second from 0.1 s, `late` seconds late (test_pocket_reach.hits). */
function hits(late: number, seconds = 8): Float32Array {
  const count = Math.trunc(seconds * SAMPLE_RATE);
  const out = new Float64Array(count);
  for (let start = 0.1; start < seconds - 0.5 - 1e-9; start += 0.5) {
    const first = Math.ceil((start + late) * SAMPLE_RATE);
    for (let index = Math.max(0, first); index < count; index += 1) {
      const since = index / SAMPLE_RATE - (start + late);
      out[index] += Math.exp(-since / 0.04) * (0.8 * Math.sin(2 * Math.PI * 60 * since) + 0.2 * Math.sin(2 * Math.PI * 2000 * since));
    }
  }
  return Float32Array.from(out);
}

describe('the pocket nudge reach', () => {
  it('finds a gap past 20 ms with the wide reach', () => {
    // measured in Python on the same hits: 9.74, 29.58 and 40.34 ms
    for (const [late, found] of [[0.01, 0.00974], [0.03, 0.02958], [0.04, 0.04034]]) {
      expect(onsetOffset(hits(0), hits(late), POCKET_REACH_WIDE)).toBeCloseTo(found, 3);
    }
  });

  it('misses it with the old reach, as the Python does', () => {
    const found = onsetOffset(hits(0), hits(0.03), POCKET_REACH);
    expect(found === null || Math.abs(found - 0.03) > 0.005).toBe(true);
  });

  it('names the wider reach in a clip made with it', () => {
    expect(rendererId()).toBe(RENDER_IMPLEMENTATION);
    expect(rendererId(POCKET_REACH)).toBe(RENDER_IMPLEMENTATION);
    expect(rendererId(POCKET_REACH_WIDE)).toBe(`${RENDER_IMPLEMENTATION}+pocket-reach-45ms`);
  });
});
