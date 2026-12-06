// T-20261130-60e7: when a room ends, the Rooms page adds the room's own recap (listen.mix_recap,
// views/MixRecapCard.tsx kind "room") beside its totals: the blends heard on this device while the
// room was open, with the measurements of the mix that played them. The shell marks when the room
// opened and closed (views/mixRecap.ts); blends heard before it opened are not the room's.
import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixItem } from '../api';
import { setFlags } from '../flags';
import { clearToasts, Toaster } from '../ui/toasts';
import type { HeardBlend } from '../views/firstListen';
import { forgetRoomSpans, noteRoomOpen } from '../views/mixRecap';
import { RequestsContext } from '../views/Requests';
import { RoomPanel } from './RoomPanel';

const heardHere = vi.hoisted(() => ({ blends: [] as HeardBlend[] }));
vi.mock('../views/firstListen', async (original) => ({ ...(await original<typeof import('../views/firstListen')>()), blendsThisVisit: () => heardHere.blends }));

const NOW = 1_800_000_000;
const song = (position: number, song_id: number, bpm: number, key: string, title: string): MixItem => ({
  position, song_id, artist: 'Artist', title, duration: 200, bpm, key, locked: false, seam: null,
});
const MIX = [song(0, 11, 118, '8A', 'Opener'), song(1, 12, 122, '9A', 'Lift'), song(2, 13, 126, '10A', 'Peak')];
const blend = (from: number, into: number): HeardBlend => ({ fromIndex: from, intoIndex: into, fromSongId: MIX[from].song_id, intoSongId: MIX[into].song_id });
const OPEN = {
  room: { id: 'room-1', name: 'Garden party', status: 'open', ends_at: NOW + 3600, settings: { join_mode: 'anyone', request_mode: 'auto', votes: true, names_shown: false, display: true } },
  code: 'ABCD-EFGH', join_path: '/r/ABCDEFGH', inbox: [], coming_up: [], unfit: [], renders_left: 10, music_paused: false,
  guests: [], displays: 0, screens: [], now: NOW,
};

let current: Record<string, unknown> | null;
const settle = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(0); }); };
const press = async (name: string) => { await act(async () => { screen.getByRole('button', { name }).click(); await vi.advanceTimersByTimeAsync(0); }); };

function mount() {
  const api = vi.fn(async (path: string) => {
    if (path === '/rooms/current') return { room: current };
    if (path === '/room-recaps') return { recaps: [] };
    return { ...OPEN, room: { ...OPEN.room, status: 'ended' } };
  }) as never;
  const requests = { playback: { mix: MIX, player: { state: { phase: 'playing' } }, onMix: () => undefined }, error: '' } as never;
  return render(<RequestsContext.Provider value={requests}><RoomPanel api={api} workspaceId="ws-1" origin="https://app.test" /><Toaster /></RequestsContext.Provider>);
}

beforeEach(() => { vi.useFakeTimers(); setFlags({}); forgetRoomSpans(); heardHere.blends = []; });
afterEach(() => { clearToasts(); setFlags(null); forgetRoomSpans(); vi.useRealTimers(); });

describe('the room, in numbers', () => {
  it('counts the blends heard while the room was open once it ends', async () => {
    // one blend before the room opened, then one while it was open
    heardHere.blends = [blend(0, 1)];
    noteRoomOpen('room-1', heardHere.blends.length);
    heardHere.blends = [blend(0, 1), blend(1, 2)];
    current = OPEN;
    mount();
    await settle();
    expect(screen.queryByRole('heading', { name: 'The room, in numbers' })).toBeNull();
    await press('Room options');
    await act(async () => { screen.getByRole('menuitem', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    current = null;
    await act(async () => { within(screen.getByRole('alertdialog', { name: 'Close Garden party?' })).getByRole('button', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    const card = screen.getByRole('region', { name: 'The room, in numbers' });
    const blends = within(card).getByText('Blends heard').nextElementSibling as HTMLElement;
    expect(blends.querySelector('b')).toHaveTextContent(/^1$/);
    expect(blends).toHaveTextContent('2 songs');
    // the peak of the room's own blend, Lift into Peak; 9A to 10A sit together
    expect(card).toHaveTextContent('126 BPM');
    expect(card).toHaveTextContent('1 of 1');
  });

  it('is not drawn with listen.mix_recap off, or for a room this visit never saw open', async () => {
    heardHere.blends = [blend(0, 1), blend(1, 2)];
    current = OPEN;
    const visit = mount();
    await settle();
    await press('Room options');
    await act(async () => { screen.getByRole('menuitem', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    current = null;
    await act(async () => { within(screen.getByRole('alertdialog', { name: 'Close Garden party?' })).getByRole('button', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.queryByRole('region', { name: 'The room, in numbers' })).toBeNull();
    visit.unmount();

    setFlags({ 'listen.mix_recap': false });
    noteRoomOpen('room-1', 0);
    current = OPEN;
    mount();
    await settle();
    await press('Room options');
    await act(async () => { screen.getByRole('menuitem', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    current = null;
    await act(async () => { within(screen.getByRole('alertdialog', { name: 'Close Garden party?' })).getByRole('button', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.queryByRole('region', { name: 'The room, in numbers' })).toBeNull();
  });
});
