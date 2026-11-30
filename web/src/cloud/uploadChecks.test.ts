import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Api } from './api';
import { POLL_MS, resetChecks, settledCheck, UPLOAD_CHECKED_EVENT, waitForCheck, waitingCount } from './uploadChecks';

// Uploads a SelectaDJ worker is checking (`storage.upload_check_worker`): the answer comes from the
// live updates, or from one batched read of every upload still being checked, and the batched
// read stops when nothing is waiting.

function fakeApi(answers: (ids: string[]) => { upload: string; status: string; rejection_code?: string; error?: string }[]) {
  const asked: string[][] = [];
  const api = (async (path: string, init?: RequestInit) => {
    expect(path).toBe('/uploads/checks');
    const { ids } = JSON.parse(String(init?.body)) as { ids: string[] };
    asked.push(ids);
    return { uploads: answers(ids) };
  }) as Api;
  return { api, asked };
}

afterEach(() => {
  resetChecks();
  vi.useRealTimers();
});

describe('waiting for a worker’s check', () => {
  it('hears the answer from the live updates without asking', async () => {
    const { api, asked } = fakeApi(() => []);
    const waiting = waitForCheck(api, 'ws', 'up-1');
    window.dispatchEvent(new CustomEvent(UPLOAD_CHECKED_EVENT, { detail: { upload: 'up-1', status: 'accepted', asset_id: 'up-1' } }));
    await expect(waiting).resolves.toMatchObject({ status: 'accepted', asset_id: 'up-1' });
    expect(asked).toEqual([]);
    expect(waitingCount()).toBe(0);
  });

  it('asks once for every upload still being checked, and stops when none is', async () => {
    vi.useFakeTimers();
    let round = 0;
    const { api, asked } = fakeApi((ids) => {
      round += 1;
      return ids.map((id) => (round === 1 && id === 'b'
        ? { upload: id, status: 'checking' }
        : { upload: id, status: id === 'b' ? 'rejected' : 'accepted', ...(id === 'b' ? { rejection_code: 'not_audio', error: 'Not audio.' } : {}) }));
    });
    const a = waitForCheck(api, 'ws', 'a');
    const b = waitForCheck(api, 'ws', 'b');
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(asked).toEqual([['a', 'b']]);
    await expect(a).resolves.toMatchObject({ status: 'accepted' });
    expect(waitingCount()).toBe(1);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(asked).toEqual([['a', 'b'], ['b']]);
    await expect(b).resolves.toMatchObject({ status: 'rejected', rejection_code: 'not_audio', error: 'Not audio.' });
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(asked).toHaveLength(2);
  });

  it('a finished answer is passed straight on, and a checking one is waited for', async () => {
    const { api } = fakeApi(() => []);
    await expect(settledCheck(api, 'ws', 'x', { status: 'accepted' })).resolves.toEqual({ status: 'accepted' });
    const waiting = settledCheck(api, 'ws', 'y', { status: 'checking' });
    window.dispatchEvent(new CustomEvent(UPLOAD_CHECKED_EVENT, { detail: { upload: 'y', status: 'rejected', rejection_code: 'upload_check_failed' } }));
    await expect(waiting).resolves.toMatchObject({ status: 'rejected', rejection_code: 'upload_check_failed' });
  });
});
