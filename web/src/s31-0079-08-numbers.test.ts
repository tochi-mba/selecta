import { describe, expect, it } from 'vitest';
import { clock, gb, length } from './lib';

/**
 * ADR-0079 (S31-0079-08): the numbers on screen (durations and storage) read plainly at the edges.
 * Whether figures that sit in columns line up, and whether long titles wrap, is measured in a real
 * browser by web/e2e/mp-0275-typography.e2e.ts; BPM and key in words by LibraryLx.test.tsx.
 */

describe('S31-0079-08 numbers read plainly at the edges', () => {
  it('durations never read NaN, negative or a bare zero', () => {
    expect(clock(Number.NaN)).toBe('–:––');
    expect(clock(null)).toBe('–:––');
    expect(clock(-4)).toBe('0:00');
    expect(clock(59.6)).toBe('1:00');
    expect(clock(3725)).toBe('62:05');
    expect(length(20)).toBe('under 1 min');
    expect(length(3600)).toBe('1 hr');
    expect(length(5400)).toBe('1 hr 30 min');
  });

  it('storage keeps a readable unit at every size', () => {
    expect(gb(0)).toBe('0.0 GB');
    expect(gb(30 * 1024 ** 2)).toBe('30 MB');
    expect(gb(200 * 1024)).toBe('1 MB');
    expect(gb(0.5 * 1024 ** 3)).toBe('0.5 GB');
    expect(gb(1.5 * 1024 ** 3)).toBe('1.5 GB');
    expect(gb(12.4 * 1024 ** 3)).toBe('12 GB');
  });

});
