import { describe, expect, it } from 'vitest';
import { mayJoinWhileHidden, type Playback } from './requestWords';

const playback = (phase: string, audible: boolean): Playback => ({
  mix: [],
  player: { state: { phase } } as unknown as Playback['player'],
  onMix: () => undefined,
  audible,
});

describe('a room pick joins from the tab making the sound (T-20261125-4891)', () => {
  it('lets the hidden tab that is playing the music join a ready request', () => {
    expect(mayJoinWhileHidden(playback('playing', true), true)).toBe(true);
  });
  it('keeps a remote, a paused tab, or the flag off waiting as before', () => {
    expect(mayJoinWhileHidden(playback('playing', false), true)).toBe(false);
    expect(mayJoinWhileHidden(playback('paused', true), true)).toBe(false);
    expect(mayJoinWhileHidden(playback('playing', true), false)).toBe(false);
    expect(mayJoinWhileHidden(undefined, true)).toBe(false);
  });
});
