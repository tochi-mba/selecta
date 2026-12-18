import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccountFeatures } from '../../flags';
import { CloudError, type Api } from '../api';
import type { UploadSession } from '../uploadParts';
import { isAudioFile, pickAudio } from './uploadFiles';
import { chipWords, headline, paceWords, RAN_OUT_OF_TIME, restWords, stateOf } from './uploadPageWords';
import { addFiles, answerDuplicates, bindUploads, clearList, endUploadRuns, removeItem, retryItem, startUploads, stopUploads } from './uploadRun';
import { UPLOAD_TUNING } from './uploadRunEngine';
import { snapshotOf } from './uploadRunState';

const SCOPE = 'ws';
const PART = 4;
const song = (name: string, body = '0123456789') => new File([body], name, { type: 'audio/mpeg' });

type Fake = { api: Api; calls: string[]; planned: string[][]; deleted: string[] };

/** A cloud library in memory. A file's name decides what happens to it. */
function fakeApi(options: { unfinished?: UploadSession[]; done?: number[]; planFails?: () => unknown } = {}): Fake {
  const calls: string[] = [];
  const planned: string[][] = [];
  const deleted: string[] = [];
  let made = 0;
  const lateSeen = new Set<string>();
  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push(`${method} ${path}`);
    if (path === '/uploads') return { uploads: options.unfinished ?? [] };
    if (path === '/uploads/plan') {
      const failure = options.planFails?.();
      if (failure) throw failure;
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      planned.push(files.map((file) => file.name));
      return { uploads: files.map((file, index) => {
        const base = { index, name: file.name, refused: null, duplicate_of: null, same_as: null, session: null };
        if (file.name.startsWith('big')) return { ...base, refused: 'This file is 612.0 MB, over the 500 MB limit per file.' };
        if (file.name.startsWith('full')) return { ...base, refused: 'That needs 0.1 GB, and 4.9 GB of 5.0 GB is in use.', refusal_code: 'quota' };
        const id = `up-${made++}-${file.name}`;
        return { ...base, duplicate_of: file.name.startsWith('have') ? 'asset-1' : null, session: { id, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: Math.ceil(file.size / PART), status: 'uploading' } };
      }) };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (!found) throw new Error(`unexpected ${path}`);
    const [, id, tail] = found;
    if (method === 'DELETE') { deleted.push(decodeURIComponent(id)); return {}; }
    if (tail === '/parts') {
      const [number] = (JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers;
      return { part_urls: { [String(number)]: `put://${id}/${number}` } };
    }
    if (tail === '/complete') {
      // ran out of time once: the second upload of the same song is kept
      if (id.includes('late') && !lateSeen.has(id.replace(/^up-\d+-/, ''))) { lateSeen.add(id.replace(/^up-\d+-/, '')); return { status: 'expired', error: 'This upload took too long and expired; please upload the file again.' }; }
      if (id.includes('tight')) return { status: 'rejected', rejection_code: 'quota', error: 'That needs 0.1 GB, and 4.9 GB of 5.0 GB is in use.' };
      if (id.includes('lapsed')) throw new CloudError("Reservation 01a21a79-2d94-7af0-b9b3-fd9faea737d3 was expired, so it can't be committed.", 400, 'invalid_upload');
      return id.includes('notes') ? { status: 'rejected', error: 'This file is not audio SelectaDJ can read.' } : { status: 'accepted' };
    }
    return { upload: { id, name: '', size: 10, status: 'uploading', error: null }, uploaded_parts: (options.done ?? []).map((number) => ({ number, etag: 'e', size: PART })) };
  }) as Api;
  return { api, calls, planned, deleted };
}

const run = () => snapshotOf(SCOPE);
const stateBy = (name: string) => run().items.find((item) => item.name === name)?.state;
const settled = () => vi.waitFor(() => { expect(run().running).toBe(false); });

let moving = 0;
let most = 0;
const before = { ...UPLOAD_TUNING };

beforeEach(() => {
  moving = 0;
  most = 0;
  UPLOAD_TUNING.hash = async (file) => `sha-${(file as File).name}`;
  UPLOAD_TUNING.retryMs = () => 1;
  UPLOAD_TUNING.put = async (_url, body, _signal, onProgress) => {
    moving += 1;
    most = Math.max(most, moving);
    await new Promise((resolve) => setTimeout(resolve, 2));
    onProgress(body.size);
    moving -= 1;
    return { ok: true, status: 200 };
  };
});

afterEach(() => {
  endUploadRuns();
  Object.assign(UPLOAD_TUNING, before);
});

describe('what goes into the list', () => {
  it('takes music by its name, and leaves out everything else and the files a system hides', () => {
    expect(isAudioFile({ name: 'a.FLAC' })).toBe(true);
    expect(isAudioFile({ name: 'cover.jpg', type: 'image/jpeg' })).toBe(false);
    expect(isAudioFile({ name: '._a.mp3', type: 'audio/mpeg' })).toBe(false);
    expect(isAudioFile({ name: 'old.wma', type: 'audio/x-ms-wma' })).toBe(false);
    expect(pickAudio([song('a.mp3'), new File(['x'], 'notes.txt')]).ignored).toBe(1);
  });

  it('adds up across choices, never lists the same file twice, and removes one or all', () => {
    bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    const first = song('a.mp3');
    expect(addFiles(SCOPE, [first, new File(['x'], 'cover.jpg')])).toEqual({ added: 1, ignored: 1, overflow: 0 });
    addFiles(SCOPE, [first, song('b.mp3')]);
    expect(run().items.map((item) => item.name)).toEqual(['a.mp3', 'b.mp3']);
    expect(run().tally.bytes).toBe(20);
    removeItem(SCOPE, run().items[0].id);
    expect(run().items.map((item) => item.name)).toEqual(['b.mp3']);
    clearList(SCOPE);
    expect(run().items).toEqual([]);
  });
});

describe('a run', () => {
  it('uploads every song, two at a time, asking about a few just before their turn', async () => {
    const fake = fakeApi();
    const onAccepted = vi.fn();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws', onAccepted });
    addFiles(SCOPE, Array.from({ length: 12 }, (_unused, index) => song(`s${index}.mp3`)));
    startUploads(SCOPE);
    expect(run().running).toBe(true);
    await settled();
    expect(run().tally.added).toBe(12);
    expect(most).toBeGreaterThan(1);
    // 2 songs at once, each with at most 2 pieces on their way
    expect(most).toBeLessThanOrEqual(4);
    // never the whole list in one question
    expect(fake.planned.length).toBeGreaterThan(1);
    expect(Math.max(...fake.planned.map((group) => group.length))).toBeLessThanOrEqual(UPLOAD_TUNING.planGroup);
    expect(onAccepted).toHaveBeenCalled();
    expect(headline(run())).toBe('All 12 songs are in your cloud library');
  });

  it('carries on a song from an upload that did not finish, without asking about it again', async () => {
    const earlier: UploadSession = { id: 'old', name: 'a.mp3', size: 10, sha256: 'sha-a.mp3', part_size: PART, part_count: 3, status: 'uploading' };
    const fake = fakeApi({ unfinished: [earlier], done: [1, 2] });
    const sent: string[] = [];
    const put = UPLOAD_TUNING.put;
    UPLOAD_TUNING.put = (url, ...rest) => { sent.push(url); return put(url, ...rest); };
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('a.mp3')]);
    startUploads(SCOPE);
    await settled();
    expect(fake.planned).toEqual([]);
    expect(sent).toEqual(['put://old/3']);
    expect(run().items[0]).toMatchObject({ state: 'added', resumed: true });
  });

  it('gives each song its own plain outcome, and never stops for one of them', async () => {
    const fake = fakeApi();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('ok.mp3'), song('big.wav'), song('full.flac'), song('notes.mp3')]);
    startUploads(SCOPE);
    await settled();
    expect(stateBy('ok.mp3')).toBe('added');
    expect(run().items.find((item) => item.name === 'big.wav')).toMatchObject({ state: 'skipped', detail: 'This file is 612.0 MB, over the 500 MB limit per file.' });
    expect(run().items.find((item) => item.name === 'full.flac')).toMatchObject({ state: 'failed', why: 'room', detail: 'There is not enough Cloud storage left for this song.' });
    expect(run().items.find((item) => item.name === 'notes.mp3')).toMatchObject({ state: 'skipped', detail: 'This file is not audio SelectaDJ can read.' });
    expect(restWords(run().tally)).toBe('2 skipped, 1 did not fit in your Cloud storage.');
  });

  it('starts an upload that ran out of time afresh by itself, and says no room or a lapse in plain words', async () => {
    const fake = fakeApi();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('late.mp3'), song('tight.mp3'), song('lapsed.mp3')]);
    startUploads(SCOPE);
    await settled();
    // asked about twice: the first upload ran out of time, the second was kept
    expect(fake.planned.flat().filter((name) => name === 'late.mp3')).toHaveLength(2);
    expect(stateBy('late.mp3')).toBe('added');
    expect(run().items.find((item) => item.name === 'tight.mp3')).toMatchObject({ state: 'failed', why: 'room', detail: 'There is not enough Cloud storage left for this song.' });
    const lapsed = run().items.find((item) => item.name === 'lapsed.mp3')!;
    expect(lapsed.state).toBe('failed');
    expect(lapsed.detail).not.toMatch(/reservation|01a21a79/i);
    expect(lapsed.detail).toBe(RAN_OUT_OF_TIME);
  });

  it('sets songs the library already has aside and asks once: skip them, or keep copies', async () => {
    const fake = fakeApi();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('have1.mp3'), song('ok.mp3'), song('have2.mp3')]);
    startUploads(SCOPE);
    await settled();
    // the run went on without an answer, and nothing is held for the two set aside
    expect(stateBy('ok.mp3')).toBe('added');
    expect(run().tally.held).toBe(2);
    expect(fake.deleted).toHaveLength(2);
    answerDuplicates(SCOPE, 'keep');
    await settled();
    expect(run().tally.added).toBe(3);
    expect(run().tally.held).toBe(0);
  });

  it('skipping leaves them as already in the library, with nothing more to ask', async () => {
    bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('have1.mp3')]);
    startUploads(SCOPE);
    await settled();
    answerDuplicates(SCOPE, 'skip');
    expect(run().tally).toMatchObject({ held: 0, already: 1 });
    expect(stateOf(run().items[0]).words).toBe('Already in your library');
  });

  it('stops everything where it is, and carries on without sending again what was sent', async () => {
    const fake = fakeApi();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    const put = UPLOAD_TUNING.put;
    let hold = true;
    UPLOAD_TUNING.put = (url, body, signal, onProgress) => (hold
      ? new Promise((_resolve, reject) => { signal?.addEventListener('abort', () => reject(new DOMException('Stopped', 'AbortError'))); })
      : put(url, body, signal, onProgress));
    addFiles(SCOPE, [song('a.mp3'), song('b.mp3'), song('c.mp3')]);
    startUploads(SCOPE);
    await vi.waitFor(() => { expect(run().tally.uploading).toBe(2); });
    stopUploads(SCOPE);
    await settled();
    expect(run().halt).toBe('member');
    expect(run().tally).toMatchObject({ stopped: 2, waiting: 1, added: 0 });
    expect(headline(run())).toBe('Stopped. 0 of 3 songs uploaded.');
    expect(chipWords(run()).lead).toBe('Uploads stopped');
    hold = false;
    const plans = fake.planned.length;
    startUploads(SCOPE);
    await settled();
    expect(run().tally.added).toBe(3);
    // the stopped songs kept their uploads: none of the three was asked about twice
    expect(fake.planned.slice(plans).flat()).toEqual([]);
  });

  it('waits out a dropped connection, then says so in its own words and offers to try again', async () => {
    bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    let fail = true;
    const put = UPLOAD_TUNING.put;
    UPLOAD_TUNING.put = (...args) => (fail ? Promise.reject(new TypeError('Failed to fetch')) : put(...args));
    addFiles(SCOPE, [song('a.mp3')]);
    startUploads(SCOPE);
    await settled();
    const item = run().items[0];
    expect(item).toMatchObject({ state: 'failed', why: 'connection' });
    expect(`${item.detail} ${stateOf(item).words}`).not.toMatch(/\bparts?\b|session|Failed to fetch/i);
    fail = false;
    retryItem(SCOPE, item.id);
    await settled();
    expect(stateBy('a.mp3')).toBe('added');
  });

  it('stops the whole run, keeping the list, when the service keeps failing', async () => {
    bindUploads(SCOPE, { api: fakeApi({ planFails: () => new CloudError('down', 503) }).api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('a.mp3'), song('b.mp3')]);
    startUploads(SCOPE);
    await settled();
    expect(run().halt).toBe('service');
    expect(run().tally.waiting).toBe(2);
    expect(run().problem).toMatch(/not answering right now/);
  });

  it('shows the upload statement a refused start carries, and uploads nothing', async () => {
    const refusal = new CloudError('Agree first', 409, 'rights_needed', { detail: { code: 'rights_needed', statement: 'I have the right.', version: 'v2', wording_sha256: 'h' } });
    bindUploads(SCOPE, { api: fakeApi({ planFails: () => refusal }).api, workspaceId: 'ws' });
    addFiles(SCOPE, [song('a.mp3')]);
    startUploads(SCOPE);
    await settled();
    expect(run().rights).toMatchObject({ statement: 'I have the right.', version: 'v2' });
    expect(run().tally.waiting).toBe(1);
  });

  it('distinguishes service unreachable from browser offline and omits ETA when stalled (T-20261130-cbb1)', () => {
    const base = { running: true, halt: null, tally: { ...run().tally, total: 5, settled: 2, bytes: 10_000, doneBytes: 4_000 }, offline: true };
    expect(headline({ ...base, waitReason: 'unreachable' })).toBe('Waiting for SelectaDJ');
    expect(headline({ ...base, waitReason: 'offline' })).toBe('Waiting for the connection');
    expect(chipWords({ ...run(), ...base, waitReason: 'unreachable' }).lead).toBe('Uploads are waiting for SelectaDJ');
    expect(chipWords({ ...run(), ...base, waitReason: 'offline' }).lead).toBe('Uploads are waiting for the connection');
    expect(paceWords(base.tally, null)).not.toMatch(/left/);
  });
});

describe('songs on their way in (cloud.upload_pipeline)', () => {
  afterEach(() => setAccountFeatures(null));

  it('lists everything chosen with the flag on, and keeps the 2,000-song list with it off', () => {
    bindUploads(SCOPE, { api: fakeApi().api, workspaceId: 'ws' });
    const many = Array.from({ length: 2001 }, (_unused, index) => song(`${index}.mp3`));
    setAccountFeatures({ 'cloud.upload_pipeline': false });
    expect(addFiles(SCOPE, many).overflow).toBe(1);
    clearList(SCOPE);
    setAccountFeatures({ 'cloud.upload_pipeline': true });
    expect(addFiles(SCOPE, many)).toMatchObject({ added: 2001, overflow: 0 });
    expect(run().items).toHaveLength(2001);
  });

  it('keeps the stored song each added upload became, and why a refused one was not taken', async () => {
    setAccountFeatures({ 'cloud.upload_pipeline': true });
    const fake = fakeApi();
    // the server names the stored song an accepted upload became, and the check's reason for a refusal
    const api = (async (path: string, init?: RequestInit) => {
      const answer = await fake.api(path, init);
      if (!path.endsWith('/complete')) return answer;
      const id = decodeURIComponent(path.split('/')[2]);
      return (answer as { status: string }).status === 'accepted' ? { ...(answer as object), asset_id: `asset-${id}` } : { ...(answer as object), rejection_code: 'not_audio' };
    }) as Api;
    bindUploads(SCOPE, { api, workspaceId: 'ws' });
    const chosen = [song('a.mp3'), song('big.mp3'), song('notes.mp3')];
    // a folder chosen in the browser says where each file came from
    Object.defineProperty(chosen[0], 'webkitRelativePath', { value: 'Music/Made in Lagos/a.mp3' });
    addFiles(SCOPE, chosen);
    startUploads(SCOPE);
    await settled();
    const by = (name: string) => run().items.find((item) => item.name === name)!;
    expect(by('a.mp3')).toMatchObject({ state: 'added', folder: 'Made in Lagos' });
    expect(by('a.mp3').asset).toMatch(/^asset-up-/);
    expect(by('big.mp3')).toMatchObject({ state: 'skipped', code: 'file_too_large' });
    expect(by('notes.mp3')).toMatchObject({ state: 'skipped', code: 'not_audio' });
  });
});

describe('song-level deduplication in upload runs', () => {
  it('settles same_song duplicates returned out of order without uploading mismatched bytes', async () => {
    const fake = fakeApi();
    const api = (async (path: string, init?: RequestInit) => {
      if (path === '/uploads/plan') {
        const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
        fake.planned.push(files.map((f) => f.name));
        // Winner is index 1 (clean FLAC); index 0 (Mixed) points same_as -> winner with same_song: true
        const winnerId = 'up-winner-clean';
        return {
          uploads: [
            {
              index: 0,
              name: files[0].name,
              refused: null,
              duplicate_of: null,
              same_as: winnerId,
              same_song: true,
              session: { id: 'up-loser-mixed', name: files[0].name, size: files[0].size, sha256: files[0].sha256, part_size: PART, part_count: 1, status: 'uploading' },
            },
            {
              index: 1,
              name: files[1].name,
              refused: null,
              duplicate_of: null,
              same_as: null,
              session: { id: winnerId, name: files[1].name, size: files[1].size, sha256: files[1].sha256, part_size: PART, part_count: 1, status: 'uploading' },
            },
          ],
        };
      }
      return fake.api(path, init);
    }) as Api;

    bindUploads(SCOPE, { api, workspaceId: 'ws' });
    addFiles(SCOPE, [
      song('Asake - Active (Mixed).flac', 'mixed-bytes'),
      song('Asake - Active.flac', 'clean-bytes'),
    ]);
    startUploads(SCOPE);
    await settled();

    expect(stateBy('Asake - Active (Mixed).flac')).toBe('already');
    expect(stateBy('Asake - Active.flac')).toBe('added');
    expect(fake.deleted).toContain('up-loser-mixed');
  });

  it('deduplicates across plan batches while letting a clean track upgrade an earlier mixed track', async () => {
    UPLOAD_TUNING.planGroup = 1;
    const fake = fakeApi();
    bindUploads(SCOPE, { api: fake.api, workspaceId: 'ws' });
    addFiles(SCOPE, [
      song('Asake - Active.flac', 'clean-flac'),
      song('ASAKE - ACTIVE (Mixed).mp3', 'mixed-mp3'),
      song('Omah Lay - Holy Ghost (Mixed).flac', 'omah-mixed'),
      song('Omah Lay - Holy Ghost.flac', 'omah-clean'),
    ]);
    startUploads(SCOPE);
    await settled();

    // First clean Active wins; subsequent Mixed Active is skipped cross-batch without hitting /uploads/plan
    expect(stateBy('Asake - Active.flac')).toBe('added');
    expect(stateBy('ASAKE - ACTIVE (Mixed).mp3')).toBe('already');
    expect(fake.planned.flat()).not.toContain('ASAKE - ACTIVE (Mixed).mp3');
    // Earlier Mixed Holy Ghost does NOT block the later Clean Holy Ghost
    expect(stateBy('Omah Lay - Holy Ghost.flac')).toBe('added');
  });
});
