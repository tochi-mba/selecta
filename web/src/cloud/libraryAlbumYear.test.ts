import { afterEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { libraryPage, type CatalogueSong } from './deviceMusicRequest';

// library.album_year (T-20261125-fc01): the Library sorts by album and by year from the files' own
// tags, a search finds a year, and each row carries its album and year.

const song = (id: number, title: string, extra: Partial<CatalogueSong> = {}): CatalogueSong => ({ id, title, artist: 'Rex', available_on: 1, ...extra });
const SONGS = [
  song(1, 'Zulu', { album: 'Beta', release_year: 2001 }),
  song(2, 'Alpha', { album: 'Alpha', release_year: 1999 }),
  song(3, 'Mike'),
  song(4, 'Kilo', { album: 'Alpha', release_year: 2001 }),
];
const ids = (search: string) => libraryPage(SONGS, new URLSearchParams(search)).songs.map((one) => one.id);

afterEach(() => setFlags(null));

describe('album and year in the Library', () => {
  it('sorts by album then title, and by year oldest first, songs without either last', () => {
    expect(ids('sort=album')).toEqual([2, 4, 1, 3]);
    expect(ids('sort=year')).toEqual([2, 4, 1, 3]);
  });

  it('finds a year by search and puts album and year on the row', () => {
    expect(ids('q=1999')).toEqual([2]);
    const row = libraryPage(SONGS, new URLSearchParams('sort=album')).songs[0];
    expect([row.album, row.year]).toEqual(['Alpha', 1999]);
  });

  it('off, sorts by title as before and the rows name no album or year', () => {
    setFlags({ 'library.album_year': false });
    expect(ids('sort=year')).toEqual([2, 4, 3, 1]);
    expect(ids('q=1999')).toEqual([]);
    expect('album' in libraryPage(SONGS, new URLSearchParams()).songs[0]).toBe(false);
  });
});
