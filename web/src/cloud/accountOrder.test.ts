import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { Request } from '../api';
import { setFlags } from '../flags';
import { forgetAccountMeasured } from './accountFacts';
import { accountOrderPlanner, measuredVersions, mergeOrder, ORDER_NEEDS, orderBody, type OrderPlanner } from './accountOrder';
import { CloudError } from './api';
import type { CatalogueSong } from './deviceMusicRequest';
import { groupVersions, rememberGrouping } from './songVersions';
import { mixFamily, type PlayableSong } from './deviceMusicMixes';
import { DEFAULT_STEERING, recipeStore } from './recipeStore';

// docs/engineering/device-to-account.md, "A mix's order": the account's answer orders the measured
// songs; unmeasured ones play after the planned run in today's order, the chosen start first and
// ending last; any failure or a slow answer keeps today's order.

type Call = { method: string; path: string; body?: Record<string, unknown> };

function fakeAccount(measured: number[], answer: (body: Record<string, unknown>) => unknown) {
  const calls: Call[] = [];
  const request = async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined;
    calls.push({ method, path, body });
    if (method === 'GET' && path.startsWith('/song-facts?')) return { songs: measured.map((song_id) => ({ song_id, implementation: 'web-dsp-1', source: 'device' })) } as T;
    if (method === 'POST' && path === '/planning/order') {
      const made = answer(body!);
      if (made instanceof Error) throw made;
      return made as T;
    }
    throw new Error(`unexpected ${method} ${path}`);
  };
  return { request, calls, orders: () => calls.filter((call) => call.path === '/planning/order') };
}

const steering = { ...DEFAULT_STEERING, mix_language: 'seamless', stems: 'never', energy_arc: [20, 80, 40] };

beforeEach(() => {
  forgetAccountMeasured();
  setFlags({ 'cloud.brain': true, 'cloud.device_analysis': true });
});
afterEach(() => {
  setFlags(null);
  window.localStorage.clear();
});

describe('placing the planned run among the chosen songs', () => {
  it('keeps the chosen start first and the ending last, the planned run next, the rest in today\'s order', () => {
    // today's order: 1 (start), 2..9, 10 (ending); 3 and 8 aren't measured
    const ids = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
    const planned = [1, 9, 4, 2, 7, 6, 5, 10];
    expect(mergeOrder(ids, planned, { start: 1, end: 10 })).toEqual([1, 9, 4, 2, 7, 6, 5, 3, 8, 10]);
  });

  it('never drops, repeats or invents a song', () => {
    const ids = [5, 6, 7, 8];
    expect(mergeOrder(ids, [8, 8, 99, 6], { start: null, end: null })).toEqual([8, 6, 5, 7]);
  });

  it('asks with the measured songs and the member\'s choices the planner understands', () => {
    expect(orderBody([1, 2, 3, 4, 5, 6], { start: 1, end: 9, steering })).toEqual({
      songs: [1, 2, 3, 4, 5, 6], idea: 'pick', count: 6, start: 1, language: 'seamless', stems: 'never', energy_arc: [20, 80, 40],
    });
    // the browser's own "any" and "auto" mean the planner's defaults, so they aren't sent
    expect(orderBody([1, 2], { start: null, end: null, steering: DEFAULT_STEERING })).toEqual({ songs: [1, 2], idea: 'pick', count: 2 });
  });

  it('asks the very first mix to open on its strongest hand-off, never over a chosen start (T-20261129-0765)', () => {
    expect(orderBody([1, 2], { start: null, end: null, steering: DEFAULT_STEERING, first: true })).toEqual({ songs: [1, 2], idea: 'pick', count: 2, first: true });
    expect(orderBody([1, 2], { start: 2, end: null, steering: DEFAULT_STEERING, first: true })).toEqual({ songs: [1, 2], idea: 'pick', count: 2, start: 2 });
  });
});

describe('the order from the account', () => {
  const ids = [1, 2, 3, 4, 5, 6, 7, 8];

  it('uses the account\'s answer, placing unmeasured songs by today\'s rule', async () => {
    const account = fakeAccount([1, 2, 4, 5, 6, 7, 8], () => ({ order: [1, 7, 5, 2, 6, 4, 8] }));
    const order = await accountOrderPlanner(account.request, 'ws-1')(ids, { start: 1, end: 8, steering });
    expect(order).toEqual([1, 7, 5, 2, 6, 4, 3, 8]);
    expect(account.orders()[0].body).toMatchObject({ songs: [1, 2, 4, 5, 6, 7, 8], start: 1, end: 8 });
  });

  it('asks as the version the account measured and answers under the ids in the mix (T-20261126-71c5)', async () => {
    // song 3 is one row in the mix under its primary id; a device measured its other file, 30
    const files = [...ids.map((id) => ({ id })), { id: 30, duplicate_of: 3 }] as CatalogueSong[];
    rememberGrouping('ws-versions', groupVersions(files));
    const account = fakeAccount([1, 2, 30, 4, 5, 6, 7, 8], () => ({
      order: [30, 7, 5, 2, 6, 4, 1], steps: [{ from: 30, to: 7, score: 0.8 }],
    }));
    const loved = new Map([[3, 2]]);
    const order = await accountOrderPlanner(account.request, 'ws-versions')(ids, { start: 3, end: 8, steering, loved });
    expect(account.orders()[0].body).toMatchObject({ songs: [1, 2, 30, 4, 5, 6, 7, 8], start: 30, end: 8, loved: { 30: 2 } });
    expect(order).toEqual([3, 7, 5, 2, 6, 4, 1, 8]);
  });

  it('leaves out a song none of whose versions is measured, and asks once for a song', () => {
    const versionsOf = (id: number) => (id === 3 ? [3, 30, 31] : [id]);
    const found = measuredVersions([1, 3, 9], new Map([[1, {}], [30, {}], [31, {}]]), versionsOf);
    expect(found.asked).toEqual([1, 30]);
    expect([found.askedFor(3), found.askedFor(9), found.mixId(30), found.mixId(31)]).toEqual([30, null, 3, 31]);
    expect(measuredVersions([3], new Map([[30, {}]]), versionsOf, new Set([3])).asked).toEqual([]);
  });

  it('leaves a Never play start out of the request, and keeps it first', async () => {
    const account = fakeAccount(ids, () => ({ order: [8, 7, 6, 5, 4, 3, 2] }));
    const order = await accountOrderPlanner(account.request, 'ws-1')(ids, { start: 1, end: null, steering, never: new Set([1]) });
    expect(account.orders()[0].body).not.toHaveProperty('start');
    expect((account.orders()[0].body as { songs: number[] }).songs).not.toContain(1);
    expect(order).toEqual([1, 8, 7, 6, 5, 4, 3, 2]);
  });

  it(`keeps today's order with fewer than ${ORDER_NEEDS} measured songs, without asking to plan`, async () => {
    const account = fakeAccount([1, 2, 3], () => ({ order: [3, 2, 1] }));
    expect(await accountOrderPlanner(account.request, 'ws-1')(ids, { start: null, end: null, steering })).toBeNull();
    expect(account.orders()).toEqual([]);
  });

  it('keeps today\'s order when the account refuses', async () => {
    const account = fakeAccount(ids, () => new CloudError('too few', 409, 'too_few_measured'));
    expect(await accountOrderPlanner(account.request, 'ws-1')(ids, { start: null, end: null, steering })).toBeNull();
  });

  it('says a newer request replaced this plan, not that planning failed (one plan at a time per account)', async () => {
    const account = fakeAccount(ids, () => new CloudError('replaced', 409, 'plan_replaced'));
    await expect(accountOrderPlanner(account.request, 'ws-1')(ids, { start: null, end: null, steering })).rejects.toMatchObject({
      status: 409, code: 'plan_replaced', message: 'A newer request is planning this mix, so this one stopped.',
    });
  });

  it('fails cleanly instead of silently serving alphabetical order when the answer is slower than the bound', async () => {
    const slow = (async <T,>(path: string): Promise<T> => {
      if (path.startsWith('/song-facts?')) return { songs: ids.map((song_id) => ({ song_id, implementation: 'web-dsp-1', source: 'device' })) } as T;
      return new Promise<T>(() => undefined);
    });
    const began = Date.now();
    await expect(accountOrderPlanner(slow, 'ws-1', 60)(ids, { start: null, end: null, steering })).rejects.toMatchObject({ status: 503 });
    expect(Date.now() - began).toBeLessThan(2_000);
  });

  it('asks nothing unless the server names both flags on', async () => {
    for (const flags of [{ 'cloud.brain': false, 'cloud.device_analysis': true }, { 'cloud.brain': true }, {}] as Record<string, boolean>[]) {
      setFlags(flags);
      const account = fakeAccount(ids, () => ({ order: ids }));
      expect(await accountOrderPlanner(account.request, 'ws-1')(ids, { start: null, end: null, steering })).toBeNull();
      expect(account.calls).toEqual([]);
    }
  });
});

describe('Make a Mix with the account\'s planner', () => {
  const songs: PlayableSong[] = ['Alpha', 'Bravo', 'Charlie', 'Delta'].map((title, index) => ({ id: index + 1, title, artist: 'Rex', duration: 200, playable: true }));

  function recipes() {
    const made: number[][] = [];
    const cloud = (async (path: string, init?: RequestInit) => {
      if (path === '/local-media/recipes' && init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as { name: string; song_ids: number[] };
        made.push(body.song_ids);
        return { mix: { mix_id: 'm1', name: body.name, number: 1, parent: null, revision: 'r1', songs: body.song_ids.map((id) => ({ song_id: id, id: String(id), title: `Song ${id}`, artist: 'Rex', duration: 200, sha256: null, in_library: true, available_on: 1 })), seams: [] } };
      }
      throw new Error(`unexpected ${path}`);
    }) as Request;
    return { store: recipeStore(cloud, 'ws-mix'), made };
  }

  it('builds the mix in the planner\'s order, falls back only when planner returns null, and propagates errors', async () => {
    const planned: OrderPlanner = async (ids) => [...ids].reverse();
    const one = recipes();
    await mixFamily(one.store, async () => songs, undefined, undefined, undefined, planned).answer('POST', '/vibes/pick/build', new URLSearchParams())!;
    expect(one.made[0]).toEqual([4, 3, 2, 1]);
    const two = recipes();
    await mixFamily(two.store, async () => songs, undefined, undefined, undefined, async () => null).answer('POST', '/vibes/pick/build', new URLSearchParams())!;
    expect(two.made[0]).toEqual([1, 2, 3, 4]);
    const three = recipes();
    await expect(
      mixFamily(three.store, async () => songs, undefined, undefined, undefined, async () => { throw new Error('offline'); }).answer('POST', '/vibes/pick/build', new URLSearchParams())!,
    ).rejects.toThrow('offline');
    expect(three.made).toHaveLength(0);
  });

  it('asks for a first mix only when the account names mixes.first_peak as on (T-20261129-0765)', async () => {
    const asked: (boolean | undefined)[] = [];
    const planned: OrderPlanner = async (ids, choices) => { asked.push(choices.first); return [...ids]; };
    const first = new URLSearchParams('first=true');
    await mixFamily(recipes().store, async () => songs, undefined, undefined, undefined, planned).answer('POST', '/vibes/pick/build', first)!;
    setFlags({ 'cloud.brain': true, 'cloud.device_analysis': true, 'mixes.first_peak': true });
    await mixFamily(recipes().store, async () => songs, undefined, undefined, undefined, planned).answer('POST', '/vibes/pick/build', first)!;
    await mixFamily(recipes().store, async () => songs, undefined, undefined, undefined, planned).answer('POST', '/vibes/pick/build', new URLSearchParams())!;
    // an API too old to accept `first` never names the flag, so nothing that would fail is sent
    expect(asked).toEqual([false, true, false]);
  });
});
