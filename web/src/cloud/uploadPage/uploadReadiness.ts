import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react';
import { useVisiblePoll } from '../../ui/useVisiblePoll';
import { CloudError, type Api } from '../api';
import type { Readiness, ReadyBook, ReadyState } from './uploadStages';
import type { UploadItem } from './uploadRunState';

// Which of a run's added songs are ready to mix (`cloud.upload_pipeline`), as the server says
// (`POST /api/hosted/songs/ready`, selecta/hosted_ready.py).
//
// Kept outside React, by place, so Upload music and the line above other pages read the same
// answers and leaving the page does not forget them. Only songs still being analysed are asked
// about, the oldest first and a few hundred at a time, every `READY_EVERY_MS` while the tab is in
// view (useVisiblePoll); a song once ready, failed or too long is never asked about again, so the
// asking stops by itself when the last song is ready.

/** How often the songs still being analysed are asked about. Analysis takes a while a song, so
 * this is gentle on purpose. */
export const READY_EVERY_MS = 10_000;
/** Songs one question names, as the server allows (hosted_ready.MOST). */
export const READY_MOST = 300;

type Answer = { id: string; state: ReadyState; title?: string; artist?: string; album?: string; song_id?: number };

const books = new Map<string, Map<string, Readiness>>();
const asking = new Set<string>();
/** Places whose server has no cloud studio to ask (it answered 404): never asked again this visit. */
const unanswerable = new Set<string>();
const listeners = new Set<() => void>();
const EMPTY: ReadyBook = new Map();

function tell(): void {
  for (const listener of listeners) listener();
}

/** What is known for one place. Replaced, never changed, on every answer, so React sees news. */
export function bookOf(scope: string): ReadyBook {
  return books.get(scope) ?? EMPTY;
}

/** Take in answers: a song heard as ready for the first time is stamped with now. */
export function noteReadiness(scope: string, answers: readonly Answer[], now = Date.now()): void {
  if (!answers.length) return;
  const next = new Map(books.get(scope) ?? []);
  let changed = false;
  for (const answer of answers) {
    const was = next.get(answer.id);
    const at = answer.state === 'ready' ? was?.at ?? now : undefined;
    const known: Readiness = {
      state: answer.state,
      ...(answer.title ? { title: answer.title } : {}),
      ...(answer.artist ? { artist: answer.artist } : {}),
      ...(answer.album ? { album: answer.album } : {}),
      ...(typeof answer.song_id === 'number' ? { songId: answer.song_id } : {}),
      ...(at !== undefined ? { at } : {}),
    };
    if (was && was.state === known.state && was.title === known.title && was.artist === known.artist && was.album === known.album) continue;
    next.set(answer.id, known);
    changed = true;
  }
  if (!changed) return;
  books.set(scope, next);
  tell();
}

/** Forget a place's answers (its list was cleared, or the account changed). */
export function forgetReadiness(scope?: string): void {
  if (scope === undefined) { books.clear(); unanswerable.clear(); }
  else books.delete(scope);
  tell();
}

/** Added songs still being analysed, in the list's order, or not asked about yet. */
export function waitingAssets(items: readonly UploadItem[], book: ReadyBook): string[] {
  const waiting: string[] = [];
  for (const item of items) {
    if (item.state !== 'added' || !item.asset) continue;
    const state = book.get(item.asset)?.state;
    if (!state || state === 'working') waiting.push(item.asset);
  }
  return waiting;
}

/** Ask once about the next few songs still being analysed. One question at a time a place. */
export async function askReadiness(api: Api, workspaceId: string, scope: string, ids: readonly string[]): Promise<void> {
  if (!ids.length || asking.has(scope) || unanswerable.has(scope)) return;
  asking.add(scope);
  try {
    const found = await api<{ songs?: Answer[] }>('/hosted/songs/ready', { method: 'POST', body: JSON.stringify({ ids: ids.slice(0, READY_MOST) }) }, workspaceId);
    noteReadiness(scope, found.songs ?? []);
  } catch (problem) {
    // no cloud studio here: nothing is ever analysed, so there is nothing to follow
    if (problem instanceof CloudError && problem.status === 404) { unanswerable.add(scope); tell(); return; }
    // offline or busy: useVisiblePoll asks again later, waiting longer each time
    throw problem;
  } finally {
    asking.delete(scope);
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Whether this place's server answers the question at all. */
export const answerable = (scope: string) => !unanswerable.has(scope);

/** The answers for one place, as React reads them, and the asking while `on` and any added song
 * is still being analysed. Null while there is nothing to follow (`on` false, or no cloud studio). */
export function useReadiness({ api, workspaceId, scope, items, on }: {
  api: Api;
  workspaceId: string;
  scope: string;
  items: readonly UploadItem[];
  on: boolean;
}): ReadyBook | null {
  const book = useSyncExternalStore(subscribe, () => bookOf(scope), () => EMPTY);
  const open = useSyncExternalStore(subscribe, () => answerable(scope), () => true);
  const following = on && open;
  const waiting = following ? waitingAssets(items, book) : [];
  const latest = useRef({ api, workspaceId, scope, waiting });
  latest.current = { api, workspaceId, scope, waiting };
  const ask = useCallback(() => {
    const now = latest.current;
    return askReadiness(now.api, now.workspaceId, now.scope, now.waiting);
  }, []);
  const due = waiting.length > 0;
  useVisiblePoll(ask, READY_EVERY_MS, following && due, { backoff: true });
  // the first question goes as soon as there is something to ask, not one interval later
  useEffect(() => {
    if (following && due && document.visibilityState !== 'hidden') void ask().catch(() => undefined); // the visible poll above asks again
  }, [following, due, ask]);
  return following ? book : null;
}
