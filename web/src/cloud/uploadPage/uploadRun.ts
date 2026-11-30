import { useSyncExternalStore } from 'react';
import { showTitle } from '../backgroundImport';
import { browserPacing, guardUnload, holdScreen } from '../cloudUploadPacing';
import { fileKey, LIST_LIMIT, pickAudio } from './uploadFiles';
import { drive, halt, letGo, sayEnd, wake } from './uploadRunEngine';
import { EMPTY_RUN, everyRun, existingRun, forgetRun, newId, patch, publish, runFor, snapshotOf, subscribeRuns, tellEveryone, type Run, type RunDeps, type RunSnapshot } from './uploadRunState';

// What a member does with the upload run (`cloud.upload_page`): choose songs, start, stop one or
// all of them, carry on, try again, answer the one question about songs already in the library,
// and clear the list. The page (UploadPage.tsx) and the line above every page (PageUploadChip.tsx)
// both call these and read the same snapshot.

export { scopeOf, EMPTY_RUN } from './uploadRunState';
export type { FileState, RunSnapshot, Tally, UploadItem } from './uploadRunState';

/** The run for one place, as React reads it. */
export function useUploadRun(scope: string): RunSnapshot {
  const read = () => snapshotOf(scope);
  return useSyncExternalStore(subscribeRuns, read, () => EMPTY_RUN);
}

/** Give the run its way to the server. Called on every draw of the page and of the line above
 * the pages, so a run that outlives the page always asks with the newest sign-in. */
export function bindUploads(scope: string, deps: RunDeps): void {
  runFor(scope).deps = deps;
}

// --- one guard for the tab, while any run is going -------------------------------------------------

let guards: (() => void)[] | null = null;

function anyRunning(): boolean {
  return everyRun().some((run) => run.snapshot.running);
}

/** The tab's title carries the run's progress while the tab is out of sight. */
function titleNow(): void {
  if (typeof document === 'undefined') return;
  const run = everyRun().find((one) => one.snapshot.running);
  if (!run || document.visibilityState !== 'hidden') { showTitle(null); return; }
  const { tally } = run.snapshot;
  showTitle(`${Math.min(99, tally.bytes ? Math.floor((tally.doneBytes / tally.bytes) * 100) : 0)}% uploaded · SelectaDJ`);
}

function guard(): void {
  if (guards || !anyRunning()) return;
  // closing or reloading the tab asks first: the songs are only in this tab's memory
  const stops = [guardUnload(anyRunning), holdScreen(browserPacing), subscribeRuns(titleNow)];
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', titleNow);
    stops.push(() => document.removeEventListener('visibilitychange', titleNow));
  }
  guards = stops;
}

function unguard(): void {
  if (!guards || anyRunning()) return;
  for (const stop of guards) stop();
  guards = null;
  showTitle(null);
}

// --- the list ------------------------------------------------------------------------------------

/** Add chosen or dropped files to the list. Music only; a file already listed is not added twice.
 * Songs added while a run is going join it. */
export function addFiles(scope: string, files: readonly File[]): { added: number; ignored: number; overflow: number } {
  const run = runFor(scope);
  const { audio, ignored } = pickAudio(files);
  let added = 0;
  let overflow = 0;
  for (const file of audio) {
    const key = fileKey(file);
    if (run.keys.has(key)) continue;
    if (run.order.length >= LIST_LIMIT) { overflow += 1; continue; }
    const id = newId();
    run.keys.add(key);
    run.order.push(id);
    run.entries.set(id, { file, key, tries: 0, keepCopy: false, askedAgain: false, base: 0, queued: false });
    run.items.set(id, { id, name: file.name, size: file.size, state: 'waiting', sent: 0, resumed: false, held: false });
    added += 1;
  }
  // a confirmed batch covered the songs there were: more songs are asked about again
  if (added) run.batchId = null;
  // what the last choice left out, said until the next choice
  publish(run, { ignored, overflow, ...(added ? { unseen: false } : {}) });
  if (added && run.snapshot.running) wake(run);
  return { added, ignored, overflow };
}

function drop(run: Run, id: number): void {
  const entry = run.entries.get(id);
  if (!entry) return;
  entry.removed = true;
  entry.stop?.abort();
  // an upload begun and not finished lets go of the Cloud storage held for it
  if (entry.session && run.items.get(id)?.state !== 'added') letGo(run, entry.session.id);
  run.keys.delete(entry.key);
  run.entries.delete(id);
  run.items.delete(id);
  run.order = run.order.filter((one) => one !== id);
  run.ready = run.ready.filter((one) => one !== id);
}

/** Take one song out of the list. One that is on its way stops first. */
export function removeItem(scope: string, id: number): void {
  const run = existingRun(scope);
  if (!run) return;
  drop(run, id);
  if (!run.order.length && !run.snapshot.running) { forgetList(run); return; }
  publish(run);
}

function forgetList(run: Run): void {
  const deps = run.deps;
  forgetRun(run.scope);
  if (deps) runFor(run.scope).deps = deps;
  publish(runFor(run.scope));
}

/** Clear the whole list. Only when nothing is moving: a run is stopped first. */
export function clearList(scope: string): void {
  const run = existingRun(scope);
  if (!run || run.snapshot.running) return;
  for (const id of [...run.order]) drop(run, id);
  forgetList(run);
}

/** Take the songs that are finished with out of the list, leaving what still needs something. */
export function clearSettled(scope: string): void {
  const run = existingRun(scope);
  if (!run) return;
  for (const id of [...run.order]) {
    const item = run.items.get(id);
    if (item && (item.state === 'added' || item.state === 'skipped' || (item.state === 'already' && !item.held))) drop(run, id);
  }
  if (!run.order.length && !run.snapshot.running) { forgetList(run); return; }
  publish(run);
}

// --- running -------------------------------------------------------------------------------------

/** Start, or carry on: every waiting song takes its turn. `revive` (the page's own Carry on) puts
 * stopped songs back in line too; a press on one song leaves the other stopped ones stopped. */
export function startUploads(scope: string, revive = true): void {
  const run = existingRun(scope);
  if (!run || !run.deps || run.snapshot.running) return;
  if (revive) for (const [id, item] of run.items) if (item.state === 'stopped') patch(run, id, { state: 'waiting', detail: undefined });
  if (!run.snapshot.tally.waiting) return;
  run.stopAll = new AbortController();
  publish(run, { running: true, halt: null, problem: null, offline: false, waitReason: null, rate: null, unseen: false });
  guard();
  void drive(run).catch(() => undefined).finally(() => {
    run.stopAll = null;
    if (run.acceptedTimer) { clearTimeout(run.acceptedTimer); run.acceptedTimer = null; }
    run.deps?.onAccepted?.();
    publish(run, { running: false, offline: false, waitReason: null, rate: null, ask: null, unseen: true });
    unguard();
    sayEnd(run);
  });
}

/** Stop everything. Songs on their way stop where they are and can be carried on. */
export function stopUploads(scope: string): void {
  const run = existingRun(scope);
  if (!run || !run.snapshot.running) return;
  run.answer?.(false);
  halt(run, 'member');
}

/** Stop one song that is being read or sent. */
export function stopItem(scope: string, id: number): void {
  const run = existingRun(scope);
  const item = run?.items.get(id);
  if (!run || !item || (item.state !== 'checking' && item.state !== 'uploading')) return;
  patch(run, id, { state: 'stopped', detail: undefined });
  run.entries.get(id)?.stop?.abort();
}

/** Try one song again, or carry on one that was stopped. */
export function retryItem(scope: string, id: number): void {
  const run = existingRun(scope);
  const item = run?.items.get(id);
  const entry = run?.entries.get(id);
  if (!run || !item || !entry || (item.state !== 'failed' && item.state !== 'stopped')) return;
  entry.tries = 0;
  entry.askedAgain = false;
  patch(run, id, { state: 'waiting', detail: undefined, why: undefined });
  if (run.snapshot.running) wake(run);
  else startUploads(scope, false);
}

/** Try every song that needs attention again. */
export function retryFailed(scope: string): void {
  const run = existingRun(scope);
  if (!run) return;
  for (const [id, item] of run.items) {
    if (item.state !== 'failed') continue;
    const entry = run.entries.get(id);
    if (entry) { entry.tries = 0; entry.askedAgain = false; }
    patch(run, id, { state: 'waiting', detail: undefined, why: undefined });
  }
  if (run.snapshot.running) wake(run);
  else startUploads(scope);
}

/** The one answer about songs the library already has: skip them, or keep copies. Keeping copies
 * uploads the ones set aside and every later one in this list. */
export function answerDuplicates(scope: string, answer: 'skip' | 'keep'): void {
  const run = existingRun(scope);
  if (!run) return;
  let back = 0;
  for (const [id, item] of run.items) {
    if (!item.held) continue;
    if (answer === 'skip') { patch(run, id, { held: false }); continue; }
    const entry = run.entries.get(id);
    if (entry) entry.keepCopy = true;
    patch(run, id, { state: 'waiting', held: false, detail: undefined });
    back += 1;
  }
  publish(run, { duplicates: answer });
  if (!back) return;
  if (run.snapshot.running) wake(run);
  else startUploads(scope, false);
}

/** The member's answer to an organisation's upload statement. */
export function answerAttestation(scope: string, yes: boolean): void {
  existingRun(scope)?.answer?.(yes);
}

/** The personal upload statement was agreed to (or the page read it afresh): nothing to ask now. */
export function clearRights(scope: string): void {
  const run = existingRun(scope);
  if (run?.snapshot.rights) publish(run, { rights: null, halt: run.snapshot.halt === 'rights' ? null : run.snapshot.halt, problem: run.snapshot.halt === 'rights' ? null : run.snapshot.problem });
}

/** The member has seen how the last run went (they are on the page, or pressed Done on the line). */
export function markSeen(scope: string): void {
  const run = existingRun(scope);
  if (run?.snapshot.unseen) publish(run, { unseen: false });
}

/** Sessions the run is using, so the page never counts them as "did not finish". */
export function sessionsInUse(scope: string): ReadonlySet<string> {
  return existingRun(scope)?.claimed ?? new Set<string>();
}

/** Sign-out, or the account changed: every run stops and every list is forgotten. */
export function endUploadRuns(): void {
  for (const run of everyRun()) {
    run.answer?.(false);
    run.stopAll?.abort();
    forgetRun(run.scope);
  }
  if (guards) { for (const stop of guards) stop(); guards = null; }
  showTitle(null);
  tellEveryone();
}

/** Whether any upload run is moving in this tab. */
export function uploadsMoving(): boolean {
  return anyRunning();
}
