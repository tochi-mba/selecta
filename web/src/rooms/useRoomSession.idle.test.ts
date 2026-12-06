import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ROOM_EVENT, useRoomSession } from './useRoomSession';

// T-20261129-2b49: on a plan without Rooms the shell's room session reads the room once, and keeps
// reading only while one is open (a host who downgraded mid-party), since that plan cannot open
// another. A plan with Rooms reads every minute while none is open, for one opened elsewhere.
const OPEN = { room: { room: { id: 'room-1', name: 'Friday', status: 'open' }, code: 'ABCD-EFGH', guests: [], inbox: [], coming_up: [] } };
let answer: unknown;
let reads: number;
const api = vi.fn(async (path: string) => {
  if (path !== '/rooms/current') return {};
  reads += 1;
  return answer;
}) as never;

const settle = async (ms = 0) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

beforeEach(() => { vi.useFakeTimers(); reads = 0; answer = { room: null }; });
afterEach(() => { vi.useRealTimers(); });

describe('the room session on a plan without Rooms', () => {
  it('reads once while no room is open, where a plan with Rooms reads every minute', async () => {
    const locked = renderHook(() => useRoomSession({ api, workspaceId: 'ws', enabled: true, idle: false }));
    await settle();
    await settle(150_000);
    expect(reads).toBe(1);
    locked.unmount();
    reads = 0;
    renderHook(() => useRoomSession({ api, workspaceId: 'ws', enabled: true }));
    await settle();
    await settle(150_000);
    expect(reads).toBe(3);
  });

  it('keeps reading a room still open, and stops once it has ended', async () => {
    answer = OPEN;
    const { result } = renderHook(() => useRoomSession({ api, workspaceId: 'ws', enabled: true, idle: false }));
    await settle();
    expect(result.current?.code).toBe('ABCD-EFGH');
    await settle(8_000);
    expect(reads).toBe(2);
    answer = { room: null };
    await settle(8_000);
    expect(result.current).toBeNull();
    await settle(150_000);
    expect(reads).toBe(3);
  });

  it('reads again when this page says a room changed, and not on coming back with none open', async () => {
    renderHook(() => useRoomSession({ api, workspaceId: 'ws', enabled: true, idle: false }));
    await settle();
    window.dispatchEvent(new Event('online'));
    await settle(300);
    expect(reads).toBe(1);
    window.dispatchEvent(new Event(ROOM_EVENT));
    await settle(300);
    expect(reads).toBe(2);
  });
});
