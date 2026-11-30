import { FormEvent, useState } from 'react';
import { useFlag } from '../flags';
import { Action } from '../ui/controls';
import { ELLIPSIS } from '../ui/format';
import { Icon, type IconName } from '../ui/Icon';
import { showProblem, showToast } from '../ui/toasts';
import { PresetPicker, SavePreset, type RoomPreset } from './RoomPresets';

// No room yet: what a room is in one line, the one thing to do (name it, Open room), and the
// three things a host wants to know before sharing a code with a room full of people.
//
// `free` (flag `rooms.first_free`): this would be the host's one free room. The page says so
// before the press, with the terms it runs on and that it is used once it opens, because a host
// who opens it to look around has spent it. The numbers are the server's, never written here.
//
// `rooms.presets`: "Start from" a ready-made preset or one of the host's own, and "Save as
// preset" for what is chosen here. `rooms.learn_from_guests`: the box that lets guests' reactions
// shape the host's DJ engine, unticked to begin with (T-20261129-20f7); with that flag off the box
// is gone and the room learns as rooms always did.

/** The terms of the host's free room, as `GET /rooms/current` gives them. */
export type FreeRoom = { state: 'available' | 'in_use' | 'used'; plan: string; plan_label: string; max_guests: number; max_hours: number };

/** The host's plan from catalogue v3 on (`billing.plans_v3`), as `GET /rooms/current` gives it:
 * the rooms it opens this month, each one's size, and a Party Night Pass (`billing.party_pass`). */
export type RoomTier = {
  plan: string; plan_label: string;
  rooms_per_month: number | null; opened_this_month: number | null; resets_at: number | null;
  max_guests: number | null; max_hours: number | null;
  party_pass: { state: 'ready' | 'in_use' | 'used' | 'expired'; expires_at: number } | null;
};

/** One line on what the next room can be, from the server's numbers only. Null when there is
 * nothing to say (a plan before v3, or a plan without Rooms and no pass). */
export function tierWords(tier: RoomTier | null): string | null {
  if (!tier) return null;
  if (tier.party_pass?.state === 'ready') return 'Your Party Night Pass is ready: this room opens on Pro’s terms, for up to 100 guests and 12 hours.';
  if (tier.max_guests == null || tier.max_hours == null) return null;
  const size = `up to ${tier.max_guests} guests for up to ${tier.max_hours} hours`;
  if (tier.rooms_per_month == null) return tier.plan === 'free' ? null : `${tier.plan_label} rooms: ${size}, with no monthly limit.`;
  const left = Math.max(0, tier.rooms_per_month - (tier.opened_this_month ?? 0));
  if (left === 0) {
    const back = tier.resets_at ? new Date(tier.resets_at * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' }) : 'the 1st';
    return `You’ve opened this month’s ${tier.rooms_per_month} ${tier.plan_label} rooms. They come back on ${back}.`;
  }
  return `${left} of ${tier.rooms_per_month} ${tier.plan_label} rooms left this month, each for ${size}.`;
}

const POINTS: { icon: IconName; title: string; words: string }[] = [
  { icon: 'users', title: 'Guests join in seconds', words: 'They scan a QR code. No app, no account.' },
  { icon: 'request', title: 'They ask, you play', words: 'Guests pick from your library. Nothing plays on their phones.' },
  { icon: 'lock', title: 'You stay in charge', words: 'Approve requests, set limits, remove anyone.' },
];

type Api = <T>(path: string, init?: RequestInit, workspaceId?: string) => Promise<T>;

export function RoomStart({ open, offline, free = null, api, workspaceId, tier = null }: {
  open: (name: string, settings?: Record<string, unknown>) => Promise<unknown>; offline: string; free?: FreeRoom | null;
  /** plan catalogue v3: this month's rooms, their size and a Party Night Pass */
  tier?: RoomTier | null;
  /** for the presets; without them the form has no presets */
  api?: Api; workspaceId?: string;
}) {
  const [name, setName] = useState('');
  const learnFlag = useFlag('rooms.learn_from_guests');
  const reactionsFlag = useFlag('rooms.reactions');
  const asksLearning = learnFlag && reactionsFlag;
  const [learnFromGuests, setLearnFromGuests] = useState(false);
  const [preset, setPreset] = useState<RoomPreset | null>(null);
  const choose = (next: RoomPreset | null) => {
    setPreset(next);
    setLearnFromGuests(next?.settings.learn_from_guests === true);
  };
  const chosen = (): Record<string, unknown> => ({ ...(preset?.settings ?? {}), ...(asksLearning ? { learn_from_guests: learnFromGuests } : {}) });
  const go = () => open(name.trim() || 'Party', chosen());
  return (
    <section className="room-panel room-start" aria-labelledby="room-title" data-first-room={free ? 'available' : undefined}>
      <div className="room-card room-start-card">
        <div className="room-start-main">
          <p className="room-eyebrow">{free ? 'Your first room is on us' : 'Request room'}</p>
          <h2 id="room-title">Let your guests pick the music</h2>
          <p className="room-lede">Open a room, share the code, and add the songs they ask for to your mix.</p>
          {/* one field, so Enter still sends the form; the button is an Action so it shows that it is busy */}
          <form onSubmit={(event: FormEvent) => { event.preventDefault(); void go(); }} className="room-open">
            <label htmlFor="room-name">Room name</label>
            <div className="room-open-row">
              <input id="room-name" value={name} maxLength={40} placeholder="Party" autoComplete="off" aria-describedby="room-name-help" onChange={(event) => setName(event.target.value)} />
              <fieldset className="offline-fieldset" disabled={!!offline}><Action type="button" className="primary" run={go} working={`Opening${ELLIPSIS}`} aria-describedby={free ? 'room-free-terms' : undefined}>{free ? 'Open my free room' : 'Open room'}</Action></fieldset>
            </div>
            <p className="room-help" id="room-name-help">Guests see this name when they join.</p>
            {api && workspaceId && <PresetPicker api={api} workspaceId={workspaceId} chosen={preset?.id ?? ''} choose={choose} />}
            {asksLearning && (
              <>
                <label className="room-check">
                  <input type="checkbox" checked={learnFromGuests} onChange={(event) => setLearnFromGuests(event.target.checked)} />
                  {' '}Let guests’ transition reactions shape my DJ engine
                </label>
                <p className="room-help">When guests tap “Loved that blend”, your engine learns what works. Leave it off for private gigs or one-off parties.</p>
              </>
            )}
            {api && workspaceId && (
              <SavePreset api={api} workspaceId={workspaceId} settings={chosen()}
                tell={(words, problem) => (problem ? showProblem(words) : showToast(words))} />
            )}
            {free && (
              <p className="room-help room-free-terms" id="room-free-terms" data-testid="free-room-terms">
                Free, with no card: up to {free.max_guests} guests, for up to {free.max_hours} hours. You get one free room, and it is used when you open it, so open it when your guests are on their way. Rooms after this one are part of {free.plan_label}.
              </p>
            )}
          </form>
          {tierWords(tier) && <p className="room-help room-tier" data-testid="room-tier">{tierWords(tier)}</p>}
          {offline && <p className="needs-connection">{offline}</p>}
        </div>
        <ul className="room-points">
          {POINTS.map((point) => (
            <li key={point.title}>
              <span className="room-point-mark" aria-hidden="true"><Icon name={point.icon} /></span>
              <span><b>{point.title}</b><span>{point.words}</span></span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
