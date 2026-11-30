import type { Api } from './api';
import type { UploadDone } from './uploadParts';

// Uploads a SelectaDJ worker is checking (`storage.upload_check_worker`).
//
// With the flag on, finishing an upload answers `checking`: every byte arrived and a worker checks
// the file is real audio, then the server keeps it or refuses it. Whoever sent the file waits for
// that answer here, without holding anything up:
//
// - the account's live updates carry it (`upload.checked`, passed on by CloudApp as
//   `UPLOAD_CHECKED_EVENT`), so most answers arrive the moment they are known;
// - and while any upload is still being checked, one request every `POLL_MS` asks about all of
//   them together (`POST /api/uploads/checks`, at most `MOST_AT_ONCE` a request), for a tab whose
//   live updates are not getting through. It stops when nothing is waiting.
//
// A server that refused a check it could not finish says so (`upload_check_failed`), so a wait
// here always ends.

/** The browser event CloudApp sends for each `upload.checked` the account's live updates carry. */
export const UPLOAD_CHECKED_EVENT = 'selecta:upload-checked';
/** How often the uploads still being checked are asked about together. */
export const POLL_MS = 8_000;
/** Uploads one request asks about, as the server allows. */
export const MOST_AT_ONCE = 100;

/** One upload's answer, as the live update and the status read both say it. */
export type CheckedUpload = {
  upload: string; status: string; asset_id?: string | null; rejection_code?: string | null; error?: string | null; song_id?: number;
};

type Waiter = { api: Api; workspaceId: string; done: Array<(answer: UploadDone) => void> };

const waiting = new Map<string, Waiter>();
let timer: number | null = null;
let asking = false;
let listening = false;

const keyOf = (workspaceId: string, sessionId: string) => `${workspaceId} ${sessionId}`;

/** A server's answer in the shape `/complete` gives. */
export function doneOf(checked: CheckedUpload): UploadDone {
  return {
    status: checked.status,
    error: checked.error ?? null,
    asset_id: checked.asset_id ?? null,
    ...(checked.rejection_code ? { rejection_code: checked.rejection_code } : {}),
    upload: checked.song_id !== undefined ? { song_id: checked.song_id } : {},
  };
}

/** Whether `/complete` answered that a worker is still checking the file. */
export const isChecking = (done: Pick<UploadDone, 'status'>) => done.status === 'checking';

function answer(workspaceId: string | null, checked: CheckedUpload): void {
  if (!checked || typeof checked.upload !== 'string' || isChecking(checked)) return;
  const found = workspaceId === null
    ? [...waiting.entries()].filter(([key]) => key.endsWith(` ${checked.upload}`))
    : [[keyOf(workspaceId, checked.upload), waiting.get(keyOf(workspaceId, checked.upload))] as const];
  for (const [key, waiter] of found) {
    if (!waiter) continue;
    waiting.delete(key);
    for (const done of waiter.done) done(doneOf(checked));
  }
  if (!waiting.size) stop();
}

function stop(): void {
  if (timer !== null) window.clearInterval(timer);
  timer = null;
}

function listen(): void {
  if (listening || typeof window === 'undefined') return;
  listening = true;
  window.addEventListener(UPLOAD_CHECKED_EVENT, (event) => answer(null, (event as CustomEvent<CheckedUpload>).detail));
}

async function poll(): Promise<void> {
  // a slow answer never has another question piled up behind it
  if (asking) return;
  asking = true;
  const byWorkspace = new Map<string, { api: Api; ids: string[] }>();
  for (const [key, waiter] of waiting) {
    const group = byWorkspace.get(waiter.workspaceId) ?? { api: waiter.api, ids: [] };
    if (group.ids.length < MOST_AT_ONCE) group.ids.push(key.slice(waiter.workspaceId.length + 1));
    byWorkspace.set(waiter.workspaceId, group);
  }
  await Promise.all([...byWorkspace].map(async ([workspaceId, { api, ids }]) => {
    try {
      const found = await api<{ uploads: CheckedUpload[] }>('/uploads/checks', { method: 'POST', body: JSON.stringify({ ids }) }, workspaceId);
      for (const checked of found.uploads ?? []) answer(workspaceId, checked);
    } catch {
      // offline or the service is busy: the next turn asks again
    }
  })).finally(() => { asking = false; });
  if (!waiting.size) stop();
}

function schedule(): void {
  if (timer !== null || !waiting.size || typeof window === 'undefined') return;
  timer = window.setInterval(() => { void poll(); }, POLL_MS);
}

/** The server's answer for an upload a worker is checking. Never rejects: it waits until the
 * answer is known, however long the check takes. */
export function waitForCheck(api: Api, workspaceId: string, sessionId: string): Promise<UploadDone> {
  listen();
  return new Promise((resolve) => {
    const key = keyOf(workspaceId, sessionId);
    const waiter = waiting.get(key) ?? { api, workspaceId, done: [] };
    waiter.done.push(resolve);
    waiting.set(key, waiter);
    schedule();
  });
}

/** `/complete`'s answer, waited for to the end when a worker is checking the file: for the places
 * that finish one song before the next (the earlier upload panel). */
export async function settledCheck(api: Api, workspaceId: string, sessionId: string, done: UploadDone): Promise<UploadDone> {
  return isChecking(done) ? waitForCheck(api, workspaceId, sessionId) : done;
}

/** How many uploads this tab is waiting on; for tests. */
export const waitingCount = () => waiting.size;

/** Forget every wait; for tests. */
export function resetChecks(): void {
  waiting.clear();
  asking = false;
  if (typeof window !== 'undefined') stop();
}
