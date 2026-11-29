import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import type { StudioActivity } from './deviceStudio';

// Phase 4 (cloud.one_mixer): Make a Mix is the shared mixer for every Cloud account, so the mix it
// makes is the current mix; the separate cloud library card stays only with the flag off. The
// mixers themselves are stood in by markers, so this file tests only which one the page draws.

vi.mock('../views/Mixes', () => ({ Mixes: () => <section aria-label="Shared mixer" /> }));
vi.mock('./hosted/HostedMakeAMix', () => ({
  HostedMakeAMix: ({ browserMixer }: { browserMixer: unknown }) => <section aria-label="Cloud library card">{browserMixer ? 'with the browser mixer a press away' : ''}</section>,
}));
vi.mock('../views/Mix', async () => {
  const react = await import('react');
  const { ExportElsewhere: offer } = await import('../views/exportElsewhere');
  return { Mix: () => <p>{react.useContext(offer) ? 'Export offers the cloud file' : 'Export as before'}</p> };
});

const { CloudShellPages } = await import('./CloudShellPages');
const { gettingReady } = await import('./TransitionsGettingReady');
const { setShellHomes } = await import('./musicHomes');
const { PLAYS_MEANWHILE } = await import('./CloudSongsAnalysis');
type Context = Parameters<typeof CloudShellPages>[0]['at'];

function page(route: Context['route'], { coexisting = true, hostedRender = true, api = vi.fn() as unknown }: { coexisting?: boolean; hostedRender?: boolean; api?: unknown } = {}) {
  const at = {
    api, moreItems: [{ id: 'uploads', path: '/upload', label: 'Upload music' }], cloud: vi.fn(), request: vi.fn(), workspaceId: 'ws-1', route,
    on: (id: string) => (id === 'cloud.hosted_render' ? hostedRender : true),
    shared: { status: { counts: { ready: 4 } }, setView: () => {} },
    data: { mix: [], name: 'Current mix', can_undo: false }, mixProblem: false,
    now: { phase: 'idle' }, shellPlayer: { togglePause: vi.fn() }, playback: { view: null },
    newMember: false, lucyHere: false, coexisting, mixReady: 4, connected: 4, localExport: null,
    importLive: { phase: 'idle' }, setSpine: vi.fn(), setSpineAsked: vi.fn(),
  } as unknown as Context;
  return render(<>{CloudShellPages({ at })}</>);
}

afterEach(() => {
  cleanup();
  setFlags(null);
});

describe('Make a Mix for an account with songs in both places', () => {
  it('with cloud.one_mixer off, keeps the separate card, the shared mixer one press away', () => {
    setFlags({ 'cloud.one_mixer': false, 'cloud.hosted_render': true });
    page({ page: 'mixes', tab: 'browse' });
    expect(screen.getByRole('region', { name: 'Cloud library card' })).toHaveTextContent('with the browser mixer a press away');
    expect(screen.queryByRole('region', { name: 'Shared mixer' })).toBeNull();
  });

  it('with cloud.one_mixer on, draws the shared mixer and no card', () => {
    setFlags({ 'cloud.one_mixer': true, 'cloud.hosted_render': true });
    page({ page: 'mixes', tab: 'browse' });
    expect(screen.getByRole('region', { name: 'Shared mixer' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Cloud library card' })).toBeNull();
  });

  it('draws the shared mixer for an account without the cloud studio, whatever the flag', () => {
    for (const on of [false, true]) {
      setFlags({ 'cloud.one_mixer': on, 'cloud.hosted_render': false });
      page({ page: 'mixes', tab: 'browse' }, { hostedRender: false });
      expect(screen.getByRole('region', { name: 'Shared mixer' })).toBeInTheDocument();
      cleanup();
    }
  });

  it('offers the cloud file in the editor’s Export panel only with the flag, the cloud studio and both places', () => {
    setFlags({ 'cloud.one_mixer': true, 'cloud.hosted_render': true });
    page({ page: 'edit', draft: null });
    expect(screen.getByText('Export offers the cloud file')).toBeInTheDocument();
    cleanup();
    page({ page: 'edit', draft: null }, { coexisting: false });
    expect(screen.getByText('Export as before')).toBeInTheDocument();
    cleanup();
    setFlags({ 'cloud.one_mixer': false, 'cloud.hosted_render': true });
    page({ page: 'edit', draft: null });
    expect(screen.getByText('Export as before')).toBeInTheDocument();
  });
});

describe('Make a Mix in the one shell (cloud.one_shell)', () => {
  afterEach(() => setShellHomes(null));

  it('draws the shared mixer for an account with songs in both places, whatever cloud.one_mixer says', () => {
    setFlags({ 'cloud.one_shell': true, 'cloud.one_mixer': false, 'cloud.hosted_render': true });
    setShellHomes({ device: true, cloud: true });
    page({ page: 'mixes', tab: 'browse' });
    expect(screen.getByRole('region', { name: 'Shared mixer' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Cloud library card' })).toBeNull();
    cleanup();
    // and the editor's Export panel can make the file in the cloud library
    page({ page: 'edit', draft: null });
    expect(screen.getByText('Export offers the cloud file')).toBeInTheDocument();
  });

  it('says where the cloud studio is with the uploaded songs, under the mixer, and that a mix does not wait', async () => {
    setFlags({ 'cloud.one_shell': true, 'cloud.one_mixer': false, 'cloud.hosted_render': true });
    setShellHomes({ device: true, cloud: true });
    const api = vi.fn(async () => ({ songs: [], totals: { waiting: 2, running: 0, done: 0, failed: 0, total: 2 }, estimate_s: null, waiting_for: 'worker', worker_seen: false, moving: false }));
    page({ page: 'mixes', tab: 'browse' }, { api });
    const said = await screen.findByRole('region', { name: 'Your cloud library songs' });
    expect(said).toHaveTextContent('0 of 2 songs');
    expect(said).toHaveTextContent('Waiting for a SelectaDJ server to start. Nothing is lost; it carries on when one does.');
    expect(said).toHaveTextContent(PLAYS_MEANWHILE);
    // asked once, the way the older card asked on opening
    expect(api).toHaveBeenCalledWith('/hosted/songs/prepare', { method: 'POST', body: '{}' }, 'ws-1');
    // it comes after the mixer, so the page starts the same for every account
    expect(screen.getByRole('region', { name: 'Shared mixer' }).compareDocumentPosition(said) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('says nothing about analysis with the flag off, for an account without a cloud library, or once every song is analysed', async () => {
    const api = vi.fn(async () => ({ songs: [], totals: { waiting: 0, running: 0, done: 1, failed: 0, total: 1 }, estimate_s: null }));
    setFlags({ 'cloud.one_shell': true, 'cloud.hosted_render': true });
    setShellHomes({ device: true, cloud: true });
    page({ page: 'mixes', tab: 'browse' }, { api });
    await vi.waitFor(() => expect(api).toHaveBeenCalled());
    expect(screen.queryByRole('region', { name: 'Your cloud library songs' })).toBeNull();
    cleanup();
    api.mockClear();
    setShellHomes({ device: true, cloud: false });
    page({ page: 'mixes', tab: 'browse' }, { api, coexisting: false });
    setShellHomes(null);
    setFlags({ 'cloud.one_shell': false, 'cloud.one_mixer': true, 'cloud.hosted_render': true });
    page({ page: 'mixes', tab: 'browse' }, { api });
    expect(api).not.toHaveBeenCalled();
  });
});

describe('Getting transitions ready', () => {
  const activity = (over: Partial<StudioActivity>): StudioActivity => ({ making: null, waiting: 0, made: 0, ...over });
  it('is said while the mix’s own transitions are being prepared, never for a request’s alone', () => {
    expect(gettingReady(null)).toBe(false);
    expect(gettingReady(activity({}))).toBe(false);
    expect(gettingReady(activity({ waiting: 1 }))).toBe(true);
    expect(gettingReady(activity({ making: { a: 1, b: 2, forRequest: false } }))).toBe(true);
    expect(gettingReady(activity({ making: { a: 1, b: 2, forRequest: true } }))).toBe(false);
  });
});
