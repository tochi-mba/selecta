import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { configureConnection, reportOk, reportUnreachable } from './connection';
import { BATCH_WAIT_MS, startConnectionReports } from './connectionReports';

// cloud.connection_reports: a tab reports how its connection went, in batches, with nothing but
// the kind and length of each episode.

let sent: { body: { episodes: Record<string, unknown>[] }; keepalive: boolean }[] = [];
let stop: (() => void) | null = null;
const send = vi.fn(async (body: string, keepalive: boolean) => { sent.push({ body: JSON.parse(body), keepalive }); });

beforeEach(() => {
  vi.useFakeTimers();
  sent = [];
  send.mockClear();
  setFlags(null);
  configureConnection({ reset: true, probe: async () => false });
});

afterEach(() => {
  stop?.();
  stop = null;
  vi.useRealTimers();
  setFlags(null);
  configureConnection({ reset: true, probe: async () => false });
});

describe('connection reports', () => {
  it('sends a burst of episodes as one batch after the service is back, with no address or page', async () => {
    stop = startConnectionReports(send);
    for (let i = 0; i < 3; i += 1) {
      reportUnreachable();
      vi.advanceTimersByTime(1_500);
      reportOk();
    }
    expect(send).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(BATCH_WAIT_MS);
    expect(send).toHaveBeenCalledTimes(1);
    const [report] = sent;
    expect(report.keepalive).toBe(false);
    expect(report.body.episodes).toHaveLength(3);
    for (const episode of report.body.episodes) {
      expect(Object.keys(episode).sort()).toEqual(['ago_s', 'ended', 'kind', 'lasted_ms']);
      expect(episode).toMatchObject({ kind: 'unreachable', ended: 'back' });
      expect(episode.lasted_ms).toBeGreaterThanOrEqual(1_500);
    }
    expect(JSON.stringify(report.body)).not.toMatch(/http|\/api|location/);
  });

  it('sends an episode still open as the page closes, as a keepalive request', () => {
    stop = startConnectionReports(send);
    reportUnreachable();
    vi.advanceTimersByTime(4_000);
    window.dispatchEvent(new Event('pagehide'));
    expect(sent).toHaveLength(1);
    expect(sent[0].keepalive).toBe(true);
    expect(sent[0].body.episodes[0]).toMatchObject({ kind: 'unreachable', ended: 'open', lasted_ms: 4_000 });
  });

  it('sends nothing while the flag is off, and stops for this page after a 403', async () => {
    setFlags({ 'cloud.connection_reports': false });
    stop = startConnectionReports(send);
    reportUnreachable(); reportOk();
    await vi.advanceTimersByTimeAsync(BATCH_WAIT_MS);
    expect(send).not.toHaveBeenCalled();

    setFlags(null);
    stop();
    const refusing = vi.fn(async () => { throw Object.assign(new Error('flag_off'), { status: 403 }); });
    stop = startConnectionReports(refusing);
    reportUnreachable(); reportOk();
    await vi.advanceTimersByTimeAsync(BATCH_WAIT_MS);
    expect(refusing).toHaveBeenCalledTimes(1);
    reportUnreachable(); reportOk();
    await vi.advanceTimersByTimeAsync(BATCH_WAIT_MS * 2);
    expect(refusing).toHaveBeenCalledTimes(1);
  });
});
