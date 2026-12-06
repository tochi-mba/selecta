import { afterEach, describe, expect, it } from 'vitest';
import type { CatalogueSong } from './deviceMusicRequest';
import { applyChange } from './outbox';
import type { Recipe, RecipeSong } from './recipeStore';
import { groupVersions, rememberGrouping } from './songVersions';

// T-20261124-0bde: the editor sends songs (ADR-0469 amendment 2). A recipe made before grouping may
// hold another version's id; an edit keeps that row's details and its chosen move, and writes the
// song's id back.

const song = (song_id: number, title: string): RecipeSong => ({ song_id, id: String(song_id), title, artist: 'Rex', duration: 200, sha256: `sha-${song_id}`, in_library: true, available_on: 1 });

afterEach(() => rememberGrouping(undefined, groupVersions([])));

describe('an edit of a mix made before songs were grouped', () => {
  it('keeps the version row as the song, with its move', () => {
    // 30 is another file of song 3
    rememberGrouping('ws', groupVersions([{ id: 1 }, { id: 2 }, { id: 3 }, { id: 30, duplicate_of: 3 }] as CatalogueSong[]));
    const recipe: Recipe = {
      mix_id: 'm', name: 'Old', number: 1, parent: null, revision: 'r1',
      songs: [song(1, 'One'), song(30, 'Three'), song(2, 'Two')],
      seams: [
        { into: 1, method: 'blend', bars: 8, basis: 'browser', intelligent: false, reason: '', settings: { move: 'echo_out' } },
        { into: 2, method: 'blend', bars: 8, basis: 'browser', intelligent: false, reason: '' },
      ],
    };
    // the editor shows [1, 3, 2]; the person removes the last song
    const next = applyChange(recipe, { songIds: [1, 3] }, [], 'r2');
    expect(next.songs.map((one) => [one.song_id, one.title, one.sha256])).toEqual([[1, 'One', 'sha-1'], [3, 'Three', 'sha-30']]);
    expect(next.seams[0].settings?.move).toBe('echo_out');
  });
});
