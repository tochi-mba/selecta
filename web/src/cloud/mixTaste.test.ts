import { describe, expect, it } from 'vitest';
import { chooseSongs, songWeight, type PlayableSong } from './deviceMusicMixes';

// Browser mixes use the account's taste (GET /api/taste/summary): each song's prior orders a mix
// shorter than the library, the way the planner weighs it; without it, what rooms loved does.

const song = (id: number, title: string, artist = `Artist ${id}`): PlayableSong => ({ id, title, artist, duration: 200, playable: true });
const SONGS = [song(1, 'Alpha'), song(2, 'Bravo'), song(3, 'Charlie'), song(4, 'Delta')];

describe('browser mixes and the account’s taste', () => {
  it('takes favourites first and rests what is often skipped', () => {
    const taste = { priors: new Map([[4, 0.15], [1, -0.12]]), skipped: new Set([1]) };
    expect(chooseSongs(SONGS, 3, { taste })).toEqual([4, 2, 3]);
  });

  it('falls back to what rooms loved, then the title, without the taste', () => {
    const loved = new Map([[3, 2]]);
    expect(chooseSongs(SONGS, 3, { loved })).toEqual([3, 1, 2]);
    expect(songWeight(3, loved, null)).toBe(2);
    // the taste's priors already count what rooms loved, so they take its place
    expect(songWeight(3, loved, { priors: new Map(), skipped: new Set() })).toBe(0);
  });
});
