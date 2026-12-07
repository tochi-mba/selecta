import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SessionState } from './playbackWire';
import { SleepTimerChoice, sleepMinutesLeft, useSleepTimer } from './SleepTimer';

const session = (over: Partial<SessionState> = {}): SessionState => ({
  mix_revision_id: null, song_index: 0, offset_ms: 0, anchor_at: 0, state: 'playing', active_device_id: 'laptop',
  lease_expires_at: null, seq: 3, ...over,
});

describe('devices.sleep_timer (ADR-0475 G2 64)', () => {
  let now = 1000;
  beforeEach(() => { vi.useFakeTimers(); now = 1000; });
  afterEach(() => { vi.useRealTimers(); });

  it('pauses on the speaker once the server clock passes the deadline, and only there', async () => {
    const send = vi.fn(async () => true);
    const serverNow = () => now;
    renderHook(() => useSleepTimer({ enabled: true, session: session({ sleep_at: 1000 + 90 }), speakingHere: true, serverNow, send }));
    const remote = vi.fn(async () => true);
    renderHook(() => useSleepTimer({ enabled: true, session: session({ sleep_at: 1000 + 90 }), speakingHere: false, serverNow, send: remote }));
    now += 60; await act(async () => { vi.advanceTimersByTime(60_000); });
    expect(send).not.toHaveBeenCalled();
    now += 30; await act(async () => { vi.advanceTimersByTime(30_000); });
    expect(send).toHaveBeenCalledWith('pause');
    expect(remote).not.toHaveBeenCalled();
  });

  it('does nothing while paused, with no deadline, or with the flag off', async () => {
    const send = vi.fn(async () => true);
    const serverNow = () => now;
    renderHook(() => useSleepTimer({ enabled: true, session: session({ state: 'paused', sleep_at: 1001 }), speakingHere: true, serverNow, send }));
    renderHook(() => useSleepTimer({ enabled: true, session: session(), speakingHere: true, serverNow, send }));
    renderHook(() => useSleepTimer({ enabled: false, session: session({ sleep_at: 1001 }), speakingHere: true, serverNow, send }));
    now += 120; await act(async () => { vi.advanceTimersByTime(120_000); });
    expect(send).not.toHaveBeenCalled();
  });

  it('offers minutes and Off, and says how long is left', () => {
    expect(sleepMinutesLeft(1000 + 61, 1000)).toBe(2);
    expect(sleepMinutesLeft(null, 1000)).toBeNull();
    const send = vi.fn(async () => true);
    const { rerender } = render(<SleepTimerChoice sleepAt={null} serverNow={1000} send={send} />);
    fireEvent.change(screen.getByLabelText(/Sleep timer/), { target: { value: '30' } });
    expect(send).toHaveBeenCalledWith('set_sleep', { minutes: 30 });
    rerender(<SleepTimerChoice sleepAt={1000 + 30 * 60} serverNow={1000} send={send} />);
    expect(screen.getByRole('status').textContent).toMatch(/fades out in 30 minutes/);
    fireEvent.change(screen.getByLabelText(/Sleep timer/), { target: { value: 'off' } });
    expect(send).toHaveBeenLastCalledWith('set_sleep', { minutes: null });
  });
});
