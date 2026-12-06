import { describe, expect, it } from 'vitest';
import { QUICK_FOR_MS, quickPoll } from './quickPoll';

describe('a request about to go into the mix is read quickly (T-20261124-ea27)', () => {
  it('reads quickly while a request has just been accepted, then settles back', () => {
    const since = new Map<string, number>();
    expect(quickPoll([{ request_id: 'a', status: 'sent' }], 0, since)).toBe(false);
    expect(quickPoll([{ request_id: 'a', status: 'accepted' }], 1000, since)).toBe(true);
    expect(quickPoll([{ request_id: 'a', status: 'accepted' }], 1000 + QUICK_FOR_MS - 1, since)).toBe(true);
    expect(quickPoll([{ request_id: 'a', status: 'accepted' }], 1000 + QUICK_FOR_MS, since)).toBe(false);
  });

  it('forgets a request once it has been added, so a new accept is quick again', () => {
    const since = new Map<string, number>();
    quickPoll([{ request_id: 'a', status: 'accepted' }], 0, since);
    expect(quickPoll([{ request_id: 'a', status: 'played' }], 5000, since)).toBe(false);
    expect(since.size).toBe(0);
    expect(quickPoll(undefined, 5000, since)).toBe(false);
  });
});
