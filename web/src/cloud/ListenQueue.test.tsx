import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { MixItem } from '../api';
import { setFlags } from '../flags';
import { ListenQueue } from './ListenQueue';

/** T-20261204-6ddf: a later song's edit isn't known until its own transition out is planned, so
 * with song edits on the queue says its times are the songs as recorded. */

const mix = [1, 2, 3, 4, 5].map((id, position) => ({
  position, song_id: id, artist: 'Rex', title: `Song ${id}`, duration: 200 + id, bpm: 120, key: '8A', locked: false, seam: null,
})) as MixItem[];
const SAYS = 'Times are each song as recorded. An edit can make a song play shorter or longer.';

function queue() {
  return render(<ListenQueue mix={mix} now={{ position: 0 }} player={{ playFrom: async () => {} }} />);
}

afterEach(() => {
  cleanup();
  setFlags(null);
});

describe('the times in the queue', () => {
  it('say they are the songs as recorded when a song may play an edit', () => {
    setFlags({ 'planner.song_edits': true, 'cloud.brain': true });
    queue();
    expect(screen.getByText(SAYS)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Play from Song 3' })).toHaveTextContent('3:23');
  });

  it('say nothing more with song edits off', () => {
    setFlags({ 'planner.song_edits': false, 'cloud.brain': true });
    queue();
    expect(screen.queryByText(SAYS)).toBeNull();
    expect(screen.getByRole('button', { name: 'Play from Song 3' })).toHaveTextContent('3:23');
  });
});
