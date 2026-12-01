import { act, cleanup, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixData, Request } from '../api';
import { setFlags } from '../flags';
import { CURRENT_MIX_EVENT, type AccountTurn } from './currentMix';
import { mergedNext, mixUpdatedWords, remapByIndex, remapRecord, useLiveMerge } from './liveMerge';
import type { RecipeStore } from './recipeStore';
import { useAccountMix } from './useAccountMix';

const toasts = vi.hoisted(() => ({ shown: [] as { message: string; options: { undo?: () => unknown } }[] }));
vi.mock('../ui/toasts', () => ({
  showToast: (message: string, options: { undo?: () => unknown } = {}) => { toasts.shown.push({ message, options }); return 1; },
}));

// cloud.live_merge in the Cloud player: a changed order reaches the speaker's engine with the
// order it played from, what is kept by position follows each song, and a change another device
// or Lucy makes to the mix that plays is merged in with a short note instead of a new-mix offer.

beforeEach(() => { toasts.shown.length = 0; setFlags({ 'cloud.brain': true, 'cloud.account_mixes': true }); });
afterEach(() => { cleanup(); setFlags(null); });

const items = (ids: number[]) => ids.map((song_id, position) => ({ position, song_id, artist: `Artist ${song_id}`, title: `Title ${song_id}`, duration: 200 })) as MixData['mix'];

describe('what follows each song to its new place', () => {
  it('kept positions and planned seams move with their songs', () => {
    const kept = new Map([[0, 'a'], [1, 'b'], [2, 'c']]);
    expect([...remapByIndex(kept, [1, 2, 3], [2, 3])]).toEqual([[0, 'b'], [1, 'c']]);
    const record = { fromIndex: 1, toIndex: 2, pair: [2, 3] as const };
    expect(remapRecord(record, [2, 3])).toEqual({ fromIndex: 0, toIndex: 1, pair: [2, 3] });
    // no longer next to each other: left as it was, and the player's pair check drops it
    expect(remapRecord(record, [2, 9, 3])).toBe(record);
  });

  it('names the next song after a merge', () => {
    expect(mergedNext(items([1, 3, 4]), { songId: 3, index: 2 }, [1, 2, 3, 4])?.song_id).toBe(4);
    expect(mergedNext(items([1, 4]), { songId: 2, index: 1 }, [1, 2, 3, 4])?.song_id).toBe(4);
    expect(mixUpdatedWords({ artist: 'Burna Boy', title: 'Last Last' })).toBe('Mix updated. Next: Burna Boy - Last Last');
    expect(mixUpdatedWords(null)).toBe('Mix updated.');
  });
});

describe('the player merges each changed order into the speaker', () => {
  const mount = (first: number[]) => {
    const told: string[] = [];
    const speaker = { merge: vi.fn(() => { told.push('speaker'); }) };
    const cloud = { mixChanged: vi.fn(() => { told.push('cloud'); }) };
    const held = { current: new Map<number, unknown>([[0, 'one'], [1, 'two']]) };
    const sources = { current: new Map<number, unknown>([[1, 'device']]) };
    const setSeams = vi.fn();
    const hook = renderHook(({ mix }) => useLiveMerge({ mix, speaker, held, sources, setSeams, cloud }), { initialProps: { mix: items(first) } });
    return { hook, speaker, cloud, told, held, sources, setSeams };
  };

  it('tells the speaker the new order and the one it played from', () => {
    const { hook, speaker, told, held, sources, setSeams } = mount([1, 2, 3]);
    expect(speaker.merge).not.toHaveBeenCalled();
    hook.rerender({ mix: items([2, 3]) });
    expect(speaker.merge).toHaveBeenCalledWith([2, 3], [1, 2, 3]);
    // the cloud studio hears first, so the plan the merge makes waits for the new mix's seams
    expect(told).toEqual(['cloud', 'speaker']);
    expect([...held.current]).toEqual([[0, 'two']]);
    expect([...sources.current]).toEqual([[0, 'device']]);
    expect(setSeams).toHaveBeenCalledTimes(1);
    // the same order again changes nothing
    hook.rerender({ mix: items([2, 3]) });
    expect(speaker.merge).toHaveBeenCalledTimes(1);
  });

  it('with the flag off, nothing is merged and nothing moves', () => {
    setFlags({ 'cloud.live_merge': false });
    const { hook, speaker, cloud, held } = mount([1, 2, 3]);
    hook.rerender({ mix: items([2, 3]) });
    expect(speaker.merge).not.toHaveBeenCalled();
    expect(cloud.mixChanged).not.toHaveBeenCalled();
    expect([...held.current]).toEqual([[0, 'one'], [1, 'two']]);
  });
});

describe('a change to the mix that plays reaches the speaker (mix.current keep_playing)', () => {
  const turn = (order: string, at: number, more: Partial<AccountTurn> = {}): AccountTurn => ({ account: true, order, songs: order.split(',').length, name: 'Friday', updated_at: at, updated_by_device_name: 'Phone', ...more });
  const say = (value: unknown) => act(() => { window.dispatchEvent(new CustomEvent(CURRENT_MIX_EVENT, { detail: value })); });

  function Harness({ request, setMixData, held }: { request: Request; setMixData: (data: MixData) => void; held: () => string }) {
    const recipes = { current: () => 'recipe-1', setCurrent: vi.fn(), read: vi.fn() } as unknown as RecipeStore;
    const mix = useAccountMix({
      recipes, request, refreshMix: vi.fn(), setMixData, audibleHere: true, playHere: vi.fn(), askToPlay: vi.fn(), heldOrder: held,
      ownDevice: () => 'this-device', playing: () => ({ songId: 2, index: 1 }),
    });
    return <>{mix.banner}</>;
  }

  function shown() {
    const order = { now: '1,2,3,4' };
    const changed: MixData = { mix: items([1, 2, 4]), name: 'Friday', can_undo: true };
    const undone: MixData = { mix: items([1, 2, 3, 4]), name: 'Friday', can_undo: false };
    const request = vi.fn(async (path: string) => (path === '/mix/undo' ? undone : changed)) as unknown as Request;
    const setMixData = vi.fn((data: MixData) => { order.now = data.mix.map((item) => item.song_id).join(','); });
    render(<Harness request={request} setMixData={setMixData} held={() => order.now} />);
    return { request, setMixData, order };
  }

  it('Lucy’s change is merged into the music with a short note naming the next song, and Undo', async () => {
    const { request, setMixData } = shown();
    say(turn('1,2,4', 10, { origin: 'lucy', keep_playing: true }));
    await waitFor(() => expect(setMixData).toHaveBeenCalledWith(expect.objectContaining({ can_undo: true })));
    expect(screen.queryByTestId('new-mix-arrived')).toBeNull();
    expect(request).toHaveBeenCalledWith('/mix');
    expect(toasts.shown.at(-1)?.message).toBe('Mix updated. Next: Artist 4 - Title 4');
    await act(async () => { await toasts.shown.at(-1)?.options.undo?.(); });
    expect(request).toHaveBeenCalledWith('/mix/undo', { method: 'POST' });
    expect(setMixData).toHaveBeenLastCalledWith(expect.objectContaining({ can_undo: false }));
  });

  it('an Undo heard from elsewhere is merged too, with no Undo of its own', async () => {
    const { setMixData } = shown();
    say(turn('1,2,4', 10, { origin: 'undo', keep_playing: true }));
    await waitFor(() => expect(setMixData).toHaveBeenCalled());
    expect(toasts.shown.at(-1)?.options.undo).toBeUndefined();
  });

  it('a change this device made itself is not announced to it', async () => {
    const { request } = shown();
    say(turn('1,2,4', 10, { origin: 'device', keep_playing: true, updated_by_device_id: 'this-device' }));
    await act(async () => { await Promise.resolve(); });
    expect(request).not.toHaveBeenCalled();
    expect(toasts.shown).toHaveLength(0);
  });

  it('a whole new mix from another device is still offered', async () => {
    const { request } = shown();
    say(turn('7,8', 10, { origin: 'device', keep_playing: false }));
    expect(await screen.findByTestId('new-mix-arrived')).toHaveTextContent('Phone made a new mix.');
    expect(request).not.toHaveBeenCalled();
  });

  it('while the speaker keeps a mix it chose over a new one, an edit of the new one is offered, not merged', async () => {
    const { request } = shown();
    say(turn('7,8', 10));
    await act(async () => { (await screen.findByRole('button', { name: 'Keep playing' })).click(); });
    say(turn('7,8,9', 11, { origin: 'lucy', keep_playing: true }));
    expect(await screen.findByTestId('new-mix-arrived')).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });

  it('with the flag off, a change marked keep_playing is offered as a new mix, as before', async () => {
    setFlags({ 'cloud.brain': true, 'cloud.account_mixes': true, 'cloud.live_merge': false });
    const { request } = shown();
    say(turn('1,2,4', 10, { origin: 'lucy', keep_playing: true }));
    expect(await screen.findByTestId('new-mix-arrived')).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });
});
