import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { configureConnection, getConnection, probeNow, reportOffline, reportUnreachable, subscribe } from './connection';
import { BACK_AFTER_MS, ConnectionBanner } from './ConnectionBanner';

// devices.background_play: time a page spends hidden is not an outage anyone saw. A phone that
// locks drops its connections; coming back, the outage counts only the time the person was there
// for, so "Back online" is never said for merely having been away, and nothing is said before
// the connection has been checked again.

let visibility: DocumentVisibilityState = 'visible';
let online = true;
let answers: boolean[] = [];
const probe = vi.fn(async () => answers.shift() ?? false);

const show = (next: DocumentVisibilityState) => {
  visibility = next;
  document.dispatchEvent(new Event('visibilitychange'));
};

beforeEach(() => {
  vi.useFakeTimers({ now: 1_800_000_000_000 });
  answers = [];
  probe.mockClear();
  configureConnection({ reset: true, probe });
  visibility = 'visible';
  online = true;
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
  Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online });
  // the store listens to the page from its first listener on
  subscribe(() => undefined)();
});

afterEach(() => {
  delete (document as { visibilityState?: unknown }).visibilityState;
  delete (navigator as { onLine?: unknown }).onLine;
  vi.useRealTimers();
  configureConnection({ reset: true, probe: async () => false });
});

const away = (ms: number) => vi.setSystemTime(Date.now() + ms);

describe('an outage while the page was hidden', () => {
  it('does not count the hidden time, so coming back says no "Back online"', async () => {
    show('hidden');
    away(60_000);
    reportUnreachable(); // a request failed while the phone was locked
    away(10 * 60_000);
    answers = [true];
    show('visible');
    await act(async () => { await probeNow(); });
    expect(getConnection().status).toBe('online');
    expect(getConnection().downFor).toBeLessThan(BACK_AFTER_MS);
  });

  it('still counts the part the person saw before the page hid', async () => {
    reportUnreachable();
    away(5_000);
    show('hidden');
    away(10 * 60_000);
    answers = [true];
    show('visible');
    await act(async () => { await probeNow(); });
    expect(getConnection().downFor).toBeGreaterThanOrEqual(5_000);
    expect(getConnection().downFor).toBeLessThan(60_000);
  });

  it('counts all of it with the flag off, as before', async () => {
    setFlags({ 'devices.background_play': false });
    show('hidden');
    reportUnreachable();
    away(10 * 60_000);
    answers = [true];
    show('visible');
    await act(async () => { await probeNow(); });
    expect(getConnection().downFor).toBeGreaterThanOrEqual(10 * 60_000);
  });
});

describe('the banner on coming back', () => {
  it('says nothing about being offline while the connection is checked again', async () => {
    let answer!: (value: boolean) => void;
    probe.mockImplementationOnce(() => new Promise<boolean>((resolve) => { answer = resolve; }));
    show('hidden');
    online = false;
    reportOffline();
    away(10 * 60_000);
    render(<ConnectionBanner />);
    act(() => show('visible'));
    expect(screen.queryByText(/You’re offline/)).toBeNull();
    // the check answers no: now it is said
    await act(async () => { answer(false); await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getByText(/You’re offline/)).toBeTruthy();
  });
});
