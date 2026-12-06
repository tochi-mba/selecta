import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import type { StoredSong } from '../media';
import { clearDeviceFindings, noteSongMeasured } from './findingsFeed';
import { MeasuringFindings } from './MeasuringFindings';
import { setTonalActivity } from './tonalActivity';

// T-20261129-50b5: Cloud's first run shows the live findings list where measuring happens: on Make
// a Mix while this device is still measuring, and on the getting-started finish.
const sha = '1'.padStart(64, '0');
const song: StoredSong = { songId: 1, identity: { content_sha256: sha, title: 'Night Drive', artist: 'Moon' }, ref: { kind: 'repick', name: 'night.mp3', size: 1 }, importedAt: 1 };
const measured = () => noteSongMeasured('w1', song, { records: async () => new Map([[sha, { sha, implementation: 't', profile: { implementation: 't', chroma: [], intro: [], outro: [], key: 'A', mode: 'minor', confidence: 0.8, camelot: '8A', durationS: 200 } }]]) }, async () => null);
const LIST = 'Found in your library so far';

beforeEach(() => { clearDeviceFindings(); setTonalActivity('idle'); });
afterEach(() => { cleanup(); setFlags(null); clearDeviceFindings(); setTonalActivity('idle'); });

describe('the findings list where Cloud measures', () => {
  it('shows on Make a Mix only while this device is still measuring', async () => {
    await act(async () => { await measured(); });
    render(<MeasuringFindings workspaceId="w1" during page />);
    expect(screen.queryByRole('heading', { name: LIST })).toBeNull();
    act(() => setTonalActivity('measuring'));
    expect(screen.getByRole('heading', { name: LIST })).toBeVisible();
    expect(screen.getByText(/Night Drive: key 8A/)).toBeVisible();
    act(() => setTonalActivity('idle'));
    expect(screen.queryByRole('heading', { name: LIST })).toBeNull();
  });

  it('shows on the finish whatever has been measured, reads the account’s matches only with them on, and draws nothing empty', async () => {
    const cloud = vi.fn(async () => []) as never;
    const { container } = render(<MeasuringFindings workspaceId="w1" cloud={cloud} />);
    expect(container).toBeEmptyDOMElement();
    expect(cloud).not.toHaveBeenCalled();
    await act(async () => { await measured(); });
    expect(screen.getByRole('heading', { name: LIST })).toBeVisible();
    cleanup();
    setFlags({ 'cloud.brain': true, 'discover.harmonic': true, 'cloud.device_analysis': true });
    render(<MeasuringFindings workspaceId="w2" cloud={cloud} />);
    await act(async () => { await Promise.resolve(); });
    expect(cloud).toHaveBeenCalledWith('/discoveries?limit=3');
  });
});
