import { useSyncExternalStore } from 'react';
import type { MixItem } from '../api';
import { onHandoffHeard, type HandoffHeard } from '../audio/handoffHeard';
import { seamFamily } from '../ui/MusicObjects';

/** A member's first listens on this device (docs/research/worth-paying-for.md, 3.3 and 3.6).
 *
 * Two things are kept, both from the players' own "hand-over heard" signal (audio/handoffHeard.ts),
 * which is said only once a blend has really played to its end on screen:
 *
 * - how many blends this device has ever heard, in localStorage, so the reason for a transition can
 *   sit open for the first few (flag `listen.why_first_blends`) and fold away after;
 * - which blends were heard in this visit, in memory, with the member's thumbs and the planner's
 *   own score for each where the build sent one, so the first-listen recap (flag
 *   `listen.first_recap`) names only what was really heard.
 *
 * Nothing here touches audio, starts a timer or asks a server. A device that had already made a mix
 * or heard a hand-off before this count existed starts past the first blends, so a long-time
 * listener is never told this is their first listen. */

export const BLENDS_HEARD_KEY = 'selecta.blendsHeard';
export const FIRST_RECAP_KEY = 'selecta.firstRecapSeen';
/** The reason sits open for this many blends, then folds away. */
export const FIRST_BLENDS_OPEN = 3;
/** Signs that this device was in use before the count existed (views/Setup.tsx, FirstHandoff.tsx). */
const VETERAN_KEYS = ['selecta.startedAMix', 'selecta.firstHandoffSeen'];

export type HeardBlend = {
  fromIndex: number;
  intoIndex: number;
  fromSongId?: number;
  intoSongId?: number;
  seamKey?: string | null;
  rating?: 'good' | 'bad';
};

export type SeamScore = { from: number; to: number; score: number };

function read(key: string): string | null {
  try { return window.localStorage.getItem(key); } catch { return null; }
}
function write(key: string, value: string) {
  try { window.localStorage.setItem(key, value); } catch { /* kept for this visit only */ }
}

let everHeard = 0;
let beforeVisit = 0;
let visit: HeardBlend[] = [];
const scores = new Map<string, number>();
const listeners = new Set<() => void>();
let stopWatching: (() => void) | null = null;
let version = 0;

const tell = () => { version += 1; for (const listener of Array.from(listeners)) listener(); };

function startCount(): number {
  const kept = read(BLENDS_HEARD_KEY);
  if (kept !== null) {
    const count = Number(kept);
    return Number.isFinite(count) && count >= 0 ? Math.floor(count) : 0;
  }
  // no count yet: a device already in use is past its first blends; a new one starts at none
  const count = VETERAN_KEYS.some((key) => read(key) === '1') ? FIRST_BLENDS_OPEN : 0;
  write(BLENDS_HEARD_KEY, String(count));
  return count;
}

function heard(signal: HandoffHeard) {
  everHeard += 1;
  write(BLENDS_HEARD_KEY, String(everHeard));
  visit = [...visit, { fromIndex: signal.fromIndex, intoIndex: signal.intoIndex, fromSongId: signal.fromSongId, intoSongId: signal.intoSongId, seamKey: signal.seamKey ?? null }];
  tell();
}

/** Start counting. Called once when the app loads, before any mix is made in this visit. */
export function watchFirstListen(): void {
  if (stopWatching) return;
  everHeard = startCount();
  beforeVisit = everHeard;
  stopWatching = onHandoffHeard(heard);
}

/** Blends this device has heard, ever. */
export const blendsHeardHere = (): number => everHeard;
/** Blends this device had heard when this visit began. */
export const blendsBeforeVisit = (): number => beforeVisit;
/** The blends heard in this visit, oldest first. */
export const blendsThisVisit = (): readonly HeardBlend[] => visit;

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Blends this device has heard, re-read when another one finishes. */
export function useBlendsHeard(): number {
  return useSyncExternalStore(subscribe, blendsHeardHere, () => 0);
}

/** Re-render when a blend is heard or rated; the value only says that something changed. */
export function useFirstListenChanges(): number {
  return useSyncExternalStore(subscribe, () => version, () => 0);
}

/** The member's thumb for the blend just heard: `seamKey` is the one the rating was saved under. */
export function noteBlendRated(seamKey: string | null | undefined, rating: string): void {
  if (rating !== 'good' && rating !== 'bad') return;
  const at = visit.length - 1;
  const last = visit[at];
  // a rating belongs to the blend it was given for, which is the newest heard one
  if (!last || (last.seamKey && seamKey && last.seamKey !== seamKey)) return;
  visit = [...visit.slice(0, at), { ...last, rating }];
  tell();
}

const pairKey = (from: number, to: number) => `${from}>${to}`;

/** The planner's own score for each hand-off of a mix it just planned (first_listen.py). */
export function noteSeamScores(seams: readonly Partial<SeamScore>[] | null | undefined): void {
  if (!Array.isArray(seams)) return;
  for (const seam of seams) {
    if (Number.isSafeInteger(seam?.from) && Number.isSafeInteger(seam?.to) && typeof seam.score === 'number' && Number.isFinite(seam.score)) {
      scores.set(pairKey(seam.from!, seam.to!), seam.score);
    }
  }
}

export const recapSeen = (): boolean => read(FIRST_RECAP_KEY) === '1';
export const rememberRecapSeen = (): void => write(FIRST_RECAP_KEY, '1');

export type Recap = {
  /** Different blends heard to their end in this visit. */
  blends: number;
  /** Different songs those blends joined. */
  songs: number;
  /** `you`: the member's own thumb; `planner`: the planner's highest score among those heard. */
  best: { from: string; into: string; by: 'you' | 'planner' } | null;
  /** Word hand-offs that finished as planned, by the words the two songs share. */
  links: { phrase: string; from: string; into: string }[];
};

/** The two songs of this mix a heard blend joined, or null when the mix has changed under it. */
function joined(mix: readonly MixItem[], blend: HeardBlend): { from: MixItem; into: MixItem } | null {
  const byId = (id: number | undefined, index: number) => (id === undefined ? mix[index] : mix[index]?.song_id === id ? mix[index] : mix.find((item) => item.song_id === id));
  const from = byId(blend.fromSongId, blend.fromIndex);
  const into = byId(blend.intoSongId, blend.intoIndex);
  return from && into ? { from, into } : null;
}

/** What a first listen came to, from what was really heard. Pure: `known` is the planner's scores. */
export function recapOf(mix: readonly MixItem[], heardNow: readonly HeardBlend[], known: ReadonlyMap<string, number> = scores): Recap {
  const pairs = new Map<string, HeardBlend>();
  for (const blend of heardNow) {
    const key = blend.fromSongId !== undefined && blend.intoSongId !== undefined ? pairKey(blend.fromSongId, blend.intoSongId) : `i${blend.fromIndex}>i${blend.intoIndex}`;
    // heard twice is one blend; a later thumb replaces an earlier one
    pairs.set(key, { ...pairs.get(key), ...blend, rating: blend.rating ?? pairs.get(key)?.rating });
  }
  const unique = [...pairs.values()];
  const songs = new Set<string>();
  for (const blend of unique) {
    songs.add(blend.fromSongId !== undefined ? `s${blend.fromSongId}` : `i${blend.fromIndex}`);
    songs.add(blend.intoSongId !== undefined ? `s${blend.intoSongId}` : `i${blend.intoIndex}`);
  }
  const named = unique.map((blend) => ({ blend, pair: joined(mix, blend) })).filter((one): one is { blend: HeardBlend; pair: { from: MixItem; into: MixItem } } => one.pair !== null);
  let best: Recap['best'] = null;
  const liked = [...named].reverse().find((one) => one.blend.rating === 'good');
  if (liked) {
    best = { from: liked.pair.from.title, into: liked.pair.into.title, by: 'you' };
  } else if (unique.length >= 2) {
    // one blend is not a best of anything; a blend the member marked bad is never called the best
    let top: { score: number; pair: { from: MixItem; into: MixItem } } | null = null;
    for (const one of named) {
      const score = known.get(pairKey(one.pair.from.song_id, one.pair.into.song_id));
      if (score === undefined || one.blend.rating === 'bad') continue;
      if (!top || score > top.score) top = { score, pair: one.pair };
    }
    if (top) best = { from: top.pair.from.title, into: top.pair.into.title, by: 'planner' };
  }
  const links: Recap['links'] = [];
  for (const one of named) {
    const seam = one.pair.into.seam;
    const state = seam?.state;
    // as on Listen (SF-0213-05): only a finished word move that did not fall back shares words
    if (seam && state?.status === 'ready' && !state.fell_back && seamFamily(state.style) === 'words' && seam.settings.phrase) {
      links.push({ phrase: seam.settings.phrase, from: one.pair.from.title, into: one.pair.into.title });
    }
  }
  return { blends: unique.length, songs: songs.size, best, links: links.slice(0, 3) };
}

/** The recap in words, its title first (the pattern of rooms/RoomRecap.tsx). */
export function recapLines(recap: Recap, firstEver: boolean): string[] {
  const lines = [firstEver ? 'Your first listen' : 'Your listen so far'];
  lines.push(recap.blends === 1
    ? '2 songs flowed together in 1 blend.'
    : `${recap.songs} songs flowed into each other across ${recap.blends} blends.`);
  if (recap.best?.by === 'you') lines.push(`Your favourite blend: ${recap.best.from} into ${recap.best.into}.`);
  if (recap.best?.by === 'planner') lines.push(`The strongest blend, by SelectaDJ’s own score: ${recap.best.from} into ${recap.best.into}.`);
  for (const link of recap.links) lines.push(`Lyric link heard: “${link.phrase}”, from ${link.from} into ${link.into}.`);
  return lines;
}

/** For tests: forget everything and read the device again. */
export function resetFirstListenForTests(): void {
  stopWatching?.();
  stopWatching = null;
  everHeard = 0;
  beforeVisit = 0;
  visit = [];
  scores.clear();
  listeners.clear();
  version = 0;
}
