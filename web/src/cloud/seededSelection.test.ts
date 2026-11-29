import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { MixData, Request } from '../api';
import { setFlags } from '../flags';
import { forgetAccountMeasured } from './accountFacts';
import { accountIdeas } from './accountIdeas';
import { accountOrderPlanner } from './accountOrder';
import { CloudError } from './api';
import { mixFamily, type PlayableSong } from './deviceMusicMixes';
import { DEFAULT_STEERING, recipeStore } from './recipeStore';

function buildFixture(reverseTitles = false) {
  // 80-song library: opener (id 1), best musical follow-ups (ids 75..80) named "ZZZ ..."
  // (or "AAA ..." when reverseTitles=true) so alphabetical truncation would NEVER see them.
  const songs: PlayableSong[] = Array.from({ length: 80 }, (_, idx) => {
    const id = idx + 1;
    if (id === 1) return { id, title: 'Opener Track', artist: 'DJ', duration: 210, playable: true };
    const isMatch = id >= 75;
    const prefix = isMatch ? (reverseTitles ? 'AAA' : 'ZZZ') : (reverseTitles ? 'ZZZ' : 'AAA');
    return { id, title: `${prefix} Track ${String(id).padStart(3, '0')}`, artist: 'Artist', duration: 210, playable: true };
  });
  return songs;
}

function makePlannerCloud(
  songs: PlayableSong[],
  opts: { measured?: number[]; failWith?: Error; delayMs?: number } = {},
) {
  const measured = opts.measured ?? songs.map((s) => s.id);
  const postedOrders: Record<string, unknown>[] = [];
  const createdRecipes: number[][] = [];
  let savedMix: { mix_id: string; name: string; revision: string; number: number; songs: { song_id: number; id: string; title: string; artist: string; duration: number; sha256: null; in_library: boolean; available_on: number }[]; seams: [] } | null = null;

  const cloud = (async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined;
    if (method === 'GET' && path.startsWith('/song-facts?')) {
      return { songs: measured.map((song_id) => ({ song_id, implementation: 'web-dsp-1', source: 'device' })) } as T;
    }
    if (method === 'POST' && path === '/planning/order') {
      postedOrders.push(body!);
      if (opts.delayMs) await new Promise((resolve) => setTimeout(resolve, opts.delayMs));
      if (opts.failWith) throw opts.failWith;
      const pool = (body!.songs as number[]) ?? songs.map((s) => s.id);
      const start = (body!.start as number | undefined) ?? pool[0];
      const end = body!.end as number | undefined;
      // Musical planner picks high IDs (75..80 = musical matches), ignoring titles completely.
      const musical = pool.filter((id) => id !== start && id !== end).sort((a, b) => b - a);
      const count = Number(body!.count ?? 12);
      const middle = musical.slice(0, Math.max(0, count - 1 - (end ? 1 : 0)));
      const order = [start, ...middle, ...(end && end !== start ? [end] : [])];
      return { idea: body!.idea, name: 'Pick', order } as T;
    }
    if (method === 'POST' && path === '/local-media/recipes') {
      const ids = body!.song_ids as number[];
      createdRecipes.push(ids);
      savedMix = {
        mix_id: `mix-${createdRecipes.length}`,
        name: String(body!.name),
        revision: `r${createdRecipes.length}`,
        number: createdRecipes.length,
        songs: ids.map((id) => {
          const found = songs.find((s) => s.id === id);
          return { song_id: id, id: String(id), title: found?.title ?? `Song ${id}`, artist: found?.artist ?? 'DJ', duration: 210, sha256: null, in_library: true, available_on: 1 };
        }),
        seams: [],
      };
      return { mix: savedMix } as T;
    }
    if (method === 'GET' && path.startsWith('/local-media/recipes/')) {
      return { mix: savedMix } as T;
    }
    throw new Error(`unexpected ${method} ${path}`);
  }) as Request;

  return { cloud, postedOrders, createdRecipes };
}

beforeEach(() => {
  forgetAccountMeasured();
  setFlags({ 'cloud.brain': true, 'cloud.device_analysis': true });
});

afterEach(() => {
  setFlags(null);
  localStorage.clear();
});

describe('Phase 1: seeded song selection from Library and Make a Mix', () => {
  it('passes the full 80-song library to the planner for Start a mix from this song and is rename-invariant', async () => {
    const run = async (reverseTitles: boolean) => {
      forgetAccountMeasured();
      localStorage.clear();
      const songs = buildFixture(reverseTitles);
      const { cloud, postedOrders } = makePlannerCloud(songs);
      const store = recipeStore(cloud, 'ws-seed');
      const family = mixFamily(
        store,
        async () => songs,
        undefined,
        undefined,
        undefined,
        accountOrderPlanner(cloud, 'ws-seed'),
        undefined,
        accountIdeas(cloud, 'ws-seed'),
      );
      const made = await family.answer('POST', '/vibes/pick/build', new URLSearchParams('start=1&count=8')) as MixData;
      return { ids: made.mix.map((item) => item.song_id), posted: postedOrders[0] };
    };

    const normal = await run(false);
    const renamed = await run(true);
    // Planner received ALL 80 songs (not a 20-song alphabetical shortlist).
    expect((normal.posted.songs as number[]).length).toBe(80);
    // Opener pinned first, followed by ZZZ musical matches (80, 79, 78, ...), NOT AAA tracks!
    expect(normal.ids).toEqual([1, 80, 79, 78, 77, 76, 75, 74]);
    // Renaming all titles produces the EXACT same musical selection.
    expect(renamed.ids).toEqual(normal.ids);
  });

  it('pins the chosen ending while selecting companions musically', async () => {
    const songs = buildFixture(false);
    const { cloud } = makePlannerCloud(songs);
    const store = recipeStore(cloud, 'ws-end');
    store.setSteering({ ...DEFAULT_STEERING, target: '42', target_label: 'AAA Track 042 by Artist' });
    const family = mixFamily(
      store,
      async () => songs,
      undefined,
      undefined,
      undefined,
      accountOrderPlanner(cloud, 'ws-end'),
      undefined,
      accountIdeas(cloud, 'ws-end'),
    );
    const made = await family.answer('POST', '/vibes/pick/build', new URLSearchParams('start=1&count=6')) as MixData;
    expect(made.mix[0].song_id).toBe(1);
    expect(made.mix[made.mix.length - 1].song_id).toBe(42);
    expect(made.mix.slice(1, -1).map((item) => item.song_id)).toEqual([80, 79, 78, 77]);
  });

  it('preserves the current mix and throws on planner timeout/failure instead of alphabetical fallback', async () => {
    const songs = buildFixture(false);
    const { cloud, createdRecipes } = makePlannerCloud(songs, {
      failWith: new CloudError('planner overloaded', 503, 'service_unavailable'),
    });
    const store = recipeStore(cloud, 'ws-fail');
    store.setCurrent('existing-mix-id');
    const family = mixFamily(
      store,
      async () => songs,
      undefined,
      undefined,
      undefined,
      accountOrderPlanner(cloud, 'ws-fail', 200),
      undefined,
      accountIdeas(cloud, 'ws-fail', 200),
    );
    await expect(
      family.answer('POST', '/vibes/pick/build', new URLSearchParams('start=1&count=8')),
    ).rejects.toMatchObject({ code: 'service_unavailable' });
    // Never created a degraded alphabetical recipe; existing current mix preserved!
    expect(createdRecipes).toHaveLength(0);
    expect(store.current()).toBe('existing-mix-id');
  });
});
