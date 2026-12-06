import { useSyncExternalStore } from 'react';

// One Cloud player (ADR-0419, flag `cloud.single_audio_owner`).
//
// Who holds the sound on this device, kept outside React so any source can reach it without
// being a child of another. The transport dock and the legacy Library player that first shared
// it were retired (c1c56d7b, T-20261126-73f9); a venue zone's speaker (devices/useZoneSpeaker.ts)
// claims it now.
//
// Exclusive focus (AV-0419-03): whichever source starts playing claims the focus, and the
// other is paused. Nothing here ever resumes anything: a song the person paused, or one paused
// because the other source started, stays paused until someone presses play. The device keeps
// its lease while paused; its next heartbeat tells the session it is paused, so every remote
// shows the truth.

export type FocusId = 'library' | 'device' | `zone:${string}`;
export type FocusHolder = { id: FocusId; pause: () => void };

export type TransportState = {
  /** Which source holds the sound now, if any. */
  focus: FocusId | null;
  /** Set when one source was paused because the other started, so the dock can say so. */
  notice: string;
};
const EMPTY: TransportState = { focus: null, notice: '' };
let state: TransportState = EMPTY;
let holder: FocusHolder | null = null;
const listeners = new Set<() => void>();

function set(next: Partial<TransportState>) {
  state = { ...state, ...next };
  for (const listener of listeners) listener();
}

const NOTICES: Record<'library' | 'device', string> = {
  library: 'The speaker on this device is paused while your library plays.',
  device: 'Your library is paused while this device plays the session.',
};

/** A source started playing: it takes the focus and whoever had it pauses (never resumes). */
export function claimFocus(next: FocusHolder) {
  const before = holder;
  holder = next;
  if (before && before.id !== next.id) {
    before.pause();
    set({ focus: next.id, notice: next.id === 'library' || next.id === 'device'
      ? NOTICES[next.id] : 'Other playback on this device is paused while the zone plays.' });
  } else if (state.focus !== next.id) {
    set({ focus: next.id });
  }
}

/** A source stopped or went away. The other one is NOT resumed: explicit Pause stays paused. */
export function releaseFocus(id: FocusId) {
  if (holder?.id !== id) return;
  holder = null;
  set({ focus: null });
}

export function clearNotice() {
  if (state.notice) set({ notice: '' });
}

/** For tests and sign-out: forget everything. */
export function resetTransport() {
  holder = null;
  state = EMPTY;
  for (const listener of listeners) listener();
}

export function transportState(): TransportState {
  return state;
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useTransport(): TransportState {
  return useSyncExternalStore(subscribe, transportState, transportState);
}
