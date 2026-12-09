import { describe, expect, it } from 'vitest';
import { artistTokens, betterUploadCandidate, isMixedTitle, normalizeTitle, sameSong } from './songMatch';

describe('songMatch deduplication rules', () => {
  it('handles case, accents, punctuation, in/ing, and feat/version suffixes', () => {
    expect(normalizeTitle('FATÚMATA')).toBe('fatumata');
    expect(normalizeTitle("Rockin' Around The Christmas Tree (Single Version)")).toBe(
      'rocking around the christmas tree',
    );
    expect(normalizeTitle('Rocking Around the Christmas Tree')).toBe('rocking around the christmas tree');
    expect(normalizeTitle("Mustard - Ballin' (with Roddy Ricch)")).toBe('mustard balling');
    expect(normalizeTitle('039. Asake - Active (Official Video)')).toBe('asake active');
    expect(normalizeTitle('Active (Remix)')).toBe('active remix');
  });

  it('detects (Mixed) and [Mixed] without confusing Remix', () => {
    expect(isMixedTitle('1 02 Laho II (Mixed)')).toBe(true);
    expect(isMixedTitle('99 (feat. Daecolm) [Mixed]')).toBe(true);
    expect(isMixedTitle('Active (Remix)')).toBe(false);
    expect(isMixedTitle('Active')).toBe(false);
  });

  it('matches swapped collaborators, Unknown Artist, and symbol-only artists', () => {
    expect(
      sameSong(
        { title: 'Laho II (Mixed)', artist: 'Burna Boy & Shallipopi', duration_s: 150 },
        { title: 'LAHO II', artist: 'SHALLIPOPI & BURNA BOY', duration_s: 210 },
      ),
    ).toBe(true);

    expect(
      sameSong(
        { title: 'Adekunle Gold - Call on Me', artist: 'Unknown Artist', duration_s: 190 },
        { title: 'Call on Me (Official Audio)', artist: 'ADEKUNLE GOLD', duration_s: 191 },
      ),
    ).toBe(true);

    expect(artistTokens('¥$')).toEqual(['¥$']);
    expect(
      sameSong(
        { title: 'CARNIVAL', artist: '¥$, Kanye West' },
        { title: 'Carnival', artist: '¥$' },
      ),
    ).toBe(true);
  });

  it('keeps distinct versions and distinct artists separate', () => {
    expect(
      sameSong(
        { title: 'Active', artist: 'Asake', duration_s: 185 },
        { title: 'Active (Remix)', artist: 'Asake', duration_s: 185 },
      ),
    ).toBe(false);

    expect(
      sameSong(
        { title: 'Amen', artist: 'Asake', duration_s: 180 },
        { title: 'Amen', artist: 'Shaboozey & Jelly Roll', duration_s: 180 },
      ),
    ).toBe(false);
  });

  it('prioritizes non-mixed > mixed, lossless > lossy, larger > smaller', () => {
    const mixedFlac = { title: 'Holy Ghost (Mixed)', artist: 'Omah Lay', fileName: '1 12 HOLY GHOST (Mixed).flac', size: 10_000 };
    const cleanMp3 = { title: 'Holy Ghost', artist: 'Omah Lay', fileName: 'Holy Ghost.mp3', size: 3_000 };
    const cleanFlac = { title: 'Holy Ghost', artist: 'Omah Lay', fileName: 'Holy Ghost.flac', size: 8_000 };

    expect(betterUploadCandidate(cleanMp3, mixedFlac)).toBeLessThan(0);
    expect(betterUploadCandidate(cleanFlac, cleanMp3)).toBeLessThan(0);
  });
});
