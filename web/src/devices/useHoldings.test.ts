import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeviceHolding, Holdings } from './controller';
import { HOLDINGS_EVERY_MS, sameDevices, useHoldings } from './useHoldings';
import { setFlags } from '../flags';
import { QUIET_HOLDINGS_MS, setStreamLive } from '../cloud/quietPolls';
import { HOLDINGS_EVENT } from './useHoldings';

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

describe('holdings while the event stream is live (cloud.quiet_polls, T-20261130-8c24)', () => {
  afterEach(() => { setStreamLive(false); setFlags(null); vi.useRealTimers(); });

  it('reads once a minute and on devices.holdings, and at the old pace with the stream down or the flag off', async () => {
    vi.useFakeTimers();
    const calls: string[] = [];
    const cloud = async <T,>(path: string): Promise<T> => { calls.push(path); return { devices: [], server_time: 1 } as T; };
    const reads = () => calls.filter((path) => path === '/local-media/holdings').length;
    const step = async (ms: number) => { await act(async () => { vi.advanceTimersByTime(ms); await Promise.resolve(); await Promise.resolve(); }); };

    setFlags({ 'cloud.quiet_polls': true });
    setStreamLive(true);
    const quiet = renderHook(() => useHoldings(cloud, true, null));
    await step(0);
    expect(reads()).toBe(1);
    await step(HOLDINGS_EVERY_MS * 3);
    expect(reads()).toBe(1);
    await step(QUIET_HOLDINGS_MS - HOLDINGS_EVERY_MS * 3);
    expect(reads()).toBe(2);
    // a device reported its songs: read now
    await act(async () => { window.dispatchEvent(new Event(HOLDINGS_EVENT)); await Promise.resolve(); await Promise.resolve(); });
    expect(reads()).toBe(3);
    // the stream drops: the old pace again (read once as it changes)
    await act(async () => { setStreamLive(false); await Promise.resolve(); });
    const before = reads();
    await step(HOLDINGS_EVERY_MS);
    expect(reads()).toBe(before + 1);
    quiet.unmount();

    calls.length = 0;
    setFlags({ 'cloud.quiet_polls': false });
    setStreamLive(true);
    renderHook(() => useHoldings(cloud, true, null));
    await step(0);
    await step(HOLDINGS_EVERY_MS);
    expect(reads()).toBe(2);
  });
});

