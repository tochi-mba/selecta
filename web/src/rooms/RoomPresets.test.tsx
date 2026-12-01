import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { PresetPicker, presetSettings, RoomVibe, SavePreset } from './RoomPresets';
import { vibeLine } from './vibeWords';

// Room presets (rooms.presets) and the room's lean for the host (rooms.vibe_pulse).

const PRESETS = [
  { id: 'builtin:house_party', name: 'House Party', builtin: true, settings: { rounds: true, learn_from_guests: false } },
  { id: 'p1', name: 'Friday', builtin: false, settings: { rounds: false, learn_from_guests: true } },
];
type Api = <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;
const api = (answer: (path: string, init?: RequestInit) => unknown) => vi.fn(async (path: string, init?: RequestInit) => answer(path, init)) as unknown as Api & ReturnType<typeof vi.fn>;

afterEach(() => setFlags(null));

describe('presets', () => {
  it('offers the ready-made presets and the host’s own, and hands back the one chosen', async () => {
    const choose = vi.fn();
    const asked = api(() => ({ presets: PRESETS }));
    render(<PresetPicker api={asked} workspaceId="w1" chosen="" choose={choose} />);
    const picker = await screen.findByLabelText('Start from');
    expect(asked).toHaveBeenCalledWith('/room-presets', {}, 'w1');
    expect(screen.getByRole('option', { name: 'House Party' })).toBeInTheDocument();
    fireEvent.change(picker, { target: { value: 'p1' } });
    expect(choose).toHaveBeenCalledWith(PRESETS[1]);
    fireEvent.change(picker, { target: { value: '' } });
    expect(choose).toHaveBeenLastCalledWith(null);
  });

  it('is gone with rooms.presets off, and asks nothing', () => {
    setFlags({ 'rooms.presets': false });
    const asked = api(() => ({ presets: PRESETS }));
    const { container } = render(<><PresetPicker api={asked} workspaceId="w1" chosen="" choose={vi.fn()} /><SavePreset api={asked} workspaceId="w1" settings={{}} tell={vi.fn()} /></>);
    expect(container).toBeEmptyDOMElement();
    expect(asked).not.toHaveBeenCalled();
  });

  it('saves the settings in hand under a name and says so', async () => {
    const tell = vi.fn();
    const asked = api((_path, init) => ({ id: 'p2', name: JSON.parse(String(init?.body)).name, builtin: false, settings: {} }));
    render(<SavePreset api={asked} workspaceId="w1" settings={{ rounds: false }} tell={tell} />);
    fireEvent.click(screen.getByRole('button', { name: 'Save as preset' }));
    fireEvent.change(screen.getByLabelText('Preset name'), { target: { value: 'Late set' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save' })); });
    expect(asked).toHaveBeenCalledWith('/room-presets', { method: 'POST', body: JSON.stringify({ name: 'Late set', settings: { rounds: false } }) }, 'w1');
    expect(tell).toHaveBeenCalledWith('Saved as “Late set”. Choose it next time you open a room.');
  });

  it('never keeps the plan’s limits or the crate in a preset', () => {
    expect(presetSettings({ rounds: true, max_guests: 80, max_hours: 6, renders_per_hour: 10, crate_song_ids: [1, 2] })).toEqual({ rounds: true });
  });
});

describe('the room’s vibe for the host', () => {
  it('says which way guests lean, in words that name nobody', async () => {
    const asked = api(() => ({ vibe_pulse: { higher: 3, steady: 1, chill: 0, total: 4, direction: 'higher' } }));
    render(<RoomVibe api={asked} workspaceId="w1" base="/rooms/r1" live />);
    expect(await screen.findByTestId('room-vibe')).toHaveTextContent('Room vibe: Lift energy (4 guests)');
  });

  it('says nothing before any guest has, or with the flag off', () => {
    expect(vibeLine({ higher: 0, steady: 0, chill: 0, total: 0, direction: null })).toBeNull();
    expect(vibeLine({ higher: 0, steady: 1, chill: 0, total: 1, direction: 'steady' })).toBe('Keep pace (1 guest)');
    setFlags({ 'rooms.vibe_pulse': false });
    const asked = api(() => ({}));
    const { container } = render(<RoomVibe api={asked} workspaceId="w1" base="/rooms/r1" live />);
    expect(container).toBeEmptyDOMElement();
    expect(asked).not.toHaveBeenCalled();
  });
});
