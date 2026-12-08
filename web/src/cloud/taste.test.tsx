import type { Request } from '../api';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccountFeatures, setFlags } from '../flags';
import { FavouriteHeart, OftenSkipped } from './FavouriteHeart';
import { ListeningTracker } from './listeningTracker';
import { connectTaste, isFavourite, LISTEN_BATCH, noteListening, readTaste, sendListening, setFavourite, tasteForMixes, waitingListening } from './taste';
import { ListeningSwitch, LucyRemembers } from './TasteSettings';

// The member's taste in Cloud (cloud/taste.ts): read once, hearts that are true or absent,
// listening events in small batches that stop when the switch is off, and the Settings cards.

const ON = { 'learning.taste_graph': true, 'learning.favourites': true, 'learning.listening_events': true, 'learning.lucy_memory': true };
const SUMMARY = { favourite_song_ids: [1], often_skipped_song_ids: [2], song_priors: { 1: 0.15, 2: -0.12 }, learn_from_listening: true };

type Call = { path: string; method: string; body?: unknown; keepalive?: boolean };
let calls: Call[];

function server(answer: (call: Call) => unknown = () => ({})): Request {
  return vi.fn(async (path: string, init: RequestInit = {}) => {
    const call = { path, method: init.method ?? 'GET', body: init.body ? JSON.parse(String(init.body)) : undefined, keepalive: init.keepalive };
    calls.push(call);
    if (path === '/taste/summary') return SUMMARY;
    const said = answer(call);
    if (said instanceof Error) throw said;
    return said;
  }) as unknown as Request;
}

beforeEach(() => { calls = []; setAccountFeatures(ON); });
afterEach(() => { connectTaste(null); setAccountFeatures(null); setFlags(null); vi.useRealTimers(); });

describe('the taste store', () => {
  it('asks nothing in Local mode or with the flag off', async () => {
    expect(await readTaste()).toBeNull();
    setAccountFeatures({ ...ON, 'learning.taste_graph': false });
    connectTaste(server());
    expect(await readTaste()).toBeNull();
    expect(calls).toEqual([]);
  });

  it('reads the summary once a minute at most and gives the mixes their priors', async () => {
    connectTaste(server());
    await readTaste();
    await readTaste();
    expect(calls.filter((call) => call.path === '/taste/summary')).toHaveLength(1);
    const mixes = await tasteForMixes();
    expect(mixes?.priors.get(1)).toBe(0.15);
    expect(mixes?.skipped.has(2)).toBe(true);
  });

  it('shows a favourite at once and puts it back when the server says no', async () => {
    connectTaste(server((call) => (call.path === '/taste/favourites/3' && call.method === 'PUT' ? new Error('no') : {})));
    await readTaste();
    await setFavourite(4, true);
    expect(isFavourite(4)).toBe(true);
    await expect(setFavourite(3, true)).rejects.toThrow('no');
    expect(isFavourite(3)).toBe(false);
    expect(calls.map((call) => `${call.method} ${call.path}`)).toContain('PUT /taste/favourites/4');
  });

  it('sends listening in batches, the rest with keepalive on the way out, and stops when learning is off', async () => {
    connectTaste(server((call) => (call.path === '/taste/listening-events' ? { recorded: 1, learning: call.body && (call.body as { events: unknown[] }).events.length < 3 } : {})));
    await readTaste();
    noteListening({ song_id: 5, event: 'complete', heard_seconds: 200 });
    expect(waitingListening()).toHaveLength(1);
    await sendListening(true);
    const sent = calls.find((call) => call.path === '/taste/listening-events');
    expect(sent).toMatchObject({ method: 'POST', keepalive: true, body: { events: [{ song_id: 5, event: 'complete', heard_seconds: 200 }] } });

    for (let n = 0; n < LISTEN_BATCH; n += 1) noteListening({ song_id: 6, event: 'skip', heard_seconds: 4 });
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    // that batch was answered "learning off": nothing more is noted here
    noteListening({ song_id: 7, event: 'skip', heard_seconds: 3 });
    expect(waitingListening()).toEqual([]);
  });
});

describe('the Cloud player notes what was heard', () => {
  const mix = [{ song_id: 10 }, { song_id: 11 }, { song_id: 12 }];
  function follow() {
    const noted = vi.fn();
    let now = 0;
    const tracker = new ListeningTracker(noted, () => now);
    const at = (position: number, songTime: number, seconds = 1) => { now += seconds * 1000; tracker.observe(true, { phase: 'playing', position, songTime, duration: 200 }, mix); };
    return { noted, at, tracker };
  }

  it('says complete for a song heard through, and skip for one left in its first 30 seconds', () => {
    const { noted, at } = follow();
    for (let second = 0; second <= 150; second += 1) at(0, second);
    at(1, 0);
    for (let second = 0; second <= 12; second += 1) at(1, second);
    at(2, 0);
    expect(noted).toHaveBeenNthCalledWith(1, { song_id: 10, event: 'complete', heard_seconds: 150 });
    expect(noted).toHaveBeenNthCalledWith(2, { song_id: 11, event: 'skip', heard_seconds: 12 });
  });

  it('counts a jump to the transition as a skip, and says nothing for a song that never played or another device', () => {
    const { noted, at, tracker } = follow();
    for (let second = 0; second <= 8; second += 1) at(0, second);
    at(0, 175);
    for (let second = 176; second <= 199; second += 1) at(0, second);
    at(1, 0);
    expect(noted).toHaveBeenCalledWith({ song_id: 10, event: 'skip', heard_seconds: 8 });
    noted.mockClear();
    tracker.observe(false, { phase: 'playing', position: 1, songTime: 40, duration: 200 }, mix);
    at(2, 0);
    expect(noted).not.toHaveBeenCalled();
  });
});

describe('the heart and the quiet line', () => {
  it('is absent until the favourites are known, then true to them', async () => {
    const { container } = render(<FavouriteHeart songId={1} name="Ocean by Kai" />);
    expect(container).toBeEmptyDOMElement();
    connectTaste(server());
    await act(async () => { await readTaste(); });
    const heart = screen.getByRole('button', { name: 'Take Ocean by Kai out of your favourites' });
    expect(heart).toHaveAttribute('aria-pressed', 'true');
    await act(async () => { fireEvent.click(heart); });
    expect(screen.getByRole('button', { name: 'Add Ocean by Kai to your favourites' })).toHaveAttribute('aria-pressed', 'false');
    expect(calls).toContainEqual(expect.objectContaining({ path: '/taste/favourites/1', method: 'DELETE' }));
  });

  it('says "You often skip this" only for a song the account often skips', async () => {
    connectTaste(server());
    render(<><OftenSkipped songId={2} /><OftenSkipped songId={1} /></>);
    await act(async () => { await readTaste(); });
    expect(screen.getAllByText('You often skip this')).toHaveLength(1);
  });
});

describe('Settings', () => {
  it('turns learning off on the server and says what that means', async () => {
    connectTaste(server((call) => (call.path === '/taste/settings' ? { learn_from_listening: false } : {})));
    render(<ListeningSwitch />);
    const toggle = await screen.findByRole('switch', { name: 'Learn from what I play and skip' });
    expect(toggle).toBeChecked();
    await act(async () => { fireEvent.click(toggle); });
    expect(calls).toContainEqual(expect.objectContaining({ path: '/taste/settings', method: 'PUT', body: { learn_from_listening: false } }));
    expect(screen.getByRole('switch', { name: 'Learn from what I play and skip' })).not.toBeChecked();
    expect(screen.getByText(/nothing you play is saved/)).toBeInTheDocument();
  });

  it('lists what Lucy remembers, adds a house rule and forgets one', async () => {
    let rules = [{ id: 'r1', kind: 'explicit', words: 'No explicit songs before 9pm', created_at: 1 }];
    const request = server((call) => {
      if (call.path === '/taste/memory' && call.method === 'GET') return { rules, most: 50 };
      if (call.path === '/taste/memory' && call.method === 'POST') return { id: 'r2', kind: 'explicit', words: (call.body as { value: string }).value, created_at: 2 };
      if (call.method === 'DELETE') { rules = []; return { forgotten: true }; }
      return {};
    });
    render(<LucyRemembers request={request} />);
    expect(await screen.findByText('No explicit songs before 9pm')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('A house rule for Lucy'), { target: { value: 'Keep it clean' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Remember this' })); });
    expect(screen.getByText('Keep it clean')).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Forget: No explicit songs before 9pm' })); });
    expect(screen.queryByText('No explicit songs before 9pm')).toBeNull();
    expect(calls).toContainEqual(expect.objectContaining({ path: '/taste/memory/r1', method: 'DELETE' }));
  });

  it('shows no Lucy card with its flag off', () => {
    setAccountFeatures({ ...ON, 'learning.lucy_memory': false });
    const { container } = render(<LucyRemembers request={server()} />);
    expect(container).toBeEmptyDOMElement();
  });
});
