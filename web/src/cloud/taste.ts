import { useSyncExternalStore } from 'react';
import { flagListed, useFlags } from '../flags';

// The member's taste, as the Cloud pages and the browser's mixes share it (the Unified Taste
// Graph, `src/selecta/taste`). One small store outside React:
//
// - `GET /api/taste/summary`: favourites, songs often skipped early, each song's prior and the
//   "Learn from what I play and skip" switch. Read once a minute at most, within five seconds;
//   when it cannot be read (offline, the flag off, Local mode) everything here is simply absent.
// - Favourites: the heart on Listen and Library rows writes `PUT` / `DELETE
//   /api/taste/favourites/{id}`, shown at once and put back if the server says no.
// - Listening: the Cloud player notes a song heard to the end or skipped in its first 30 seconds;
//   they go to `POST /api/taste/listening-events` a few at a time, and the rest with `keepalive`
//   when the page is hidden or closed. With the switch off nothing is noted or sent.
//
// The signed-in Cloud app connects the account's own request (CloudSignedIn). Local mode never
// does, so nothing here asks a server that has none of these routes, and no heart is drawn there.

export type Request = <T>(path: string, init?: RequestInit) => Promise<T>;

export type TasteSummary = {
  favourite_song_ids: number[];
  often_skipped_song_ids: number[];
  /** song id (as text) to its prior, between -0.15 and 0.32 */
  song_priors: Record<string, number>;
  learn_from_listening: boolean;
};

export type ListeningEvent = { song_id: number; event: 'complete' | 'skip'; heard_seconds: number };

/** What the browser's mixes use: each song's prior, and the songs to rest. */
export type MixTaste = { priors: ReadonlyMap<number, number>; skipped: ReadonlySet<number> };

export const SUMMARY_KEEP_MS = 60_000;
export const SUMMARY_WITHIN_MS = 5_000;
/** Events wait for this many, or this long, before they are sent. */
export const LISTEN_BATCH = 8;
export const LISTEN_WAIT_MS = 30_000;
const MOST_WAITING = 50;

let ask: Request | null = null;
let summary: TasteSummary | null = null;
let loadedAt = 0;
let reading: Promise<TasteSummary | null> | null = null;
let favourites = new Set<number>();
let skipped = new Set<number>();
let learning = true;
let waiting: ListeningEvent[] = [];
let sendTimer: ReturnType<typeof setTimeout> | undefined;
let version = 0;
const listeners = new Set<() => void>();

function told() {
  version += 1;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

const summaryOn = () => flagListed('learning.taste_graph');
export const favouritesOn = () => !!ask && summaryOn() && flagListed('learning.favourites');
const listeningOn = () => !!ask && summaryOn() && flagListed('learning.listening_events');

function adopt(next: TasteSummary) {
  summary = next;
  loadedAt = Date.now();
  favourites = new Set(next.favourite_song_ids ?? []);
  skipped = new Set(next.often_skipped_song_ids ?? []);
  learning = next.learn_from_listening !== false;
  told();
}

function within<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timed out')), ms);
    work.then((value) => { clearTimeout(timer); resolve(value); }, (problem) => { clearTimeout(timer); reject(problem); });
  });
}

/** The summary: the one kept if it is fresh, else read again. Null when there is none to read;
 * a failed read keeps the last good one. */
export function readTaste(force = false): Promise<TasteSummary | null> {
  if (!ask || !summaryOn()) return Promise.resolve(null);
  if (!force && summary && Date.now() - loadedAt < SUMMARY_KEEP_MS) return Promise.resolve(summary);
  if (reading) return reading;
  const asking = ask;
  reading = within(asking<TasteSummary>('/taste/summary'), SUMMARY_WITHIN_MS)
    .then((answer) => {
      if (ask === asking && answer && typeof answer === 'object') adopt(answer);
      return summary;
    }, () => summary)
    .finally(() => { reading = null; });
  return reading;
}

function sendSoon() {
  if (sendTimer !== undefined) return;
  sendTimer = setTimeout(() => { sendTimer = undefined; void sendListening(); }, LISTEN_WAIT_MS);
}

/** Send what is waiting. `leaving`: the page is going away, so the request is sent with
 * `keepalive` and nothing is put back to wait. */
export async function sendListening(leaving = false): Promise<void> {
  if (sendTimer !== undefined) { clearTimeout(sendTimer); sendTimer = undefined; }
  if (!ask || !waiting.length) return;
  const going = waiting.splice(0, MOST_WAITING);
  try {
    const answer = await ask<{ recorded: number; learning: boolean }>('/taste/listening-events', {
      method: 'POST', body: JSON.stringify({ events: going }), keepalive: leaving,
    });
    // the switch was turned off on another device: stop noting here too
    if (answer && answer.learning === false && learning) { learning = false; waiting = []; told(); }
  } catch {
    if (!leaving) { waiting = [...going, ...waiting].slice(-MOST_WAITING); sendSoon(); }
  }
}

/** The Cloud player heard a song to the end, or the person skipped it early. */
export function noteListening(event: ListeningEvent): void {
  if (!listeningOn() || !learning) return;
  if (!Number.isInteger(event.song_id) || event.song_id < 1) return;
  waiting = [...waiting, { ...event, heard_seconds: Math.max(0, Math.round(event.heard_seconds * 10) / 10) }].slice(-MOST_WAITING);
  if (waiting.length >= LISTEN_BATCH) void sendListening();
  else sendSoon();
}

const leave = () => { void sendListening(true); };
const hidden = () => { if (document.visibilityState === 'hidden') leave(); };

/** Connect the account's request (signed in), or let it go (null: signed out). Returns the way to
 * let go of this one. */
export function connectTaste(request: Request | null): () => void {
  if (ask === request) return () => connectTaste(null);
  if (ask && waiting.length) void sendListening(true);
  ask = request;
  summary = null;
  loadedAt = 0;
  reading = null;
  favourites = new Set();
  skipped = new Set();
  learning = true;
  waiting = [];
  if (typeof window !== 'undefined') {
    window.removeEventListener('pagehide', leave);
    document.removeEventListener('visibilitychange', hidden);
    if (request) {
      window.addEventListener('pagehide', leave);
      document.addEventListener('visibilitychange', hidden);
    }
  }
  told();
  if (request) void readTaste();
  return () => { if (ask === request) connectTaste(null); };
}

/** Mark or unmark a favourite. Shown at once; put back, and the refusal thrown, when it fails. */
export async function setFavourite(songId: number, on: boolean): Promise<void> {
  if (!ask) throw new Error('Favourites need you to be signed in.');
  const before = favourites.has(songId);
  if (before !== on) {
    favourites = new Set(favourites);
    if (on) favourites.add(songId); else favourites.delete(songId);
    told();
  }
  try {
    await ask(`/taste/favourites/${encodeURIComponent(String(songId))}`, { method: on ? 'PUT' : 'DELETE' });
    // the priors the mixes read changed with it
    loadedAt = 0;
  } catch (problem) {
    favourites = new Set(favourites);
    if (before) favourites.add(songId); else favourites.delete(songId);
    told();
    throw problem;
  }
}

/** Turn "Learn from what I play and skip" on or off; resolves with what the server kept. */
export async function saveLearning(on: boolean): Promise<boolean> {
  if (!ask) throw new Error('This needs you to be signed in.');
  const saved = await ask<{ learn_from_listening: boolean }>('/taste/settings', { method: 'PUT', body: JSON.stringify({ learn_from_listening: on }) });
  learning = saved.learn_from_listening !== false;
  if (!learning) waiting = [];
  loadedAt = 0;
  told();
  return learning;
}

/** Whether the signed-in app has connected the account's request (never in Local mode). */
export const tasteConnected = (): boolean => !!ask;
export const isFavourite = (songId: number): boolean => favourites.has(songId);
export const isOftenSkipped = (songId: number): boolean => skipped.has(songId);

/** The browser's mixes: the account's priors and the songs to rest, or null without them. */
export async function tasteForMixes(): Promise<MixTaste | null> {
  const found = await readTaste();
  if (!found) return null;
  const priors = new Map<number, number>();
  for (const [id, value] of Object.entries(found.song_priors ?? {})) {
    const songId = Number(id);
    if (Number.isInteger(songId) && Number.isFinite(value)) priors.set(songId, value);
  }
  return { priors, skipped: new Set(found.often_skipped_song_ids ?? []) };
}

export type TasteView = {
  /** the summary has been read, so a heart can say the truth */
  ready: boolean;
  favourites: boolean;
  /** `learning.listening_events` is on and the summary read: "You often skip this" can show */
  listening: boolean;
  learning: boolean;
  isFavourite: (songId: number) => boolean;
  isOftenSkipped: (songId: number) => boolean;
};

const view = (): TasteView => ({
  ready: !!summary && !!ask,
  favourites: favouritesOn() && !!summary,
  listening: listeningOn() && !!summary,
  learning,
  isFavourite,
  isOftenSkipped,
});
/** The taste for a component: re-renders when it changes, or the flags do. */
export function useTaste(): TasteView {
  useSyncExternalStore(subscribe, () => version, () => version);
  useFlags();
  return view();
}

/** For tests: what is waiting to be sent. */
export const waitingListening = (): readonly ListeningEvent[] => waiting;
