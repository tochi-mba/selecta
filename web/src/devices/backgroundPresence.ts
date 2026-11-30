import { useEffect, useRef } from 'react';
import { backgroundPlayOn } from './backgroundPlay';
import type { Speaker } from './playbackWire';

// devices.background_play: the speaker tells the session where it stands the moment its page
// changes, instead of at its next timer. A hidden page's timers may run once a minute (Chrome,
// after five minutes hidden and silent) or not at all (Safari with nothing playing), so without
// this the session would hear nothing until the lease ran out and every remote read "offline".
//
// - Hidden: a heartbeat at once, saying it is in the background, so the session keeps its lease
//   longer (src/selecta/playback/model.py BACKGROUND_LEASE_SECONDS).
// - Shown again (or resumed after a freeze): a heartbeat at once, saying it is back, and a fresh
//   look at the session, so nothing on screen waits for a timer.
// - Frozen: one last heartbeat that outlives the freeze.
// - Unloading (not into the back-forward cache): one last heartbeat that says the music paused
//   there, since it stops with the page.
// - The engine's own changes (pause, play, an interruption, a refused wake): a heartbeat at once,
//   so a remote learns that the phone cannot make sound while the person is still looking at it.

export const pageHidden = (doc: Pick<Document, 'visibilityState'> | undefined = typeof document === 'undefined' ? undefined : document): boolean => doc?.visibilityState === 'hidden';

export type Beat = (how?: { keepalive?: boolean; leaving?: boolean }) => void | Promise<void>;

type Watched = { addEventListener(type: string, listen: (event: Event) => void): void; removeEventListener(type: string, listen: (event: Event) => void): void };

/** What the engine says about itself, where the speaker can say (BrowserSpeaker.onState). */
type Observable = Speaker & { onState?: (watch: (state: { phase?: string; output: { status: string } }) => void) => () => void };

export function watchPresence({ speaking, beat, look, hid, doc = typeof document === 'undefined' ? undefined : document, win = typeof window === 'undefined' ? undefined : window }: {
  speaking: () => boolean;
  beat: Beat;
  look: () => void;
  /** Told each time the page hides, so the speaker knows its timers may have slept. */
  hid?: () => void;
  doc?: (Watched & Pick<Document, 'visibilityState'>) | undefined;
  win?: Watched | undefined;
}): () => void {
  const shown = () => {
    if (!backgroundPlayOn()) return;
    if (pageHidden(doc)) hid?.();
    if (speaking()) void beat();
    // back on screen: a fresh look, so the page says where the music is now
    if (!pageHidden(doc)) look();
  };
  const frozen = () => { if (backgroundPlayOn() && speaking()) void beat({ keepalive: true }); };
  const leaving = (event: Event) => {
    if (!backgroundPlayOn() || !speaking()) return;
    // into the back-forward cache the page may come back: it only says it is in the background
    if ((event as PageTransitionEvent).persisted) void beat({ keepalive: true });
    else void beat({ keepalive: true, leaving: true });
  };
  doc?.addEventListener('visibilitychange', shown);
  doc?.addEventListener('freeze', frozen);
  doc?.addEventListener('resume', shown);
  win?.addEventListener('pagehide', leaving);
  return () => {
    doc?.removeEventListener('visibilitychange', shown);
    doc?.removeEventListener('freeze', frozen);
    doc?.removeEventListener('resume', shown);
    win?.removeEventListener('pagehide', leaving);
  };
}

/** A heartbeat each time the engine's phase or output status changes while it is the speaker. */
export function beatOnEngineChange(speaker: Speaker | null, speaking: () => boolean, beat: Beat): () => void {
  const observable = speaker as Observable | null;
  if (!observable?.onState) return () => undefined;
  const key = (state: { phase?: string; output?: { status: string } } | undefined) => `${state?.phase ?? ''}|${state?.output?.status ?? ''}`;
  let last = key(observable.state?.());
  return observable.onState((state) => {
    const now = key(state);
    if (now === last) return;
    last = now;
    if (backgroundPlayOn() && speaking()) void beat();
  });
}

/** Both of the above for one device, while it has an id. */
export function useBackgroundPresence({ deviceId, speaker, speaking, beat, look, hid }: {
  deviceId: string | null;
  speaker: Speaker | null;
  speaking: () => boolean;
  beat: Beat;
  look: () => void;
  hid?: () => void;
}): void {
  const live = useRef({ speaking, beat, look, hid });
  live.current = { speaking, beat, look, hid };
  useEffect(() => {
    if (!deviceId) return undefined;
    return watchPresence({
      speaking: () => live.current.speaking(),
      beat: (how) => live.current.beat(how),
      look: () => live.current.look(),
      hid: () => live.current.hid?.(),
    });
  }, [deviceId]);
  useEffect(() => {
    if (!deviceId) return undefined;
    return beatOnEngineChange(speaker, () => live.current.speaking(), (how) => live.current.beat(how));
  }, [deviceId, speaker]);
}
