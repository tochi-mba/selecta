import { useSyncExternalStore } from 'react';
import { onAccountMessage, setTabBusy } from '../accountTabs';
import { showTitle } from '../backgroundImport';
import { browserPacing, guardUnload, holdScreen } from '../cloudUploadPacing';
import { endAway, watchAway } from './uploadAway';
import { resumes } from './uploadCopies';
import { fileKey, folderOf, isAudioFile, LIST_LIMIT, pickAudio } from './uploadFiles';
import { askAgain, inTurns, readAgain, type Chosen } from './uploadHandles';
import { dropEveryKept, dropKept, holdsList, keepHooks, keepList, keepsGoing, restoreKept, takeList } from './uploadKeep';
import { MOVED } from './uploadPageWords';
import { takesEverything } from './uploadStages';
import { forgetReadiness } from './uploadReadiness';
import { drive, halt, letGo, sayEnd, wake } from './uploadRunEngine';
import { attachFile, EMPTY_RUN, everyRun, existingRun, forgetRun, newId, patch, publish, runFor, snapshotOf, subscribeRuns, tellEveryone, type Entry, type Run, type RunDeps, type RunSnapshot, type UploadItem } from './uploadRunState';

// What a member does with the upload run (`cloud.upload_page`): choose songs, start, stop one or
// all of them, carry on, try again, answer the one question about songs already in the library,
// and clear the list. The page (UploadPage.tsx) and the line above every page (PageUploadChip.tsx)
// both call these and read the same snapshot.

export { scopeOf, EMPTY_RUN } from './uploadRunState';
export type { FileState, RunSnapshot, Tally, UploadItem } from './uploadRunState';
export type { Chosen } from './uploadHandles';

/** The run for one place, as React reads it. */
export function useUploadRun(scope: string): RunSnapshot {
  const read = () => snapshotOf(scope);
  return useSyncExternalStore(subscribeRuns, read, () => EMPTY_RUN);
}

/** Give the run its way to the server. Called on every draw of the page and of the line above
 * the pages, so a run that outlives the page always asks with the newest sign-in. */
export function bindUploads(scope: string, deps: RunDeps): void {
  runFor(scope).deps = deps;
  if (!keepsGoing()) return;
  wakeKeeping();
  // the list kept on this device comes back once per visit, and carries on by itself after a
  // reload while it was uploading, where the browser still allows reading the files
  void restoreKept(scope).then((byItself) => { if (byItself) void carryOn(scope, false); });
}

let keeping = false;

/** Once a visit: the title and icon follow the runs, and a sign-out in another tab stops them. */
function wakeKeeping(): void {
  if (keeping) return;
  keeping = true;
  watchAway();
  keepHooks({ stop: stopAndWait, carryOn: (scope) => { void carryOn(scope, false); } });
  onAccountMessage((message) => { if (message.kind === 'signed-out') endUploadRuns(); });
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
  const stops = [guardUnload(anyRunning), holdScreen(browserPacing)];
  // with the list kept, the title and the tab's icon are uploadAway.ts's
  if (!keepsGoing()) {
    stops.push(subscribeRuns(titleNow));
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', titleNow);
      stops.push(() => document.removeEventListener('visibilitychange', titleNow));
    }
  }
  // a sign-out pressed in any tab says first that it stops these uploads
  setTabBusy({ uploading: true });
  stops.push(() => setTabBusy({ uploading: false }));
  guards = stops;
}

function unguard(): void {
  if (!guards || anyRunning()) return;
  for (const stop of guards) stop();
  guards = null;
  if (!keepsGoing()) showTitle(null);
}

// --- the list ------------------------------------------------------------------------------------

/** What a choice did. `found`: songs of a kept list it brought back; `left`: songs of that list
 * still to be chosen after it. */
export type Added = { added: number; ignored: number; overflow: number; found?: number; left?: number; elsewhere?: boolean };

/** Add chosen or dropped files to the list. Music only; a file already listed is not added twice.
 * Songs added while a run is going join it. */
export function addFiles(scope: string, files: readonly File[]): Added {
  const { audio, ignored } = pickAudio(files);
  const added = addChosen(scope, audio.map((file) => ({ file, path: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name })), ignored);
  return { added: added.added, ignored: added.ignored, overflow: added.overflow, ...(added.found ? { found: added.found } : {}) };
}

/** Songs chosen on the page (`cloud.upload_keeps_going`): this tab takes the list first, so only
 * one tab of the browser has it. Nothing is added while another tab has it. `skipped`: files a
 * folder walk passed over unread because they are not music, said as left out like any other. */
export async function addSongs(scope: string, chosen: readonly Chosen[], skipped = 0): Promise<Added> {
  if (keepsGoing() && !(await keepList(scope))) return { added: 0, ignored: 0, overflow: 0, elsewhere: true };
  return addChosen(scope, chosen, skipped);
}

const nameKey = (name: string, size: number) => `${name}\u0000${size}`;

/** The kept songs waiting for their files, by the file's own key, and by name and size (in list
 * order) for a song chosen another way this time. */
function awayIndex(run: Run): { byKey: Map<string, number>; byName: Map<string, number[]> } {
  const byKey = new Map<string, number>();
  const byName = new Map<string, number[]>();
  for (const [id, entry] of run.entries) {
    const item = run.items.get(id);
    if (entry.file || !item?.away) continue;
    byKey.set(entry.key, id);
    const name = nameKey(item.name, item.size);
    byName.set(name, [...(byName.get(name) ?? []), id]);
  }
  return { byKey, byName };
}

/** Where a song sat in the folder chosen, from its list key ("Crates/House/a.flac", size, date). */
const placeOf = (key: string) => key.split('\u0000')[0].replace(/\\/g, '/');

/** Whether one place is the other seen from a folder further up or down: "Music/Crates/a.flac"
 * and "Crates/a.flac" are the same song chosen from Music or from Crates. */
const samePlace = (one: string, other: string) => one === other || one.endsWith(`/${other}`) || other.endsWith(`/${one}`);

/** The kept song a chosen file is, or undefined. By its own key first; then, by name and size, the
 * one in the same place seen from another folder with the same date, so choosing the folder above
 * the one first chosen finds every song (`cloud.upload_resume`). Without it, as before: the last
 * song of that name and size. */
function awayFor(run: Run, away: ReturnType<typeof awayIndex>, file: File, path: string, resume: boolean): number | undefined {
  const exact = away.byKey.get(fileKey(file, path));
  if (exact !== undefined) return exact;
  const named = away.byName.get(nameKey(file.name, file.size));
  if (!named?.length) return undefined;
  if (!resume) return named[named.length - 1];
  const where = path.replace(/\\/g, '/');
  let best = named[0];
  let bestScore = -1;
  for (const id of named) {
    const entry = run.entries.get(id);
    if (!entry) continue;
    const score = (entry.lastModified === file.lastModified ? 2 : 0) + (samePlace(where, placeOf(entry.key)) ? 1 : 0);
    if (score > bestScore) { best = id; bestScore = score; }
  }
  return best;
}

function addChosen(scope: string, chosen: readonly Chosen[], ignoredBefore: number): Added {
  const run = runFor(scope);
  let added = 0;
  let found = 0;
  let overflow = 0;
  let ignored = ignoredBefore;
  const away = run.snapshot.tally.away ? awayIndex(run) : null;
  const everything = takesEverything();
  const resume = resumes();
  for (const one of chosen) {
    const { file } = one;
    if (!isAudioFile(file)) { ignored += 1; continue; }
    const key = fileKey(file, one.path);
    const back = away ? awayFor(run, away, file, one.path, resume) : undefined;
    if (away && back !== undefined) {
      const item = run.items.get(back)!;
      const name = nameKey(item.name, item.size);
      away.byKey.delete(run.entries.get(back)!.key);
      // with resume only this song is taken from its name's songs, so a second of the same name
      // and size is found too
      if (resume) away.byName.set(name, (away.byName.get(name) ?? []).filter((id) => id !== back));
      else away.byName.delete(name);
      attachFile(run, back, file, { handle: one.handle, root: one.root, ...(resume && one.handle ? { keep: 'handle' as const } : {}) });
      found += 1;
      continue;
    }
    if (run.keys.has(key)) continue;
    // with `cloud.upload_pipeline` everything chosen is listed: songs are read and asked about a few
    // at a time just before their turn, so a long list costs nothing up front
    if (!everything && run.order.length >= LIST_LIMIT) { overflow += 1; continue; }
    const id = newId();
    run.keys.add(key);
    run.order.push(id);
    const entry: Entry = { file, key, lastModified: file.lastModified, tries: 0, keepCopy: false, askedAgain: false, base: 0, queued: false, ...(file.type ? { type: file.type } : {}) };
    if (one.handle) { entry.handle = one.handle; entry.root = one.root ?? one.handle; }
    run.entries.set(id, entry);
    const folder = folderOf(one.path);
    run.items.set(id, {
      id, name: file.name, size: file.size, state: 'waiting', sent: 0, resumed: false, held: false, ...(folder ? { folder } : {}),
      // the browser can give it again after a reload (cloud.upload_resume)
      ...(resume && one.handle ? { keep: 'handle' as const } : {}),
    });
    added += 1;
  }
  // a confirmed batch covered the songs there were: more songs are asked about again
  if (added) run.batchId = null;
  // what the last choice left out, said until the next choice
  publish(run, { ignored, overflow, ...(added || found ? { unseen: false } : {}) });
  if ((added || found) && run.snapshot.running) wake(run);
  return { added, ignored, overflow, found, ...(away ? { left: run.snapshot.tally.away } : {}) };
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

/** Take several songs out at once, with one redraw (`cloud.upload_pipeline`'s Clear them). */
export function removeItems(scope: string, ids: readonly number[]): void {
  const run = existingRun(scope);
  if (!run) return;
  for (const id of ids) drop(run, id);
  if (!run.order.length && !run.snapshot.running) { forgetList(run); return; }
  publish(run);
}

function forgetList(run: Run): void {
  const deps = run.deps;
  dropKept(run.scope);
  forgetReadiness(run.scope);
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
  // the list is another tab's: this one takes it first (normally held from the first choice)
  if (keepsGoing() && !holdsList(scope)) { void keepList(scope).then((mine) => { if (mine) startUploads(scope, revive); }); return; }
  if (revive) for (const [id, item] of run.items) if (item.state === 'stopped') patch(run, id, { state: 'waiting', detail: undefined });
  // songs waiting for their files are not this run's until the files are back
  if (run.snapshot.tally.waiting - run.snapshot.tally.away <= 0) return;
  run.stopAll = new AbortController();
  run.startedAt = Date.now();
  run.movedAt = Date.now();
  publish(run, { running: true, halt: null, problem: null, offline: false, waitReason: null, rate: null, unseen: false, stalled: false, kept: null });
  guard();
  let ended: () => void = () => undefined;
  driving.set(scope, new Promise<void>((resolve) => { ended = resolve; }));
  void drive(run).catch(() => undefined).finally(() => {
    driving.delete(scope);
    ended();
    run.stopAll = null;
    if (run.acceptedTimer) { clearTimeout(run.acceptedTimer); run.acceptedTimer = null; }
    run.deps?.onAccepted?.();
    publish(run, { running: false, offline: false, waitReason: null, rate: null, ask: null, unseen: true });
    unguard();
    sayEnd(run);
  });
}

/** Runs going now, by place, settled when each ends. */
const driving = new Map<string, Promise<void>>();

/** Stop the run and wait for it to end: another tab is taking the list over. */
async function stopAndWait(scope: string): Promise<void> {
  const run = existingRun(scope);
  if (!run?.snapshot.running) return;
  const ending = driving.get(scope);
  run.answer?.(false);
  halt(run, 'moved');
  await ending;
}

/** Carry on a list kept from an earlier visit (`cloud.upload_keeps_going`): ask the browser once,
 * from the member's press, to let SelectaDJ read the kept files again, read them, then start
 * (`press` false: the browser already allows it, so nothing is asked). A song whose file is gone,
 * or that the browser would not allow, waits to be chosen again.
 *
 * With `cloud.upload_resume` a song the browser would not allow waits for the next press instead,
 * never to be chosen again (only a file that is gone is), and a press while the list is going
 * brings the kept songs into it. */
export async function carryOn(scope: string, press = true): Promise<void> {
  const run = existingRun(scope);
  const resume = resumes();
  if (!run || run.snapshot.asking || (run.snapshot.running && !resume)) return;
  if (keepsGoing() && !holdsList(scope) && !(await keepList(scope))) return;
  const away = [...run.entries].filter(([id, entry]) => !entry.file && entry.handle && run.items.get(id)?.away === 'ask');
  if (away.length && resume) {
    publish(run, { asking: true, notAllowed: false });
    let waiting = false;
    try {
      const back = await readAgain(away.map(([, entry]) => entry), press);
      // one redraw for the whole list, not one a song
      for (const [id, entry] of away) {
        const answer = back.get(entry);
        const item = run.items.get(id);
        if (!answer || !item || run.entries.get(id) !== entry) continue;
        if (answer.file) attachFile(run, id, answer.file, { keep: 'handle' });
        else if (answer.why === 'gone') run.items.set(id, { ...item, away: 'choose', detail: MOVED } satisfies UploadItem);
        else waiting = true;
      }
    } finally {
      // said only after a press: a list that came back by itself has not asked anyone anything
      publish(run, { asking: false, notAllowed: waiting && press });
    }
  } else if (away.length) {
    publish(run, { asking: true });
    try {
      const covers = (entry: Entry) => entry.root ?? entry.handle!;
      const allowed = press ? await askAgain(away.map(([, entry]) => covers(entry))) : new Set(away.map(([, entry]) => covers(entry)));
      const read = await inTurns(away, async ([id, entry]) => {
        if (!allowed.has(covers(entry))) return { id, file: null as File | null, missing: false };
        try { return { id, file: await entry.handle!.getFile(), missing: false }; } catch { return { id, file: null as File | null, missing: true }; }
      });
      // one redraw for the whole list, not one a song
      for (const { id, file, missing } of read) {
        const item = run.items.get(id);
        if (!item || !run.entries.has(id)) continue;
        if (file) attachFile(run, id, file);
        else run.items.set(id, { ...item, away: 'choose', detail: missing ? MOVED : undefined } satisfies UploadItem);
      }
    } finally {
      publish(run, { asking: false });
    }
  }
  // the list is going already: what came back joins it
  if (run.snapshot.running) { if (resume) wake(run); return; }
  startUploads(scope);
}

/** "Use this tab instead": the list moves here from the tab that has it. */
export function takeOver(scope: string): Promise<boolean> {
  return takeList(scope);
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
  const resume = resumes();
  for (const [id, item] of run.items) {
    if (!item.held) continue;
    if (answer === 'skip') { patch(run, id, { held: false }); continue; }
    const entry = run.entries.get(id);
    if (entry) entry.keepCopy = true;
    // one set aside before a reload has no file in this tab: it waits for it, as the rest of a
    // kept list does, rather than for a turn that could never come (cloud.upload_resume)
    const away = resume && entry && !entry.file ? (entry.handle ? 'ask' as const : 'choose' as const) : undefined;
    patch(run, id, { state: 'waiting', held: false, detail: undefined, ...(away ? { away } : {}) });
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
  const run = existingRun(scope);
  if (!run) return new Set<string>();
  return run.remembered.size ? new Set([...run.claimed, ...run.remembered]) : run.claimed;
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
  forgetReadiness();
  // nothing chosen here stays on this device for whoever signs in next
  if (keeping || keepsGoing()) { dropEveryKept(); endAway(); }
  tellEveryone();
}

/** Whether any upload run is moving in this tab. */
export function uploadsMoving(): boolean {
  return anyRunning();
}
