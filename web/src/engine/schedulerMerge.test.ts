import { describe, expect, it, vi } from 'vitest';
import { mergePlace } from './programmeMerge';
import { buildGraph } from './graph';
import { createScheduler, LEFT_THE_MIX, LoadedTrack, SeamProvider } from './scheduler';
import { createEngineStore } from './state';
import { bufferOfSeconds, FakeAudioContext, FakeBufferSourceNode, manualTimers, settle } from '../test/audio';

// cloud.live_merge: the mix changes under the playing song. The song plays on and is found again
// by its id; a planned next that is no longer next is taken back before it is heard and the right
// one planned; a transition already sounding plays out and the mix is merged from the song that
// came in; at the end of the mix it ends as it always has.

/** Song `id` lasts `10 * id` seconds, so a source tells which song it is by its length. */
const lengthOf = (id: number) => 10 * id;
const songOf = (source: FakeBufferSourceNode) => Math.round((source.buffer?.duration ?? 0) / 10);

/** A scheduler over fakes whose songs come from `order` as it is when each is loaded, as the
 * Cloud player's resolver reads its mix by position. */
const rig = (first: number[], options: { seam?: SeamProvider; planAhead?: boolean } = {}) => {
  const context = new FakeAudioContext();
  const graph = buildGraph(context as unknown as BaseAudioContext);
  const store = createEngineStore();
  const timers = manualTimers();
  const mix = { order: [...first] };
  const loads: number[] = [];
  const load = async (index: number): Promise<LoadedTrack> => {
    const id = mix.order[index];
    loads.push(id ?? -1);
    if (id === undefined) return { kind: 'missing' };
    return { kind: 'buffer', buffer: bufferOfSeconds(lengthOf(id)) as unknown as AudioBuffer, songId: id };
  };
  const scheduler = createScheduler({
    graph, store, load, timers, seam: options.seam,
    hold: async () => { await context.suspend(); },
    wake: async () => { await context.resume(); return true; },
    planAhead: () => options.planAhead ?? true,
  });
  /** Change the mix as the player's resolver sees it, then merge it in. */
  const change = (order: number[]) => {
    const before = mix.order;
    mix.order = [...order];
    return scheduler.merge!(order, before);
  };
  const sourcesOf = (id: number) => context.madeSources.filter((source) => songOf(source) === id);
  return { context, store, timers, scheduler, mix, loads, change, sourcesOf };
};

/** Start the song at `index` and let the plan for the next one land. */
async function playing(made: ReturnType<typeof rig>, index: number) {
  await made.scheduler.start(index, 0, true);
  made.context.advance(1.5);
  made.timers.tick();
  await settle();
}

describe('where the playing song stands after a change', () => {
  it('is found by its id nearest its old place, or plays out where it was', () => {
    expect(mergePlace([1, 3, 4], { songId: 3, index: 2 })).toEqual({ index: 1, detached: false, next: 2 });
    // removed: the song that slid into its place comes next
    expect(mergePlace([1, 3, 4], { songId: 2, index: 1 })).toEqual({ index: 1, detached: true, next: 1 });
    // removed with songs before it: its place is just after the nearest one still there
    expect(mergePlace([4, 5], { songId: 3, index: 2 }, [1, 2, 3, 4, 5])).toEqual({ index: 0, detached: true, next: 0 });
    expect(mergePlace([1, 9, 4], { songId: 3, index: 1 }, [1, 3, 4])).toEqual({ index: 1, detached: true, next: 1 });
    expect(mergePlace([1, 2], { songId: undefined, index: 0 })).toBeNull();
  });
});

describe('merging a changed mix into what plays (cloud.live_merge)', () => {
  it('a cut after the playing song takes the planned next back before it is heard and plans the new next', async () => {
    const made = rig([1, 2, 3, 4]);
    await playing(made, 1);
    const [three] = made.sourcesOf(3);
    expect(three.started).toHaveLength(1);
    const outcome = made.change([1, 2, 4]);
    expect(outcome).toMatchObject({ index: 1, detached: false, next: 2, kept: false, held: false });
    await settle();
    // song 3 never sounds; song 4 is planned in its place, and song 2 plays on untouched
    expect(three.stopped.length).toBeGreaterThan(0);
    const [four] = made.sourcesOf(4);
    expect(four.started).toHaveLength(1);
    const [two] = made.sourcesOf(2);
    expect(two.started).toHaveLength(1);
    expect(two.stopped.at(-1)).toBeGreaterThanOrEqual(two.started[0].when + lengthOf(2));
    expect(made.scheduler.position()).toMatchObject({ index: 1, songId: 2 });
    expect(made.scheduler.clock?.()?.next?.index).toBe(2);
    expect(made.store.get().phase).toBe('playing');
  });

  it('a cut before the playing song moves its place and keeps the planned next', async () => {
    const made = rig([1, 2, 3, 4]);
    await playing(made, 2);
    const sources = made.context.madeSources.length;
    expect(made.change([2, 3, 4])).toMatchObject({ index: 1, next: 2, kept: true });
    await settle();
    expect(made.context.madeSources).toHaveLength(sources);
    expect(made.scheduler.position()).toMatchObject({ index: 1, songId: 3 });
    expect(made.scheduler.clock?.()?.next?.index).toBe(2);
    // the hand-over lands on song 4 at its new place
    made.context.advance(lengthOf(3));
    made.timers.tick();
    expect(made.scheduler.position()).toMatchObject({ index: 2, songId: 4 });
  });

  it('a playing song that was removed plays out, and the song that took its place comes next on a plain fade', async () => {
    const seam = vi.fn(async () => null) as unknown as SeamProvider;
    const made = rig([1, 2, 3, 4], { seam });
    await playing(made, 1);
    const asked = vi.mocked(seam).mock.calls.length;
    // song 2 and the planned song 3 both go: song 4 slid into song 2's place
    expect(made.change([1, 4])).toMatchObject({ index: 1, detached: true, next: 1, kept: false });
    await settle();
    expect(made.scheduler.position()).toMatchObject({ index: 1, songId: 2, detached: true });
    const [two] = made.sourcesOf(2);
    expect(two.started).toHaveLength(1);
    expect(made.sourcesOf(4)).toHaveLength(1);
    // a seam listed in the mix leads from another song: no seam is asked for, the fade plays
    expect(vi.mocked(seam).mock.calls.length).toBe(asked);
    expect(made.scheduler.lastTransition()).toMatchObject({ kind: 'fallback_fade', reason: LEFT_THE_MIX });
    made.context.advance(lengthOf(2));
    made.timers.tick();
    expect(made.scheduler.position()).toMatchObject({ index: 1, songId: 4 });
    expect(made.scheduler.position()?.detached).toBeUndefined();
  });

  it('a playing song removed with its planned next still next keeps that plan', async () => {
    const made = rig([1, 2, 3, 4]);
    await playing(made, 1);
    const sources = made.context.madeSources.length;
    expect(made.change([1, 3, 4])).toMatchObject({ index: 1, detached: true, next: 1, kept: true });
    expect(made.context.madeSources).toHaveLength(sources);
    made.context.advance(lengthOf(2));
    made.timers.tick();
    expect(made.scheduler.position()).toMatchObject({ index: 1, songId: 3 });
  });

  it('mid-crossfade the transition plays out, then the mix is merged from the song that came in', async () => {
    const made = rig([1, 2, 3, 4]);
    await playing(made, 1);
    const [three] = made.sourcesOf(3);
    const at = three.started[0].when;
    // the boundary crossfade into song 3 has begun
    made.context.advance(at - made.context.currentTime - 0.01);
    expect(made.change([1, 2, 4])).toMatchObject({ index: 1, held: true });
    await settle();
    expect(three.stopped).toHaveLength(0);
    expect(made.sourcesOf(4)).toHaveLength(0);
    // once song 3 is in, it stands where it was, out of the mix, and song 4 comes next
    made.context.advance(0.05);
    made.timers.tick();
    await settle();
    expect(made.scheduler.position()).toMatchObject({ index: 2, songId: 3, detached: true });
    made.context.advance(1.5);
    made.timers.tick();
    await settle();
    expect(made.sourcesOf(4)).toHaveLength(1);
    expect(made.scheduler.clock?.()?.next?.index).toBe(2);
  });

  it('at the end of the mix it ends as it always has', async () => {
    const made = rig([1, 2, 3]);
    await playing(made, 1);
    const [three] = made.sourcesOf(3);
    expect(made.change([1, 2])).toMatchObject({ index: 1, next: 2, kept: false });
    await settle();
    expect(three.stopped.length).toBeGreaterThan(0);
    expect(made.loads.at(-1)).toBe(-1);
    made.context.advance(lengthOf(2));
    made.timers.tick();
    expect(made.store.get().phase).toBe('idle');
  });

  it('a song added after the last one is planned, so the mix no longer ends there', async () => {
    const made = rig([1, 2]);
    await playing(made, 1);
    expect(made.loads.at(-1)).toBe(-1);
    made.change([1, 2, 3]);
    await settle();
    expect(made.sourcesOf(3)).toHaveLength(1);
  });

  it('with nothing playing, or no song id to find, nothing is merged', async () => {
    const made = rig([1, 2]);
    expect(made.change([2, 1])).toBeNull();
  });
});
