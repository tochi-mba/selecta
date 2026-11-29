// The guest's one link (flag `rooms.guest_invite`, T-20261126-ec51): "Host your own night with
// SelectaDJ" shows only once a request of this guest's has been accepted, never before, and only
// when the server says the room may show it. It is a plain link to the front page: nothing is
// added to the address, the room's address is not passed along, and the room stays open.
import { afterEach, describe, expect, it, vi } from 'vitest';

type Pending = { path: string; resolve: (value: unknown) => void };
const calls: Pending[] = [];

vi.mock('../rooms/dom', async (importOriginal) => {
  const real = await importOriginal<typeof import('../rooms/dom')>();
  return { ...real, call: (path: string) => new Promise((resolve) => { calls.push({ path, resolve }); }) };
});

const song = { song_id: 7, title: 'Blue Monday', artist: 'New Order', length_s: 240 };
const WORDS: Record<string, string> = { sent: 'Sent', accepted: 'Accepted', played: 'Played' };
const mine = (status: string) => [{ request_id: 'r1', song, status, text: WORDS[status], votes: 0 }];
const view = (over: Record<string, unknown> = {}) => ({
  room_name: 'Party', room_status: 'open', guest_status: 'active', nickname: 'Fox',
  votes_on: false, requests_open: true, music_paused: false,
  now_playing: null, up_next: [], coming_up: [], waiting: [], my_requests: [], ...over,
});
const flush = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };
const link = () => document.querySelector<HTMLAnchorElement>('.g-own a');
/** The next look at the room answers with this view. */
async function look(next: Record<string, unknown>) {
  vi.advanceTimersByTime(5000);
  const reads = calls.splice(0).filter((call) => call.path.endsWith('/room-h'));
  reads.forEach((call) => call.resolve(next));
  await flush();
}

afterEach(() => { vi.useRealTimers(); document.body.innerHTML = ''; });

describe('the guest page and its one link to SelectaDJ', () => {
  it('waits for a request to be accepted, is a plain link, and goes when the room takes it off', async () => {
    vi.useFakeTimers();
    window.history.pushState({}, '', '/r/HOSTME23');
    localStorage.setItem('selecta.guest.room.HOSTME23', 'room-h');
    document.body.innerHTML = '<main id="guest"></main>';
    await import('./main');
    calls.shift()!.resolve(view({ host_invite: true }));
    await flush();
    // nothing asked for yet: no link
    expect(link()).toBeNull();

    // asked, still waiting for the host: never before the request is accepted
    await look(view({ host_invite: true, my_requests: mine('sent') }));
    expect(document.getElementById('g-requests')).not.toBeNull();
    expect(link()).toBeNull();

    // accepted: one small link, under the guest's own requests
    await look(view({ host_invite: true, my_requests: mine('accepted') }));
    const shown = link()!;
    expect(shown.textContent).toBe('Host your own night with SelectaDJ');
    expect(document.querySelectorAll('.g-own a')).toHaveLength(1);
    expect(document.getElementById('g-requests')!.contains(shown)).toBe(true);
    // a plain link to the front page: no tracking in the address, no referrer, a tab of its own
    expect(shown.getAttribute('href')).toBe('/');
    expect(shown.getAttribute('referrerpolicy')).toBe('no-referrer');
    expect(shown.getAttribute('rel')).toBe('noopener noreferrer');
    expect(shown.getAttribute('target')).toBe('_blank');
    // a keyboard reaches it like any link, and it asks for nothing
    expect(shown.tabIndex).toBe(0);
    expect(document.querySelector('.g-own input, .g-own form, .g-own button')).toBeNull();

    // it stays through the song playing
    await look(view({ host_invite: true, my_requests: mine('played') }));
    expect(link()).not.toBeNull();

    // the room no longer offers it (the flag went off, or the host took it off): it goes
    await look(view({ my_requests: mine('accepted') }));
    expect(link()).toBeNull();
    expect(document.body.textContent).not.toContain('Host your own night');
  });
});
