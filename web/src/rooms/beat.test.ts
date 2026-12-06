import { afterEach, describe, expect, it, vi } from 'vitest';
import { beatTiming, keepBeat, needsResync, stopBeat } from './beat';

describe('the playing marks follow the measured tempo (T-20261125-3a03)', () => {
  afterEach(() => { stopBeat(); vi.useRealTimers(); document.body.innerHTML = ''; });

  it('marks once a beat, anchored to when the play started', () => {
    const timing = beatTiming({ bpm: 120, since: 100 }, 101.25);
    expect(timing?.period).toBeCloseTo(0.5);
    expect(timing?.delay).toBeCloseTo(-0.25);
  });

  it('never marks more than three times a second', () => {
    const timing = beatTiming({ bpm: 200, since: 0 }, 0);
    expect(1 / (timing?.period ?? 1)).toBeLessThanOrEqual(3);
    expect(timing?.period).toBeCloseTo(0.6);
  });

  it('stays still with no measured tempo', () => {
    expect(beatTiming(null, 10)).toBeNull();
    expect(beatTiming({ bpm: 0, since: 0 }, 10)).toBeNull();
  });

  it('keeps time across reads that agree, and moves when one does not', () => {
    expect(needsResync({ anchor: 0, period: 0.5 }, { anchor: 10.01, period: 0.5 })).toBe(false);
    expect(needsResync({ anchor: 0, period: 0.5 }, { anchor: 10.2, period: 0.5 })).toBe(true);
    expect(needsResync({ anchor: 0, period: 0.5 }, { anchor: 0, period: 0.6 })).toBe(true);
  });

  it('marks the bars on each beat by script, never by a CSS loop', () => {
    vi.useFakeTimers();
    vi.setSystemTime(10_000);
    document.body.innerHTML = '<span data-beat></span>';
    const bars = document.querySelector('[data-beat]') as HTMLElement;
    keepBeat({ period: 0.5, delay: -0.25 }, 10);
    vi.advanceTimersByTime(260);
    expect(bars.hasAttribute('data-hit')).toBe(true);
    vi.advanceTimersByTime(200);
    expect(bars.hasAttribute('data-hit')).toBe(false);
    stopBeat();
    vi.advanceTimersByTime(2000);
    expect(bars.hasAttribute('data-hit')).toBe(false);
  });
});
