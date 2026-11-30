import { describe, expect, it } from 'vitest';
import { CLOUD_TRANSITION_WHY, cloudWhy, type ClipLink } from './cloudSeams';
import { seamWords } from './hosted/hostedWords';

// The key-moved blend (cloud.key_moved_blend, src/selecta/planner_core/recipes/key_move.py): the
// cloud studio's clip answer says what the move did (hosted_pairs._key_move), and the seam info and
// an uploaded-music mix's track list say it plainly. Every other transition reads as before.

const WORDS = 'WITH YOU plays 5 semitones lower while they overlap, then is back in its own key once FRE$H has gone';
const CLIP: ClipLink = {
  url: 'https://r2.test/clip', sha256: 'c'.repeat(64), a_source_start: 150, b_source_end: 20, seconds: 40, sample_rate: 44_100,
  switch_at: 30, b_warp: null,
};

describe('a key-moved blend made in the cloud', () => {
  it('says where it was made and what it did to the incoming song, as one sentence each', () => {
    expect(cloudWhy(CLIP)).toBe(CLOUD_TRANSITION_WHY);
    expect(cloudWhy({ ...CLIP, key_move: null })).toBe(CLOUD_TRANSITION_WHY);
    expect(cloudWhy({ ...CLIP, key_move: { semitones: -5, words: '  ' } })).toBe(CLOUD_TRANSITION_WHY);
    expect(cloudWhy({ ...CLIP, key_move: { semitones: -5, words: WORDS } })).toBe(`Prepared in your cloud library. ${WORDS}.`);
    expect(cloudWhy({ ...CLIP, key_move: { semitones: -5, words: `${WORDS}.` } })).toBe(`Prepared in your cloud library. ${WORDS}.`);
    expect(cloudWhy({ ...CLIP, key_move: { semitones: 2, words: 'the next song plays 2 semitones higher' } })).toBe('Prepared in your cloud library. The next song plays 2 semitones higher.');
  });

  it('says the move in an uploaded-music mix’s track list, and only for a made one', () => {
    const made = { index: 0, state: 'ready', planned_move: null, move: 'bass_swap_blend', passed: true };
    expect(seamWords(made).words).toBe('Blend into the next song');
    expect(seamWords({ ...made, key_move: { semitones: -5, words: WORDS } }).words).toBe(`Blend into the next song: ${WORDS}`);
    expect(seamWords({ ...made, passed: false, key_move: { semitones: -5, words: `${WORDS}.` } }).words).toBe(`Blend into the next song: ${WORDS} (a near miss on its checks)`);
    expect(seamWords({ ...made, state: 'running', key_move: { semitones: -5, words: WORDS } }).words).toBe('Blend: rendering now');
  });
});
