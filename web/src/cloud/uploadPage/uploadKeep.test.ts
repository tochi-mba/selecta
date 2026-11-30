import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Api } from '../api';
import type { KeptList, KeptRow } from './uploadKeepStore';

// Uploads keep going (`cloud.upload_keeps_going`): the list kept on this device comes back after a
// reload, carries on by itself or with one press, finds songs chosen again, waits out a service
// that is not answering without spending any song's goes, and stops for room.
//
// A reload is a fresh copy of every module (vi.resetModules) over the same kept list, which this
// file keeps in memory in place of IndexedDB (jsdom has none).

const kept = vi.hoisted(() => ({ lists: new Map<string, unknown>(), rows: new Map<string, unknown>() }) as { lists: Map<string, unknown>; rows: Map<string, unknown> });

vi.mock('./uploadKeepStore', () => ({
  readKept: async (scope: string) => {
    const list = kept.lists.get(scope) as KeptList | undefined;
    const rows = [...kept.rows.values()].filter((row) => (row as KeptRow).scope === scope) as KeptRow[];
    return list && rows.length ? { list, rows: rows.sort((one, other) => one.order - other.order) } : null;
  },
  writeKept: async (scope: string, put: KeptRow[], drop: string[], list: KeptList | null) => {
    for (const key of drop) kept.rows.delete(`${scope}|${key}`);
    for (const row of put) kept.rows.set(`${scope}|${row.key}`, { ...row });
    if (list) kept.lists.set(scope, { ...list });
    return true;
  },
  forgetKept: async (scope: string) => {
    kept.lists.delete(scope);
    for (const key of [...kept.rows.keys()]) if (key.startsWith(`${scope}|`)) kept.rows.delete(key);
  },
  forgetEveryKept: async () => { kept.lists.clear(); kept.rows.clear(); },
}));

const SCOPE = 'ws';
const PART = 4;

type Modules = {
  run: typeof import('./uploadRun');
  engine: typeof import('./uploadRunEngine');
  state: typeof import('./uploadRunState');
  words: typeof import('./uploadPageWords');
  flags: typeof import('../../flags');
  connection: typeof import('../connection');
};

let previous: Modules | null = null;

/** The visit before ends as a closed tab does: its runs stop, and what it kept stays kept. */
async function leave(): Promise<void> {
  if (!previous) return;
  const lists = new Map(kept.lists);
  const rows = new Map(kept.rows);
  previous.run.endUploadRuns();
  await new Promise((resolve) => setTimeout(resolve, 10));
  kept.lists = lists;
  kept.rows = rows;
  previous = null;
}

/** A fresh visit: every module loaded again, over what this device kept. */
async function visit(): Promise<Modules> {
  await leave();
  vi.resetModules();
  const flags = await import('../../flags');
  flags.setAccountFeatures({ 'cloud.upload_page': true, 'cloud.upload_keeps_going': true });
  const engine = await import('./uploadRunEngine');
  engine.UPLOAD_TUNING.hash = async (file) => `sha-${(file as File).name}`;
  engine.UPLOAD_TUNING.retryMs = () => 1;
  engine.UPLOAD_TUNING.answers = async () => true;
  engine.UPLOAD_TUNING.put = async (_url, body, _signal, onProgress) => { onProgress(body.size); return { ok: true, status: 200 }; };
  previous = { run: await import('./uploadRun'), engine, state: await import('./uploadRunState'), words: await import('./uploadPageWords'), flags, connection: await import('../connection') };
  return previous;
}

function fakeApi(options: { planFails?: () => unknown; quota?: (name: string) => boolean } = {}): { api: Api; planned: string[] } {
  const planned: string[] = [];
  let made = 0;
  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    if (path === '/uploads') return { uploads: [] };
    if (path === '/uploads/plan') {
      const failure = options.planFails?.();
      if (failure) throw failure;
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      planned.push(...files.map((file) => file.name));
      return { uploads: files.map((file, index) => {
        const base = { index, name: file.name, refused: null, duplicate_of: null, same_as: null, session: null };
        if (options.quota?.(file.name)) return { ...base, refused: 'That needs 0.1 GB, and 4.9 GB of 5.0 GB is in use.', refusal_code: 'quota' };
        return { ...base, session: { id: `up-${made++}`, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: Math.ceil(file.size / PART), status: 'uploading' } };
      }) };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (!found) throw new Error(`unexpected ${path}`);
    if (method === 'DELETE') return {};
    if (found[2] === '/parts') return { part_urls: { [String((JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers[0])]: `put://${found[1]}` } };
    if (found[2] === '/complete') return { status: 'accepted' };
    return { upload: { id: found[1], name: '', size: 10, status: 'uploading', error: null }, uploaded_parts: [] };
  }) as Api;
  return { api, planned };
}

const song = (name: string) => new File(['0123456789'], name, { type: 'audio/mpeg', lastModified: 7 });
/** A file the browser gave a handle for (Chrome, Edge), allowed or not. */
function handled(name: string, allowed: () => string = () => 'granted') {
  const file = song(name);
  const handle = { kind: 'file' as const, name, getFile: async () => file, queryPermission: async () => allowed(), requestPermission: vi.fn(async () => allowed()) };
  return { file, path: name, handle, root: handle };
}

const keptRows = () => [...kept.rows.values()] as KeptRow[];

beforeEach(() => { kept.lists.clear(); kept.rows.clear(); });
afterEach(async () => { await leave(); });

describe('the list outlives the tab', () => {
  it('is kept on this device as it changes, and forgotten when cleared', async () => {
    const { run, flags } = await visit();
    run.bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    await run.addSongs(SCOPE, [handled('a.mp3'), { file: song('b.mp3'), path: 'b.mp3' }]);
    await vi.waitFor(() => expect(keptRows()).toHaveLength(2));
    // names, sizes and where each got to: never the audio
    expect(keptRows().map((row) => [row.name, row.size, row.state, Boolean(row.handle)])).toEqual([['a.mp3', 10, 'waiting', true], ['b.mp3', 10, 'waiting', false]]);
    run.clearList(SCOPE);
    await vi.waitFor(() => expect(kept.rows.size).toBe(0));
    expect(kept.lists.size).toBe(0);
    flags.setAccountFeatures(null);
  });

  it('comes back after a reload, and carries on by itself where the browser still allows reading', async () => {
    let first = await visit();
    const fake = fakeApi();
    // the put holds, as a tab closed mid-upload would leave it
    first.engine.UPLOAD_TUNING.put = () => new Promise(() => undefined);
    first.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await first.run.addSongs(SCOPE, [handled('a.mp3'), handled('b.mp3'), handled('c.mp3')]);
    first.run.startUploads(SCOPE);
    await vi.waitFor(() => expect([...kept.lists.values()][0]).toMatchObject({ running: true }));
    await vi.waitFor(() => expect(keptRows().every((row) => row.sha)).toBe(true));

    // reload
    first = await visit();
    first.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(first.state.snapshotOf(SCOPE).tally.added).toBe(3));
    // fingerprints were kept, so nothing was read twice to ask about it again
    expect(first.state.snapshotOf(SCOPE).kept).toBeNull();
  });

  it('waits for one press where the browser has to ask, and asks once for every song', async () => {
    let allowed = 'granted';
    let page = await visit();
    page.engine.UPLOAD_TUNING.put = () => new Promise(() => undefined);
    page.run.bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    const songs = [handled('a.mp3', () => allowed), handled('b.mp3', () => allowed)];
    await page.run.addSongs(SCOPE, songs);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect([...kept.lists.values()][0]).toMatchObject({ running: true }));

    // the next day: the browser asks again
    allowed = 'prompt';
    page = await visit();
    page.run.bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.awayAsk).toBe(2));
    const snap = page.state.snapshotOf(SCOPE);
    expect(snap.running).toBe(false);
    expect(page.words.keptWords(snap.tally, snap.kept!.savedAt, true).title).toBe('2 songs still to upload');
    // the press: the browser's prompt says yes once
    for (const one of songs) one.handle.requestPermission.mockImplementation(async () => { allowed = 'granted'; return allowed; });
    await page.run.carryOn(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(2));
    expect(songs[0].handle.requestPermission.mock.calls.length + songs[1].handle.requestPermission.mock.calls.length).toBe(1);
  });

  it('finds a song chosen again where the browser keeps no handle, and carries it on', async () => {
    let page = await visit();
    page.run.bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [{ file: song('a.mp3'), path: 'a.mp3' }, { file: song('b.mp3'), path: 'b.mp3' }]);
    await vi.waitFor(() => expect(keptRows()).toHaveLength(2));

    page = await visit();
    page.run.bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.away).toBe(2));
    expect(page.words.stateOf(page.state.snapshotOf(SCOPE).items[0]).words).toBe('Choose it again');
    const again = await page.run.addSongs(SCOPE, [{ file: song('b.mp3'), path: 'b.mp3' }]);
    expect(again).toMatchObject({ added: 0, found: 1 });
    expect(page.state.snapshotOf(SCOPE).tally).toMatchObject({ total: 2, away: 1 });
    await page.run.carryOn(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).running).toBe(false));
    expect(page.state.snapshotOf(SCOPE).items.map((item) => item.state)).toEqual(['waiting', 'added']);
  });
});

describe('trouble that is not the song’s', () => {
  it('waits for a service that is not answering, however long, without spending any song’s goes', async () => {
    const page = await visit();
    // more failures than a song has goes (four), each while the service itself is not answering;
    // it answers again a moment after each look
    let down = 7;
    page.engine.UPLOAD_TUNING.answers = async () => { setTimeout(() => page.connection.reportOk(), 5); return false; };
    const fake = fakeApi({ planFails: () => (down-- > 0 ? new TypeError('Failed to fetch') : null) });
    const seen = new Set<string>();
    page.state.subscribeRuns(() => { const now = page.state.snapshotOf(SCOPE); if (now.offline) seen.add(`${now.waitReason}`); });
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [{ file: song('a.mp3'), path: 'a.mp3' }]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).running).toBe(false), { timeout: 4000 });
    // said as SelectaDJ not answering, never as the member being offline
    expect([...seen]).toEqual(['unreachable']);
    expect(page.state.snapshotOf(SCOPE).halt).toBeNull();
    expect(page.state.snapshotOf(SCOPE).tally.added).toBe(1);
  });

  it('stops for room once, leaving the rest waiting rather than refused one by one', async () => {
    const page = await visit();
    page.run.bindUploads(SCOPE, { api: fakeApi({ quota: (name) => name.startsWith('c') }).api, workspaceId: 'ws' });
    page.engine.UPLOAD_TUNING.planGroup = 1;
    await page.run.addSongs(SCOPE, ['a', 'b', 'c', 'd', 'e', 'f'].map((name) => ({ file: song(`${name}.mp3`), path: `${name}.mp3` })));
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).running).toBe(false));
    const snap = page.state.snapshotOf(SCOPE);
    expect(snap.halt).toBe('room');
    expect(snap.problem).toBe(page.words.NO_ROOM_REST);
    expect(snap.tally.noRoom).toBe(1);
    expect(snap.tally.failed).toBe(1);
    expect(page.words.chipWords(snap).lead).toBe('Cloud storage is full');
  });
});

describe('the words', () => {
  it('say leaving the tab plainly, for each kind of browser, with none of the words a member never reads', async () => {
    const { words } = await visit();
    const said = [
      words.awayWords({ phone: true, keepsFiles: false }),
      words.awayWords({ phone: false, keepsFiles: true }),
      words.awayWords({ phone: false, keepsFiles: false }),
      words.elsewhereWords({ running: true, total: 2000, settled: 641 }).lead,
      words.elsewhereWords({ running: false, total: 0, settled: 0 }).title,
      words.stallWords([]),
      words.NO_ROOM_REST,
      words.MOVED,
    ].join(' ');
    expect(said).not.toMatch(/\bparts?\b|session|object storage|hosted|offline|—/i);
    expect(words.whenWords(Date.UTC(2026, 10, 30, 9, 0), Date.UTC(2026, 10, 30, 12, 0))).toMatch(/^today at /);
    expect(words.whenWords(Date.UTC(2026, 10, 27, 9, 0), Date.UTC(2026, 10, 30, 12, 0))).toMatch(/^on /);
  });

  it('draws the tab’s icon as a ring that fills, a tick, or a mark', async () => {
    await visit();
    const { iconFor } = await import('./uploadAway');
    for (const look of [{ share: 0.4 }, 'done', 'look'] as const) expect(iconFor(look)).toMatch(/^data:image\/svg\+xml,/);
    expect(decodeURIComponent(iconFor({ share: 0.5 }))).toContain('stroke-dasharray');
  });
});
