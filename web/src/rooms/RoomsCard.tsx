import { accountFlagOn, flagOn } from '../flags';
import { lockedTo, type Account, type Page } from '../cloud/api';

// Rooms on the overview and on the Account page: one card that says where the account stands
// with Rooms and offers the one thing to do next.
//
// - The account has Rooms: an invitation to open one.
// - Only a plan unlocks them: a locked teaser naming the plan, and the way to it.
// - Rooms are switched off: nothing at all.
//
// With `rooms.first_free` on, an account whose plan has no Rooms has one free room, and the card
// follows it (the account says where it stands: `rooms.first_free`):
//
// - available: "Host your first room free", and the way to the room page.
// - in use: the free room is open, and the way back to it.
// - used: the locked teaser again, saying so plainly: "You've hosted your free room. Rooms are
//   part of Premium."
//
// With the flag off the account says nothing about a free room and the card is exactly as it was.

export type FirstRoomState = 'available' | 'in_use' | 'used';

/** Where the account's one free room stands, or null when there is nothing to say about one. */
export function firstRoomOf(account: Pick<Account, 'rooms'> | null): FirstRoomState | null {
  return account?.rooms?.first_free ?? null;
}

/** A plan's name as it is said: "premium" is Premium. */
export function planWords(plan: string | null | undefined): string {
  const id = plan || 'premium';
  return `${id[0].toUpperCase()}${id.slice(1)}`;
}

/** Whether the Account page of a shared shell shows the card. An account with Rooms on its plan
 * finds them in the shell's own places, so the card is for the teaser and for the free room. */
export function roomsCardShown(account: Account): boolean {
  if (lockedTo(account, 'rooms')) return true;
  return firstRoomOf(account) !== null && (firstRoomOf(account) === 'used' || accountFlagOn('rooms', account.features));
}

export function RoomsCard({ account, go, toRooms }: {
  account: Account;
  go: (page: Page) => void;
  /** Where the room page is, in a shell that keeps it somewhere other than Listen. */
  toRooms?: () => void;
}) {
  const locked = lockedTo(account, 'rooms');
  const first = firstRoomOf(account);
  const openRooms = toRooms ?? (() => go('listen'));
  if (first === 'used') {
    // spent: the teaser, with the honest line. For a day after the room ends the account still
    // has the room page (to read how the night went), so the plan's name comes from the account.
    const name = planWords(locked ?? account.rooms?.plan);
    return (
      <section className="cloud-card cloud-locked" data-first-room="used">
        <div><p className="cloud-eyebrow cloud-caps">{name} feature</p><h2>Host a request room</h2><p>You’ve hosted your free room. Rooms are part of {name}.</p></div>
        <button onClick={() => go('billing')}>Explore {name}</button>
      </section>
    );
  }
  if (locked) {
    const name = planWords(locked);
    return <section className="cloud-card cloud-locked"><div><p className="cloud-eyebrow cloud-caps">{name} feature</p><h2>Host a request room</h2><p>Share a QR code so guests can add requests to your set. Rooms are part of {name}.</p></div><button onClick={() => go('billing')}>Explore {name}</button></section>;
  }
  if (!flagOn('rooms')) return null;
  if (first === 'available') {
    const name = planWords(account.rooms?.plan);
    return (
      <section className="cloud-card cloud-locked" data-first-room="available">
        <div><p className="cloud-eyebrow cloud-caps">Rooms</p><h2>Host your first room free</h2><p>Share a QR code so guests can add requests to your set. Your first room is on us, with no card. After that, Rooms are part of {name}.</p></div>
        <button onClick={openRooms}>Open your free room</button>
      </section>
    );
  }
  if (first === 'in_use') {
    return (
      <section className="cloud-card cloud-locked" data-first-room="in_use">
        <div><p className="cloud-eyebrow cloud-caps">Rooms</p><h2>Your free room is open</h2><p>Guests join with its code and ask for songs until you close it.</p></div>
        <button onClick={openRooms}>Go to your room</button>
      </section>
    );
  }
  return <section className="cloud-card cloud-locked"><div><p className="cloud-eyebrow cloud-caps">Rooms</p><h2>Host a request room</h2><p>Share a QR code so guests can add requests to your set.</p></div><button onClick={() => go('listen')}>Open a room</button></section>;
}
