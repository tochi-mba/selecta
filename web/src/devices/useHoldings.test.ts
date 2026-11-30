import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeviceHolding, Holdings } from './controller';
import { HOLDINGS_EVERY_MS, sameDevices, useHoldings } from './useHoldings';

const device = (overrides: Partial<DeviceHolding> = {}): DeviceHolding => ({
  device_id: 'dev-1',
  name: 'Living Room Mac',
  last_seen_at: 1000,
  online: true,
  songs: 42,
  reported_at: 500,
  ...overrides,
});

describe('useHoldings (T-20261130-ec66)', () => {
  const originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState');

  beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
  });

  afterEach(() => {
    vi.useRealTimers();
    if (originalVisibility) Object.defineProperty(document, 'visibilityState', originalVisibility);
    else delete (document as unknown as Record<string, unknown>).visibilityState;
  });

  it('treats last_seen_at-only changes as equal so idle polls do not redraw the Cloud shell', () => {
    const a = [device({ last_seen_at: 1000 })];
    const b = [device({ last_seen_at: 1015 })];
    expect(sameDevices(a, b)).toBe(true);
    expect(sameDevices(a, [device({ online: false })])).toBe(false);
    expect(sameDevices(a, [device({ songs: 43 })])).toBe(false);
    expect(sameDevices(a, [device({ name: 'Kitchen iPad' })])).toBe(false);
  });

  it('keeps the same devices reference across unchanged polls and pauses while hidden', async () => {
    let tick = 1000;
    const calls: string[] = [];
    const cloud = async <T,>(path: string): Promise<T> => {
      calls.push(path);
      if (path.includes('device_id=')) return { devices: [], server_time: tick, song_ids: [1, 2] } as T;
      tick += 15;
      return { devices: [device({ last_seen_at: tick })], server_time: tick, default_speaker_id: 'dev-1' } as T;
    };

    const { result, unmount } = renderHook(() => useHoldings(cloud, true, 'dev-1'));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    const firstDevices = result.current.devices;
    expect(firstDevices).toHaveLength(1);
    const pollsAfterMount = calls.filter((p) => p === '/local-media/holdings').length;
    expect(pollsAfterMount).toBe(1);

    // Next 15s poll: only last_seen_at moved -> same array reference kept!
    await act(async () => {
      vi.advanceTimersByTime(HOLDINGS_EVERY_MS);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(calls.filter((p) => p === '/local-media/holdings').length).toBe(2);
    expect(result.current.devices).toBe(firstDevices);

    // Hide the tab: interval ticks do not hit the server
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    await act(async () => {
      vi.advanceTimersByTime(HOLDINGS_EVERY_MS * 3);
      await Promise.resolve();
    });
    expect(calls.filter((p) => p === '/local-media/holdings').length).toBe(2);

    // Return to visible: refreshes immediately
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(calls.filter((p) => p === '/local-media/holdings').length).toBe(3);

    unmount();
  });
});
