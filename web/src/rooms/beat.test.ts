import { describe, expect, it } from 'vitest';
import { beatStyle, beatTiming } from './beat';

describe('the playing marks follow the measured tempo (T-20261125-3a03)', () => {
  it('pulses once a beat, anchored to when the play started', () => {
    const timing = beatTiming({ bpm: 120, since: 100 }, 101.25);
    expect(timing?.period).toBeCloseTo(0.5);
    expect(timing?.delay).toBeCloseTo(-0.25);
    expect(beatStyle(timing)).toBe('--beat-period:0.500s;--beat-delay:-0.250s');
  });

  it('never pulses more than three times a second', () => {
    const timing = beatTiming({ bpm: 200, since: 0 }, 0);
    expect(1 / (timing?.period ?? 1)).toBeLessThanOrEqual(3);
    expect(timing?.period).toBeCloseTo(0.6);
  });

  it('stays still with no measured tempo', () => {
    expect(beatTiming(null, 10)).toBeNull();
    expect(beatTiming({ bpm: 0, since: 0 }, 10)).toBeNull();
    expect(beatStyle(null)).toBeUndefined();
  });
});
