import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Api } from '../api';
import { memoryCopies } from './uploadCopies';
import type { KeptList, KeptRow } from './uploadKeepStore';

// Uploads carry on after a reload (`cloud.upload_resume`): kept songs the browser still allows
// reading come back by themselves however long ago, one press asks once for the rest and a refusal
// waits for the next press, songs with no handle keep a copy on the device until their upload is
// accepted, every song carries on from the last part the server kept, and songs chosen again are
// found from a folder above.
//
// A reload is a fresh copy of every module (vi.resetModules) over the same kept list and the same
// device copies, which this file keeps in memory in place of IndexedDB and the private file system.

const kept = vi.hoisted(() => ({ lists: new Map<string, unknown>(), rows: new Map<string, unknown>() }) as { lists: Map<string, unknown>; rows: Map<string, unknown> });

vi.mock('./uploadKeepStore', () => ({
  readKept: async (scope: string) => {
    const list = kept.lists.get(scope) as KeptList | undefined;
    const rows = [...kept.rows.values()].filter((row) => (row as KeptRow).scope === scope) as KeptRow[];
    return list && rows.length ? { list: { ...list }, rows: rows.map((row) => ({ ...row })).sort((one, other) => one.order - other.order) } : null;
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
const SONG_BYTES = 10;

type Modules = {
  run: typeof import('./uploadRun');
  engine: typeof import('./uploadRunEngine');
  state: typeof import('./uploadRunState');
  words: typeof import('./uploadPageWords');
  copies: typeof import('./uploadCopies');
  flags: typeof import('../../flags');
};

let previous: Modules | null = null;
/** The device's private storage, the same across reloads. */
let device = memoryCopies(null);

async function leave(): Promise<void> {
  if (!previous) return;
  const lists = new Map(kept.lists);
  const rows = new Map(kept.rows);
  const folders = new Map([...device.folders].map(([name, files]) => [name, new Map(files)]));
  // a closed tab keeps what it wrote: nothing the sign-out below clears is really cleared
  previous.copies.COPY_TUNING.store = memoryCopies(null);
  previous.run.endUploadRuns();
  await new Promise((resolve) => setTimeout(resolve, 10));
  kept.lists = lists;
  kept.rows = rows;
  device.folders.clear();
  for (const [name, files] of folders) device.folders.set(name, files);
  previous = null;
}

/** A fresh visit: every module loaded again, over what this device kept. */
async function visit(features: { resume?: boolean; copies?: boolean } = {}): Promise<Modules> {
  await leave();
  vi.resetModules();
  const flags = await import('../../flags');
  flags.setAccountFeatures({ 'cloud.upload_page': true, 'cloud.upload_keeps_going': true, 'cloud.upload_resume': features.resume ?? true });
  const engine = await import('./uploadRunEngine');
  engine.UPLOAD_TUNING.hash = async (file) => `sha-${(file as File).name}-${(file as File).lastModified}`;
  engine.UPLOAD_TUNING.retryMs = () => 1;
  engine.UPLOAD_TUNING.answers = async () => true;
  engine.UPLOAD_TUNING.piecesAtOnce = 1;
  const copies = await import('./uploadCopies');
  copies.COPY_TUNING.store = device;
  copies.COPY_TUNING.here = () => features.copies ?? true;
  copies.COPY_TUNING.settleMs = 1;
  copies.COPY_TUNING.share = 1;
  previous = { run: await import('./uploadRun'), engine, state: await import('./uploadRunState'), words: await import('./uploadPageWords'), copies, flags };
  return previous;
}

/** A server that keeps each upload's parts, so a song carried on sends only what it still lacks. */
function server() {
  const sessions = new Map<string, { name: string; size: number; sha: string; parts: Set<number>; status: string }>();
  const sent: string[] = [];
  let made = 0;
  /** Puts for these songs wait until let through (a tab closed mid-song leaves them so). */
  const held = new Map<string, Promise<void>>();
  /** Songs the library already has a copy of. */
  const duplicates = new Set<string>();
  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    if (path === '/uploads') {
      return { uploads: [...sessions].filter(([, one]) => one.status === 'uploading').map(([id, one]) => ({ id, name: one.name, size: one.size, sha256: one.sha, part_size: PART, part_count: Math.ceil(one.size / PART), status: 'uploading' })) };
    }
    if (path === '/uploads/plan') {
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      return { uploads: files.map((file, index) => {
        const id = `up-${made++}`;
        sessions.set(id, { name: file.name, size: file.size, sha: file.sha256, parts: new Set(), status: 'uploading' });
        return { index, name: file.name, refused: null, duplicate_of: duplicates.has(file.name) ? 'asset-old' : null, same_as: null, session: { id, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: Math.ceil(file.size / PART), status: 'uploading' } };
      }) };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (!found) throw new Error(`unexpected ${path}`);
    const id = decodeURIComponent(found[1]);
    const one = sessions.get(id);
    if (method === 'DELETE') return {};
    if (found[2] === '/parts') return { part_urls: { [String((JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers[0])]: `put://${id}/${(JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers[0]}` } };
    if (found[2] === '/complete') { if (one) one.status = 'accepted'; return { status: 'accepted', asset_id: `asset-${id}` }; }
    return { upload: { id, name: one?.name ?? '', size: one?.size ?? 0, status: one?.status ?? 'uploading', error: null }, uploaded_parts: [...(one?.parts ?? [])].map((number) => ({ number, etag: 'e', size: PART })) };
  }) as Api;
  const put = async (url: string, body: Blob, _signal: AbortSignal | undefined, onProgress: (sent: number) => void) => {
    const [, id, number] = /^put:\/\/([^/]+)\/(\d+)$/.exec(url)!;
    const one = sessions.get(id)!;
    const wait = held.get(one.name);
    // the first part of a held song lands; the next never does, as a reload mid-song leaves it
    if (wait && one.parts.size >= 1) await wait;
    one.parts.add(Number(number));
    sent.push(`${one.name}#${number}`);
    onProgress(body.size);
    return { ok: true, status: 200 };
  };
  return { api, put, sent, sessions, held, duplicates };
}

const song = (name: string, lastModified = 7) => new File(['0123456789'], name, { type: 'audio/mpeg', lastModified });
/** A song as Chrome or Edge gives it, with a handle whose permission each test decides. */
function handled(name: string, allowed: () => string = () => 'granted', getFile?: () => Promise<File>) {
  const file = song(name);
  const handle = { kind: 'file' as const, name, getFile: getFile ?? (async () => file), queryPermission: async () => allowed(), requestPermission: vi.fn(async () => allowed()) };
  return { file, path: name, handle, root: handle };
}
const plain = (name: string, path = name, lastModified = 7) => ({ file: song(name, lastModified), path });

const keptRows = () => [...kept.rows.values()] as KeptRow[];
const keptList = () => [...kept.lists.values()][0] as KeptList | undefined;
const never = <T = void>() => new Promise<T>(() => undefined);
/** A put that never answers, as a tab closed mid-song leaves it. */
const hangs = () => never<{ ok: boolean; status: number }>();

beforeEach(() => { kept.lists.clear(); kept.rows.clear(); device = memoryCopies(null); });
afterEach(async () => { await leave(); });

describe('after a reload, where the browser keeps handles', () => {
  it('carries on by itself however long ago it stopped, while the browser still allows reading', async () => {
    let page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = hangs;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [handled('a.mp3'), handled('b.mp3')]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));
    // three hours later, past the old half hour
    kept.lists.set(SCOPE, { ...keptList()!, savedAt: Date.now() - 3 * 3600_000 });

    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(2));
  });

  it('waits for a press after the old half hour with the flag off, as before', async () => {
    let page = await visit({ resume: false });
    const fake = server();
    page.engine.UPLOAD_TUNING.put = hangs;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [handled('a.mp3'), handled('b.mp3')]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));
    kept.lists.set(SCOPE, { ...keptList()!, savedAt: Date.now() - 3 * 3600_000 });

    page = await visit({ resume: false });
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.awayAsk).toBe(2));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(page.state.snapshotOf(SCOPE).running).toBe(false);
  });

  it('asks once a press; a refusal leaves every song waiting for the next press, never to be chosen again', async () => {
    let allowed = 'granted';
    let page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = hangs;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    const songs = [handled('a.mp3', () => allowed), handled('b.mp3', () => allowed)];
    await page.run.addSongs(SCOPE, songs);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));

    // the next day the browser asks again
    allowed = 'prompt';
    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.awayAsk).toBe(2));
    const snap = page.state.snapshotOf(SCOPE);
    expect(snap.running).toBe(false);
    expect(page.words.carryOnLabel(page.words.carryOnCount(snap))).toBe('Carry on uploading 2 songs');

    // the first press: the browser's prompt is refused
    for (const one of songs) one.handle.requestPermission.mockImplementation(async () => 'denied');
    await page.run.carryOn(SCOPE);
    const refused = page.state.snapshotOf(SCOPE);
    expect(refused.tally).toMatchObject({ away: 2, awayAsk: 2 });
    expect(refused.notAllowed).toBe(true);
    expect(refused.items.map((item) => item.away)).toEqual(['ask', 'ask']);
    expect(page.words.carryOnWords(false, true).lead).toMatch(/did not allow/);

    // the second press: allowed, once for both
    for (const one of songs) one.handle.requestPermission.mockImplementation(async () => { allowed = 'granted'; return allowed; });
    await page.run.carryOn(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(2));
    expect(page.state.snapshotOf(SCOPE).notAllowed).toBe(false);
    expect(songs[0].handle.requestPermission.mock.calls.length + songs[1].handle.requestPermission.mock.calls.length).toBe(2);
  });

  it('asks only for a file that is gone to be chosen again, and carries the rest on', async () => {
    let gone = false;
    let page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = hangs;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    const moved = handled('moved.mp3', () => 'granted', async () => { if (gone) throw new DOMException('Gone.', 'NotFoundError'); return song('moved.mp3'); });
    await page.run.addSongs(SCOPE, [handled('a.mp3'), moved]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));

    gone = true;
    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(1));
    const lost = page.state.snapshotOf(SCOPE).items.find((item) => item.name === 'moved.mp3')!;
    expect(lost).toMatchObject({ away: 'choose', detail: page.words.MOVED });
  });

  it('brings kept songs into a list that is going with one press', async () => {
    let page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = hangs;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    let askB = 'granted';
    const b = handled('b.mp3', () => askB);
    await page.run.addSongs(SCOPE, [handled('a.mp3'), b]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));

    // a's folder is allowed on every visit; b's file needs asking
    askB = 'prompt';
    let release: () => void = () => undefined;
    fake.held.set('a.mp3', new Promise<void>((resolve) => { release = resolve; }));
    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE)).toMatchObject({ running: true, tally: { awayAsk: 1 } }));
    b.handle.requestPermission.mockImplementation(async () => { askB = 'granted'; return askB; });
    await page.run.carryOn(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items.find((item) => item.name === 'b.mp3')?.state).toBe('added'));
    expect(page.state.snapshotOf(SCOPE).running).toBe(true);
    release();
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(2));
  });
});

describe('copies on the device, where the browser keeps no handles', () => {
  it('keeps a copy of each song still to go, and lets each go the moment its upload is accepted', async () => {
    const page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3'), plain('b.mp3')]);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items.map((item) => item.keep)).toEqual(['copy', 'copy']));
    expect(page.state.snapshotOf(SCOPE).tally.unkept).toBe(0);
    expect([...device.folders.values()][0]?.size).toBe(2);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(2));
    await vi.waitFor(() => expect([...device.folders.values()].every((files) => files.size === 0)).toBe(true));
  });

  it('carries on by itself after a reload from its copy, sending only the parts the server lacks', async () => {
    let page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = fake.put;
    // the tab closes after the first of three parts lands
    fake.held.set('a.mp3', never());
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3')]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(fake.sent).toEqual(['a.mp3#1']));
    await vi.waitFor(() => expect(keptRows()[0]).toMatchObject({ upload: 'up-0', sha: expect.any(String) }));
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items[0].keep).toBe('copy'));
    await vi.waitFor(() => expect(keptList()).toMatchObject({ running: true }));

    fake.held.clear();
    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(1));
    // nothing was chosen again, and the first part was not sent twice
    expect(fake.sent).toEqual(['a.mp3#1', 'a.mp3#2', 'a.mp3#3']);
    expect(page.state.snapshotOf(SCOPE).items[0].resumed).toBe(true);
    await vi.waitFor(() => expect([...device.folders.values()].every((files) => files.size === 0)).toBe(true));
  });

  it('keeps the copy of a song set aside as already in the library, so keeping it after a reload needs no choosing', async () => {
    // T-20261130-772c: the reload dropped its copy, and "Upload a copy anyway" asked for the file
    let page = await visit();
    const fake = server();
    fake.duplicates.add('a.mp3');
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3')]);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect(keptRows()[0]).toMatchObject({ state: 'already', held: true }));
    await vi.waitFor(() => expect([...device.folders.values()][0]?.size).toBe(1));

    page = await visit();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items[0]).toMatchObject({ state: 'already', held: true, keep: 'copy' }));
    expect([...device.folders.values()][0]?.size).toBe(1);
    page.run.answerDuplicates(SCOPE, 'keep');
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(1));
    expect(page.state.snapshotOf(SCOPE).items[0].away).toBeUndefined();
    expect(fake.sent).toEqual(['a.mp3#1', 'a.mp3#2', 'a.mp3#3']);
  });

  it('copies the next songs the room holds, names the rest, and copies more as earlier ones finish', async () => {
    device = memoryCopies(SONG_BYTES * 2 + 5);
    const page = await visit();
    const fake = server();
    page.engine.UPLOAD_TUNING.put = fake.put;
    page.engine.UPLOAD_TUNING.planGroup = 1;
    page.run.bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    const copied = new Set<string>();
    page.state.subscribeRuns(() => { for (const item of page.state.snapshotOf(SCOPE).items) if (item.keep === 'copy') copied.add(item.name); });
    await page.run.addSongs(SCOPE, ['a', 'b', 'c', 'd'].map((name) => plain(`${name}.mp3`)));
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE)).toMatchObject({ copies: 'short', tally: { unkept: 2 } }));
    expect([...copied].sort()).toEqual(['a.mp3', 'b.mp3']);
    expect(page.words.reloadWords(2).title).toBe('If this page reloads, 2 songs need choosing again');
    // c and d wait for their copies before they go, so the copies are seen
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    fake.held.set('c.mp3', gate);
    fake.held.set('d.mp3', gate);
    page.run.startUploads(SCOPE);
    await vi.waitFor(() => expect([...copied].sort()).toEqual(['a.mp3', 'b.mp3', 'c.mp3', 'd.mp3']));
    release();
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.added).toBe(4));
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).copies).toBeNull());
  });

  it('copies nothing with the flag off', async () => {
    const page = await visit({ resume: false });
    page.run.bindUploads(SCOPE, { api: server().api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3')]);
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(device.folders.size).toBe(0);
    expect(page.state.snapshotOf(SCOPE).items[0].keep).toBeUndefined();
  });

  it('lets every copy go when the list is cleared, and on sign-out', async () => {
    const page = await visit();
    page.run.bindUploads(SCOPE, { api: server().api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3')]);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items[0]?.keep).toBe('copy'));
    page.run.clearList(SCOPE);
    await vi.waitFor(() => expect(device.folders.size).toBe(0));
    await page.run.addSongs(SCOPE, [plain('b.mp3')]);
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).items[0]?.keep).toBe('copy'));
    page.run.endUploadRuns();
    await vi.waitFor(() => expect(device.folders.size).toBe(0));
  });

  it('never holds or touches a handle to the member’s own files', async () => {
    const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
    const fs = node.getBuiltinModule('node:fs') as { readFileSync(path: string, encoding: 'utf8'): string };
    const code = fs.readFileSync(`${node.cwd()}/src/cloud/uploadPage/uploadCopies.ts`, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
    // it may ask whether a song has a handle, never reach through one
    expect(code).not.toMatch(/\.(handle|root)\s*(\.|\?\.|!|\(|\[)|requestPermission|queryPermission|showOpenFilePicker|showDirectoryPicker|getAsFileSystemHandle/);
    // every removal is in the copies' own folders, reached from the private file system's root
    const removers = [...code.matchAll(/([\w$.?]+)\.removeEntry\(/g)].map((match) => match[1].replace(/\?$/, ''));
    expect(new Set(removers)).toEqual(new Set(['dir', 'copies', 'root']));
    expect(code).toMatch(/const root = await opfsRoot\(\)/);
  });
});

describe('choosing songs again', () => {
  it('finds songs chosen from the folder above, tells two of one name apart, and says how many it found', async () => {
    let page = await visit({ copies: false });
    page.run.bindUploads(SCOPE, { api: server().api, workspaceId: 'ws' });
    await page.run.addSongs(SCOPE, [plain('a.mp3', 'Crates/a.mp3', 7), plain('a.mp3', 'Other/a.mp3', 9), plain('b.mp3', 'Crates/b.mp3', 7)]);
    await vi.waitFor(() => expect(keptRows()).toHaveLength(3));

    page = await visit({ copies: false });
    page.run.bindUploads(SCOPE, { api: server().api, workspaceId: 'ws' });
    await vi.waitFor(() => expect(page.state.snapshotOf(SCOPE).tally.away).toBe(3));
    const first = await page.run.addSongs(SCOPE, [plain('a.mp3', 'Music/Other/a.mp3', 9)]);
    expect(first).toMatchObject({ added: 0, found: 1, left: 2 });
    expect(page.words.foundWords(1, 2)).toBe('Found 1 song of this list. It carries on from where it stopped. 2 still need choosing.');
    const run = page.state.existingRun(SCOPE)!;
    const back = [...run.entries.values()].find((entry) => entry.file);
    expect(back?.key.startsWith('Other/a.mp3')).toBe(true);
    const rest = await page.run.addSongs(SCOPE, [plain('a.mp3', 'Music/Crates/a.mp3', 7), plain('b.mp3', 'Music/Crates/b.mp3', 7)]);
    expect(rest).toMatchObject({ added: 0, found: 2, left: 0 });
  });

  it('takes a dropped file the browser gives no handle for, as a plain file', async () => {
    await visit();
    const { handlesFromDrop } = await import('./uploadHandles');
    class Item { kind = 'file'; constructor(private readonly file: File) {} getAsFileSystemHandle() { return Promise.resolve(null); } getAsFile() { return this.file; } }
    vi.stubGlobal('DataTransferItem', Item);
    try {
      const transfer = { items: [new Item(song('from-an-app.mp3'))] } as unknown as DataTransfer;
      expect(await handlesFromDrop(transfer, true)).toMatchObject({ chosen: [{ path: 'from-an-app.mp3' }], skipped: 0 });
      // as before with the flag off: nothing without a handle
      expect(await handlesFromDrop(transfer, false)).toEqual({ chosen: [], skipped: 0 });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('counts what a dropped folder left out, without reading it (T-20261130-1e0a)', async () => {
    await visit();
    const { handlesFromDrop } = await import('./uploadHandles');
    const read: string[] = [];
    const file = (name: string) => ({ kind: 'file', name, getFile: async () => { read.push(name); return song(name); } });
    const folder = { kind: 'directory', name: 'Crates', values: async function* () { yield file('a.mp3'); yield file('cover.jpg'); yield file('notes.txt'); } };
    class Item { kind = 'file'; getAsFileSystemHandle() { return Promise.resolve(folder); } getAsFile() { return null; } }
    vi.stubGlobal('DataTransferItem', Item);
    try {
      expect(await handlesFromDrop({ items: [new Item()] } as unknown as DataTransfer, true)).toMatchObject({ chosen: [{ path: 'Crates/a.mp3' }], skipped: 2 });
      expect(read).toEqual(['a.mp3']);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
