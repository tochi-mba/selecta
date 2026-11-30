import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Api } from '../api';
import { resetChecks, UPLOAD_CHECKED_EVENT } from '../uploadChecks';
import { stateOf } from './uploadPageWords';
import { addFiles, bindUploads, endUploadRuns, startUploads } from './uploadRun';
import { UPLOAD_TUNING } from './uploadRunEngine';
import { snapshotOf } from './uploadRunState';

// Upload music with `storage.upload_check_worker`: a song whose bytes are all sent says Checking
// while a SelectaDJ worker checks it, the next songs go meanwhile, and the run ends once every
// check has answered, each song with its own answer.

const SCOPE = 'ws';
const PART = 4;
const song = (name: string) => new File(['0123456789'], name, { type: 'audio/mpeg' });

function fakeApi() {
  const completed: string[] = [];
  let made = 0;
  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    if (path === '/uploads') return { uploads: [] };
    if (path === '/uploads/checks') return { uploads: [] };
    if (path === '/uploads/plan') {
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      return { uploads: files.map((file, index) => ({
        index, name: file.name, refused: null, duplicate_of: null, same_as: null,
        session: { id: `up-${made++}-${file.name}`, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: Math.ceil(file.size / PART), status: 'uploading' },
      })) };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (!found) throw new Error(`unexpected ${method} ${path}`);
    const [, id, tail] = found;
    if (tail === '/parts') {
      const [number] = (JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers;
      return { part_urls: { [String(number)]: `put://${id}/${number}` } };
    }
    if (tail === '/complete') { completed.push(id); return { status: 'checking', upload: { id } }; }
    return { upload: { id, name: '', size: 10, status: 'uploading', error: null }, uploaded_parts: [] };
  }) as Api;
  return { api, completed };
}

const run = () => snapshotOf(SCOPE);
const stateBy = (name: string) => run().items.find((item) => item.name === name)?.state;
const answer = (upload: string, status: string, extra: Record<string, unknown> = {}) =>
  window.dispatchEvent(new CustomEvent(UPLOAD_CHECKED_EVENT, { detail: { upload, status, ...extra } }));
const before = { ...UPLOAD_TUNING };

beforeEach(() => {
  UPLOAD_TUNING.hash = async (file) => `sha-${(file as File).name}`;
  UPLOAD_TUNING.retryMs = () => 1;
  UPLOAD_TUNING.put = async (_url, body, _signal, onProgress) => {
    onProgress(body.size);
    return { ok: true, status: 200 };
  };
});

afterEach(() => {
  endUploadRuns();
  resetChecks();
  Object.assign(UPLOAD_TUNING, before);
});

describe('songs a worker checks', () => {
  it('say Checking, let the next songs go, and the run ends with each answer', async () => {
    const { api, completed } = fakeApi();
    bindUploads(SCOPE, { api, workspaceId: 'ws' });
    addFiles(SCOPE, ['one.mp3', 'two.mp3', 'three.mp3', 'notes.mp3'].map(song));
    void startUploads(SCOPE);
    // every song is sent although none has its answer yet: nothing waits on a check
    await vi.waitFor(() => { expect(completed).toHaveLength(4); });
    await vi.waitFor(() => { expect(run().items.every((item) => item.state === 'verifying')).toBe(true); });
    expect(stateOf(run().items[0]).words).toBe('Checking');
    expect(run().running).toBe(true);
    const id = (name: string) => completed.find((one) => one.endsWith(name))!;
    answer(id('one.mp3'), 'accepted', { asset_id: id('one.mp3') });
    answer(id('two.mp3'), 'accepted', { asset_id: id('two.mp3') });
    answer(id('notes.mp3'), 'rejected', { rejection_code: 'not_audio', error: 'This file isn’t a supported audio format, whatever its name says.' });
    await vi.waitFor(() => { expect(stateBy('notes.mp3')).toBe('skipped'); });
    expect(run().running).toBe(true); // three.mp3 still being checked
    answer(id('three.mp3'), 'rejected', { rejection_code: 'upload_check_failed', error: 'SelectaDJ could not finish checking this file. Upload it again to try once more.' });
    await vi.waitFor(() => { expect(run().running).toBe(false); });
    expect(stateBy('one.mp3')).toBe('added');
    expect(stateBy('two.mp3')).toBe('added');
    expect(stateBy('three.mp3')).toBe('failed'); // worth another go: Try again
    expect(run().tally.added).toBe(2);
  });
});
