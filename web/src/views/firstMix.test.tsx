import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixItem, Request, VibeCard } from '../api';
import { noteHandoffHeard, resetHandoffHeard } from '../audio/handoffHeard';
import { accountOrderPlanner } from '../cloud/accountOrder';
import { forgetAccountMeasured } from '../cloud/accountFacts';
import { DEFAULT_STEERING } from '../cloud/recipeStore';
import { setFlags } from '../flags';
import { SetPlayer } from '../player';
import { fakeBackend, songs, status } from '../test/backend';
import { recapOf, resetFirstListenForTests, watchFirstListen, type HeardBlend } from './firstListen';
import { Mixes } from './Mixes';
import { Now } from './Now';

/** T-20261126-aa2d: only a member's very first mix asks the planner to open on a strong hand-off,
 * and the planner's own scores are what the recap reads. */

const pick: VibeCard = { key: 'pick', name: 'SelectaDJ’s pick', group: '', family: null, blurb: 'A pick', songs: 40, ready: true, needs: 0, artists: ['Someone'], tempo: [100, 124], moves: 'Blends', seconds: 3900 };
const built = (seams?: { from: number; to: number; score: number }[]) => ({ mix: songs(undefined, undefined), name: 'SelectaDJ’s pick', can_undo: false, count: 3, ...(seams ? { first_listen: { seams } } : {}) });
const heard = (from: number): HeardBlend => ({ fromIndex: from, intoIndex: from + 1, fromSongId: from + 1, intoSongId: from + 2 });

function makeAMix(mix: MixItem[] = [], startedAMix = false) {
  const player = new SetPlayer(() => mix, () => {});
  vi.spyOn(player, 'playFrom').mockResolvedValue(undefined);
  render(
    <Mixes status={status()} mix={mix} mixName="" canUndo={false} refreshMix={() => {}} setMixData={() => {}} refreshStatus={() => {}}
      player={player} now={player.state} setView={() => {}} notify={() => {}} stage={false} toggleStage={() => {}} startedAMix={startedAMix} />,
  );
}

const builds = (calls: { method: string; path: string }[]) => calls.filter((call) => call.method === 'POST' && call.path.startsWith('/vibes/pick/build')).map((call) => call.path);
/** Press Play on SelectaDJ's pick, once its card has loaded. */
const play = async () => {
  const quick = within(screen.getByRole('region', { name: 'Listen now, shape later' }));
  await waitFor(() => expect(quick.getByRole('button', { name: 'Play' })).toBeEnabled());
  fireEvent.click(quick.getByRole('button', { name: 'Play' }));
};

beforeEach(() => {
  window.localStorage.clear();
  resetHandoffHeard();
  resetFirstListenForTests();
  watchFirstListen();
});
afterEach(() => {
  vi.unstubAllGlobals();
  setFlags(null);
  forgetAccountMeasured();
  resetFirstListenForTests();
  window.localStorage.clear();
});

describe('a member’s first mix (mixes.first_peak)', () => {
  it('asks for a first build once, and keeps the planner’s scores for the recap', async () => {
    const calls = fakeBackend({ 'GET /vibes': [pick], 'POST /vibes/pick/build': built([{ from: 1, to: 2, score: 0.3 }, { from: 2, to: 3, score: 0.8 }]) });
    makeAMix();
    await play();
    await waitFor(() => expect(builds(calls)).toEqual(['/vibes/pick/build?count=12&first=true']));
    await waitFor(() => expect(recapOf(songs(undefined, undefined), [heard(0), heard(1)]).best).toEqual({ from: 'Song 2', into: 'Song 3', by: 'planner' }));
    // the device has now started a mix: the next build is an ordinary one
    expect(window.localStorage.getItem('selecta.startedAMix')).toBe('1');
  });

  it('asks an ordinary build when it is not the first mix: a mix exists, one was started before, or the account has saved mixes', async () => {
    for (const given of [{ mix: songs(undefined) }, { kept: true }, { saved: true }] as { mix?: MixItem[]; kept?: boolean; saved?: boolean }[]) {
      window.localStorage.clear();
      if (given.kept) window.localStorage.setItem('selecta.startedAMix', '1');
      const calls = fakeBackend({ 'GET /vibes': [pick], 'POST /vibes/pick/build': built() });
      makeAMix(given.mix ?? [], given.saved === true);
      await play();
      await waitFor(() => expect(builds(calls)).toEqual(['/vibes/pick/build?count=12']));
      cleanup();
    }
  });

  it('with the flag off the first build is asked for exactly as before', async () => {
    setFlags({ 'mixes.first_peak': false });
    const calls = fakeBackend({ 'GET /vibes': [pick], 'POST /vibes/pick/build': built() });
    makeAMix();
    await play();
    await waitFor(() => expect(builds(calls)).toEqual(['/vibes/pick/build?count=12']));
  });
});

describe('the account planner’s scores (Cloud)', () => {
  it('are kept from the order it answers, so a blend it planned can be called the strongest', async () => {
    setFlags({ 'cloud.brain': true, 'cloud.device_analysis': true });
    const ids = [1, 2, 3, 4, 5, 6];
    const request = (async <T,>(path: string, init?: RequestInit): Promise<T> => {
      if ((init?.method ?? 'GET') === 'GET' && path.startsWith('/song-facts?')) return { songs: ids.map((song_id) => ({ song_id, implementation: 'web-dsp-1', source: 'device' })) } as T;
      if (path === '/planning/order') return { order: ids, steps: [{ from: 1, to: 2, score: 0.9 }, { from: 2, to: 3, score: 0.2 }, { from: 3, to: 4 }] } as T;
      throw new Error(`unexpected ${path}`);
    }) as Request;
    const order = await accountOrderPlanner(request, 'ws')(ids, { start: null, end: null, steering: DEFAULT_STEERING });
    expect(order).toEqual(ids);
    const mix = songs(undefined, undefined, undefined);
    expect(recapOf(mix, [heard(0), heard(1), heard(2)]).best).toEqual({ from: 'Song 1', into: 'Song 2', by: 'planner' });
  });
});

describe('the first blend on Listen (T-20261129-0765)', () => {
  const mix = songs(undefined, undefined).slice(0, 2);

  function listen(seamAt: number | null) {
    fakeBackend({ 'GET /songs/1': { id: 1, artist: 'A', title: 'Song 1', duration: 20, bpm: 120, key: '8A', peaks: [], bar_times: [0, 8, 16], beat_times: [0, 2, 4, 6], beats_per_bar: 4, sections: [], lines: [] } });
    const player = new SetPlayer(() => mix, () => {});
    const skip = vi.spyOn(player, 'skip').mockResolvedValue(undefined);
    const now = { ...player.state, phase: 'playing' as const, position: 0, songTime: 2, duration: 20, seamAt };
    const view = render(
      <Now status={status()} mix={mix} mixName="Test mix" canUndo={false} refreshMix={() => {}} setMixData={() => {}} refreshStatus={() => {}}
        player={player} now={now} setView={() => {}} notify={() => {}} stage={false} toggleStage={() => {}} />,
    );
    return { skip, view };
  }

  it('is offered on the jump button once it is ready, and jumps only when pressed', () => {
    const { skip } = listen(12);
    const jump = screen.getByRole('button', { name: 'Jump to your first blend' });
    expect(skip).not.toHaveBeenCalled();
    fireEvent.click(jump);
    expect(skip).toHaveBeenCalledTimes(1);
  });

  it('is the ordinary jump before it is ready, after a blend was heard, and with the flag off', () => {
    const ordinary = (seamAt: number | null) => {
      const { view } = listen(seamAt);
      expect(screen.getByRole('button', { name: 'Jump to the transition' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Jump to your first blend' })).toBeNull();
      view.unmount();
    };
    ordinary(null);
    noteHandoffHeard({ fromIndex: 0, intoIndex: 1 });
    ordinary(12);
    resetFirstListenForTests();
    window.localStorage.clear();
    watchFirstListen();
    setFlags({ 'mixes.first_peak': false });
    ordinary(12);
  });
});
