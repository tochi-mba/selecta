import { describe, expect, it } from 'vitest';
import { camelotOfKey, chromaKeyEdma, FLAT_KEY_CONFIDENCE } from './songKey';

// The device's key (audit D6): Python's `chroma_key_edma`, with its own confidence. The numbers
// below are Python's answers for the same profiles (selecta.analysis.key.chroma_key_edma); the
// device-analysis goldens hold whole songs to it as well.

describe('the song key as the Python fallback finds it', () => {
  it('names a clear major and a clear minor profile, as sure as a chroma key gets', () => {
    expect(chromaKeyEdma([1, 0.1, 0.5, 0.1, 0.8, 0.5, 0.1, 0.9, 0.1, 0.5, 0.1, 0.4])).toEqual({ key: 'C major', confidence: 0.82 });
    expect(chromaKeyEdma([0.7, 0.1, 0.4, 0.1, 0.8, 0.3, 0.1, 0.4, 0.2, 1.0, 0.1, 0.3])).toEqual({ key: 'A minor', confidence: 0.82 });
    expect(camelotOfKey('A minor')).toBe('8A');
  });

  it('gives a muddier profile the lower confidence Python gives it', () => {
    const profile = [0.6251, 0.8972, 0.7757, 0.2252, 0.3002, 0.8736, 0.0053, 0.8212, 0.7971, 0.4679, 0.303, 0.2784];
    expect(chromaKeyEdma(profile)).toEqual({ key: 'F minor', confidence: 0.605 });
  });

  it('answers C major at the floor for a profile with nothing in it', () => {
    expect(chromaKeyEdma(new Array(12).fill(0.5))).toEqual({ key: 'C major', confidence: FLAT_KEY_CONFIDENCE });
    expect(chromaKeyEdma(new Float32Array(12))).toEqual({ key: 'C major', confidence: FLAT_KEY_CONFIDENCE });
  });

  it('keeps every confidence within 0.15 and 0.82, at three places', () => {
    let seed = 11;
    const next = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (let trial = 0; trial < 200; trial += 1) {
      const { confidence } = chromaKeyEdma(Array.from({ length: 12 }, next));
      expect(confidence).toBeGreaterThanOrEqual(0.15);
      expect(confidence).toBeLessThanOrEqual(0.82);
      expect(Math.round(confidence * 1000) / 1000).toBe(confidence);
    }
  });
});
