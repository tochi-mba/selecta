// The first room is on us on the host's room page (flag `rooms.first_free`). The server says
// where the free room stands with each read of the room, and each room says whether it is the
// free one. Before: the page says the room is free, on what terms, and that it is used once it
// opens. During: one calm line, once, and a Close question that says closing uses it up. After:
// tonight in numbers stays, with the plain line and the way to Plan & billing. With the flag off
// the server says none of it and the page is the one it was.
import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { clearToasts, Toaster } from '../ui/toasts';
import { RoomPanel } from './RoomPanel';

type Answer = Record<string, unknown>;
const NOW = 1_800_000_000;
const TERMS = { plan: 'premium', plan_label: 'Premium', max_guests: 100, max_hours: 12 };
const first = (state: string) => ({ state, ...TERMS });
const USED = 'You’ve hosted your free room. Rooms are part of Premium.';

function room(over: Answer = {}): Answer {
  return {
    room: { id: 'room-1', name: 'First party', status: 'open', ends_at: NOW + 3600, settings: { join_mode: 'anyone', request_mode: 'auto', votes: true, names_shown: false, display: false, max_guests: 80, max_hours: 6, host_invite: true } },
    code: 'ABCD-EFGH', join_path: '/r/ABCDEFGH', inbox: [], coming_up: [], unfit: [], renders_left: 10, music_paused: false,
    guests: [], displays: 0, screens: [], now: NOW, first_free: true, ...over,
  };
}

/** What the server answers: the current room, where the free room stands, and what a press returns. */
let current: Answer | null;
let free: Answer | null;
let pressed: Answer;
let recaps: { room_id: string; lines: string[] }[];
let calls: { path: string; method: string; body?: string }[];
const onPlans = vi.fn();

function mount(locked?: string, plans = true, pastRecaps = false) {
  const api = vi.fn(async (path: string, init: RequestInit = {}) => {
    calls.push({ path, method: init.method ?? 'GET', body: typeof init.body === 'string' ? init.body : undefined });
    if (path === '/rooms/current') return free ? { room: current, first_free: free } : { room: current };
    if (path === '/room-recaps') return { recaps };
    return pressed;
  }) as never;
  return render(<><RoomPanel api={api} workspaceId="ws-1" origin="https://app.test" locked={locked} pastRecaps={pastRecaps} onPlans={plans ? onPlans : undefined} /><Toaster /></>);
}
const settle = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(0); }); };
const press = async (name: string) => { await act(async () => { screen.getByRole('button', { name }).click(); await vi.advanceTimersByTimeAsync(0); }); };

beforeEach(() => {
  vi.useFakeTimers();
  calls = []; current = null; free = null; pressed = room(); recaps = [];
  onPlans.mockClear();
  localStorage.clear();
  // the build has every room feature on, so the rounds group and the recap are where they'd be
  setFlags({});
});
afterEach(() => { clearToasts(); setFlags(null); vi.useRealTimers(); });

describe('before the free room opens', () => {
  it('says it is free, on the server’s terms, and that it is used once it opens', async () => {
    free = first('available');
    mount();
    await settle();
    expect(screen.getByText('Your first room is on us')).toBeInTheDocument();
    const terms = screen.getByTestId('free-room-terms');
    expect(terms).toHaveTextContent('Free, with no card: up to 100 guests, for up to 12 hours.');
    expect(terms).toHaveTextContent('You get one free room, and it is used when you open it, so open it when your guests are on their way.');
    expect(terms).toHaveTextContent('Rooms after this one are part of Premium.');
    // the button carries the terms for someone who can't see them beside it
    const open = screen.getByRole('button', { name: 'Open my free room' });
    expect(open).toHaveAttribute('aria-describedby', terms.id);
    expect(screen.queryByRole('button', { name: 'Open room' })).toBeNull();
  });

  it('opens it with one press, says once that this is the free room, and shows its one line', async () => {
    free = first('available');
    mount();
    await settle();
    current = room();
    await press('Open my free room');
    // the room opens with the host's answer to "Let guests' transition reactions shape my DJ engine", unticked to begin with (T-20261129-20f7)
    expect(calls).toContainEqual({ path: '/rooms', method: 'POST', body: JSON.stringify({ name: 'Party', settings: { learn_from_guests: false } }) });
    expect(screen.getByText('Party is open. This is your free room. Share the code to let guests in.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'First party' })).toBeInTheDocument();
    // the room's own limits, as it opened with them
    expect(screen.getByTestId('free-room-note')).toHaveTextContent('This is your free room: up to 80 guests, for up to 6 hours. Closing it uses it up, and rooms after this one are part of Premium.');
  });
});

describe('what the host chose before opening', () => {
  it('opens the room learning from guests only when the host ticks it', async () => {
    mount();
    await settle();
    await act(async () => { screen.getByRole('checkbox', { name: /Let guests’ transition reactions shape my DJ engine/ }).click(); });
    current = room({ first_free: false });
    await press('Open room');
    expect(calls).toContainEqual({ path: '/rooms', method: 'POST', body: JSON.stringify({ name: 'Party', settings: { learn_from_guests: true } }) });
  });

  it('has no learning box with rooms.learn_from_guests off, and opens with nothing to say about it', async () => {
    setFlags({ 'rooms.learn_from_guests': false });
    mount();
    await settle();
    expect(screen.queryByRole('checkbox', { name: /shape my DJ engine/ })).toBeNull();
    current = room({ first_free: false });
    await press('Open room');
    expect(calls).toContainEqual({ path: '/rooms', method: 'POST', body: JSON.stringify({ name: 'Party', settings: {} }) });
  });
});

describe('while the free room is open', () => {
  it('shows its one line on the first visit only, and never takes it away mid-visit', async () => {
    current = room(); free = first('in_use');
    const visit = mount();
    await settle();
    expect(screen.getByTestId('free-room-note')).toBeInTheDocument();
    // the next reads of the room leave it where it is
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(screen.getByTestId('free-room-note')).toBeInTheDocument();
    visit.unmount();
    // back on the page later: it has been said
    mount();
    await settle();
    expect(screen.getByRole('heading', { name: 'First party' })).toBeInTheDocument();
    expect(screen.queryByTestId('free-room-note')).toBeNull();
  });

  it('says before closing that closing uses it up, and afterwards keeps the night’s numbers', async () => {
    current = room(); free = first('in_use');
    recaps = [{ room_id: 'room-1', lines: ['First party: tonight in numbers', '12 guests', '31 requests'] }];
    mount();
    await settle();
    await press('Room options');
    await act(async () => { screen.getByRole('menuitem', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    const ask = screen.getByRole('alertdialog', { name: 'Close First party?' });
    expect(ask).toHaveTextContent('This is your free room, and closing it uses it up: the next room needs Premium.');
    expect(ask).not.toHaveTextContent('You can open a new room afterwards.');
    pressed = room({ room: { ...(room().room as object), status: 'ended' } });
    current = null; free = first('used');
    await act(async () => { within(ask).getByRole('button', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    await settle();
    // no form for another room: the plain line, the way to plans, and tonight in numbers
    const used = screen.getByTestId('free-room-used');
    expect(used).toHaveTextContent(USED);
    expect(screen.queryByRole('button', { name: /Open (my free )?room/ })).toBeNull();
    expect(screen.getByTestId('room-recap')).toHaveTextContent('12 guests');
    await act(async () => { within(used).getByRole('button', { name: 'Explore Premium' }).click(); });
    expect(onPlans).toHaveBeenCalledTimes(1);
  });

  it('says nothing about a free room to a host who has moved to a plan with Rooms', async () => {
    // the room was the free one, but the server no longer speaks of a free room at all
    current = room(); free = null;
    mount();
    await settle();
    expect(screen.getByRole('heading', { name: 'First party' })).toBeInTheDocument();
    expect(screen.queryByTestId('free-room-note')).toBeNull();
    await press('Room options');
    await act(async () => { screen.getByRole('menuitem', { name: 'Close room' }).click(); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole('alertdialog', { name: 'Close First party?' })).toHaveTextContent('You can open a new room afterwards.');
  });
});

describe('after the free room', () => {
  it('is the locked page with the plain line once the plan locks Rooms again', async () => {
    free = first('used');
    mount('premium');
    await settle();
    expect(screen.getByRole('heading', { name: 'Rooms Premium' })).toBeInTheDocument();
    expect(screen.getByTestId('free-room-used')).toHaveTextContent(USED);
    expect(screen.queryByText(/Share a QR code at a party/)).toBeNull();
    // a locked plan does not keep asking: one read, as before
    await act(async () => { await vi.advanceTimersByTimeAsync(9000); });
    expect(calls.filter((call) => call.path === '/rooms/current')).toHaveLength(1);
  });

  it('keeps tonight in numbers above the line a day later, when the plan locks the recap too (T-20261129-2b49)', async () => {
    free = first('used');
    recaps = [{ room_id: 'room-1', lines: ['First party: tonight in numbers', '12 guests', '30 requests'] }];
    mount('premium', true, true);
    await settle();
    const recap = screen.getByTestId('room-recap');
    expect(recap).toHaveTextContent('First party has ended.');
    expect(recap).toHaveTextContent('12 guests');
    expect(recap.compareDocumentPosition(screen.getByTestId('free-room-used')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // and above the teaser for a host whose rooms came with a plan they have left
    free = null;
    mount('premium', true, true);
    await settle();
    expect(screen.getAllByTestId('room-recap')).toHaveLength(2);
    expect(screen.getByText(/Share a QR code at a party/)).toBeInTheDocument();
  });

  it('asks for no recap where the recap is off for its own reasons', async () => {
    free = first('used');
    recaps = [{ room_id: 'room-1', lines: ['First party: tonight in numbers', '12 guests'] }];
    mount('premium');
    await settle();
    expect(screen.queryByTestId('room-recap')).toBeNull();
    expect(calls.some((call) => call.path === '/room-recaps')).toBe(false);
  });

  it('offers no button where the shell gives it no way to the plans', async () => {
    free = first('used');
    mount('premium', false);
    await settle();
    expect(screen.getByTestId('free-room-used')).toHaveTextContent(USED);
    expect(screen.queryByRole('button', { name: 'Explore Premium' })).toBeNull();
  });
});

describe('with the flag off', () => {
  it('a host with Rooms sees the page as it was', async () => {
    mount();
    await settle();
    expect(screen.getByText('Request room')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open room' })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/free room|first room/i);
    current = room({ first_free: false });
    pressed = room({ first_free: false });
    await press('Open room');
    expect(screen.getByText('Party is open. Share the code to let guests in.')).toBeInTheDocument();
    expect(screen.queryByTestId('free-room-note')).toBeNull();
  });

  it('a plan without Rooms sees the teaser as it was', async () => {
    mount('premium');
    await settle();
    expect(screen.getByText('Share a QR code at a party and let guests ask for songs from your library, from their own phones. Rooms are part of Premium.')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/free room|first room/i);
  });
});

describe('the guests’ link, in the room’s settings', () => {
  it('lets the host take it off their room, and is absent with its flag off', async () => {
    current = room(); free = null;
    const visit = mount();
    await settle();
    const box = screen.getByRole('checkbox', { name: 'Guests see a link to SelectaDJ' });
    expect(box).toBeChecked();
    pressed = room({ room: { ...(room().room as object), settings: { ...((room().room as { settings: object }).settings), host_invite: false } } });
    await act(async () => { box.click(); await vi.advanceTimersByTimeAsync(0); });
    expect(calls).toContainEqual({ path: '/rooms/room-1/settings', method: 'PATCH', body: JSON.stringify({ host_invite: false }) });
    expect(screen.getByRole('checkbox', { name: 'Guests see a link to SelectaDJ' })).not.toBeChecked();
    visit.unmount();

    setFlags({ 'rooms.guest_invite': false });
    mount();
    await settle();
    expect(screen.queryByRole('checkbox', { name: 'Guests see a link to SelectaDJ' })).toBeNull();
    expect(document.body.textContent).not.toContain('Guests see a link to SelectaDJ');
  });
});
