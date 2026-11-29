// The Rooms card on the overview and the Account page (flag `rooms.first_free`): it follows the
// account's one free room. Available: "Host your first room free". Open: the way back to it.
// Used: the locked teaser with the plain line. With the flag off the account says nothing about
// a free room and the card is exactly the one it was.
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Account } from '../cloud/api';
import { setAccountFeatures } from '../flags';
import { cloudAccount } from '../test/cloudAccount';
import { firstRoomOf, RoomsCard, roomsCardShown } from './RoomsCard';

const USED = 'You’ve hosted your free room. Rooms are part of Premium.';

function show(account: Account, toRooms?: () => void) {
  const go = vi.fn();
  setAccountFeatures(account.features);
  const view = render(<RoomsCard account={account} go={go} toRooms={toRooms} />);
  return { go, ...view };
}
const free = (over: Partial<Account> = {}): Account => ({ ...cloudAccount(), features: { rooms: true }, ...over });

afterEach(() => setAccountFeatures(null));

describe('the Rooms card and the first room on us', () => {
  it('invites a plan without Rooms to host its first room free, and leads to the room page', async () => {
    const { go } = show(free({ rooms: { first_free: 'available', plan: 'premium' } }));
    expect(screen.getByRole('heading', { name: 'Host your first room free' })).toBeInTheDocument();
    expect(screen.getByText(/Your first room is on us, with no card\. After that, Rooms are part of Premium\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Open your free room' }));
    expect(go).toHaveBeenCalledWith('listen');
  });

  it('goes where the shell keeps the room page when it is told', async () => {
    const toRooms = vi.fn();
    const { go } = show(free({ rooms: { first_free: 'available', plan: 'premium' } }), toRooms);
    await userEvent.click(screen.getByRole('button', { name: 'Open your free room' }));
    expect(toRooms).toHaveBeenCalledTimes(1);
    expect(go).not.toHaveBeenCalled();
  });

  it('says the free room is open while it runs, and leads back to it', async () => {
    const toRooms = vi.fn();
    show(free({ rooms: { first_free: 'in_use', plan: 'premium' } }), toRooms);
    expect(screen.getByRole('heading', { name: 'Your free room is open' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Go to your room' }));
    expect(toRooms).toHaveBeenCalledTimes(1);
  });

  it('is the locked teaser again once the room is used, and says so plainly', async () => {
    const { go } = show({ ...cloudAccount(), features: { rooms: false }, feature_locks: { rooms: 'premium' }, rooms: { first_free: 'used', plan: 'premium' } });
    expect(screen.getByText('Premium feature')).toBeInTheDocument();
    expect(screen.getByText(USED)).toBeInTheDocument();
    expect(screen.queryByText(/first room/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Explore Premium' }));
    expect(go).toHaveBeenCalledWith('billing');
  });

  it('says the same in the day the host still has the room page', () => {
    show(free({ rooms: { first_free: 'used', plan: 'premium' } }));
    expect(screen.getByText(USED)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Explore Premium' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open a room' })).toBeNull();
  });

  it('with the flag off is exactly the card it was', () => {
    const teaser = show({ ...cloudAccount(), features: { rooms: false }, feature_locks: { rooms: 'premium' }, rooms: { first_free: null } });
    expect(teaser.container.innerHTML).toBe('<section class="cloud-card cloud-locked"><div><p class="cloud-eyebrow cloud-caps">Premium feature</p><h2>Host a request room</h2><p>Share a QR code so guests can add requests to your set. Rooms are part of Premium.</p></div><button>Explore Premium</button></section>');
    teaser.unmount();
    const host = show({ ...cloudAccount({ plan: 'premium' }), features: { rooms: true } });
    expect(host.container.innerHTML).toBe('<section class="cloud-card cloud-locked"><div><p class="cloud-eyebrow cloud-caps">Rooms</p><h2>Host a request room</h2><p>Share a QR code so guests can add requests to your set.</p></div><button>Open a room</button></section>');
    host.unmount();
    const off = show({ ...cloudAccount(), features: { rooms: false } });
    expect(off.container.innerHTML).toBe('');
  });

  it('shows on the Account page for the teaser and for the free room, never for a plan with Rooms', () => {
    expect(roomsCardShown({ ...cloudAccount(), features: { rooms: false }, feature_locks: { rooms: 'premium' } })).toBe(true);
    expect(roomsCardShown(free({ rooms: { first_free: 'available', plan: 'premium' } }))).toBe(true);
    expect(roomsCardShown(free({ rooms: { first_free: 'in_use', plan: 'premium' } }))).toBe(true);
    expect(roomsCardShown(free({ rooms: { first_free: 'used', plan: 'premium' } }))).toBe(true);
    expect(roomsCardShown({ ...cloudAccount({ plan: 'premium' }), features: { rooms: true }, rooms: { first_free: null } })).toBe(false);
    expect(roomsCardShown({ ...cloudAccount({ plan: 'premium' }), features: { rooms: true } })).toBe(false);
    expect(firstRoomOf(null)).toBeNull();
  });
});
