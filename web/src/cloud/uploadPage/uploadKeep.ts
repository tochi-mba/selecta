import { flagListed } from '../../flags';
import { browserPacing, heldElsewhere } from '../cloudUploadPacing';
import { dropCopies, dropEveryCopy, readCopies, resumes, watchCopies } from './uploadCopies';
import { forgetEveryKept, forgetKept, readKept, writeKept, type KeptList, type KeptRow } from './uploadKeepStore';
import { folderOf } from './uploadFiles';
import { allAllowed, readAgain } from './uploadHandles';
import { MOVED } from './uploadPageWords';
import { attachFile, existingRun, forgetRun, newId, publish, runFor, subscribeRuns, type Elsewhere, type Entry, type FileState, type Run, type UploadItem } from './uploadRunState';

// The upload list outlives the tab (`cloud.upload_keeps_going`).
//
// - Kept: every change to the list is written to this device (uploadKeepStore.ts) a moment after
//   it happens, and at once when the tab is hidden or closing. A reload, a closed tab, a tab the
//   browser discarded or a crash brings the list back where it was.
// - One tab has the list: a Web Lock per place, held while this tab has songs listed. Another tab
//   of this browser shows how that tab is doing (over a BroadcastChannel) and can take the list
//   over with one press; the tab that had it stops, keeps everything, and lets go.
// - Coming back: the songs that were still to go wait for their files. Where the browser gave
//   handles (Chrome, Edge) one press carries on, and after a reload while uploading, with the
//   browser still allowing it, the list carries on by itself. Elsewhere the page asks for the same
//   files or folder again and each song carries on from where it stopped.
// - With `cloud.upload_resume`: every song the browser still allows reading is read back at once,
//   however long ago the list stopped (within its 14 days), and a song with a copy kept on the
//   device (uploadCopies.ts) comes back from it; a list that was uploading carries on by itself
//   with whatever came back, and only the rest wait for a press, or, with no handle and no copy,
//   to be chosen again.

export const keepsGoing = (): boolean => flagListed('cloud.upload_keeps_going');

/** A list this old is forgotten when it comes back; one with nothing left to do, sooner. */
const KEEP_FOR_MS = 14 * 24 * 3600_000;
const DONE_KEEP_MS = 24 * 3600_000;
/** A list that was uploading when it was last written, and comes back this soon (a reload, a
 * discarded tab), carries on by itself where the browser still allows reading its files. With
 * `cloud.upload_resume` the list's own lifetime is the only limit: a browser that still allows
 * reading the songs days later means the member chose that. */
const BY_ITSELF_MS = 30 * 60_000;
/** How soon a change is written, and how often another tab hears how this one is doing. */
const WRITE_AFTER_MS = 400;
const TELL_EVERY_MS = 1000;
/** How long a press to take the list over waits for the other tab to let go. */
const TAKE_WAIT_MS = 15_000;

const lockName = (scope: string) => `selecta-upload-list:${scope}`;

// --- one tab has the list ------------------------------------------------------------------------

const held = new Map<string, () => void>();

/** Whether this tab may run and keep the list for `scope`. Without Web Locks every tab may, as
 * before. */
export function holdsList(scope: string): boolean {
  return held.has(scope) || !browserPacing.locks();
}

/** Take the list for this tab. `wait`: wait for the tab that has it to let go (a take-over). */
export function claimList(scope: string, wait: AbortSignal | null = null): Promise<boolean> {
  const locks = browserPacing.locks();
  if (held.has(scope)) return Promise.resolve(true);
  // without Web Locks no tab can tell another has it: this one keeps it, as every tab did before
  if (!locks) { held.set(scope, () => { held.delete(scope); }); return Promise.resolve(true); }
  return new Promise<boolean>((resolve) => {
    void locks.request(lockName(scope), wait ? { signal: wait } : { ifAvailable: true }, (lock) => {
      if (!lock) { resolve(false); return undefined; }
      return new Promise<void>((free) => {
        held.set(scope, () => { held.delete(scope); free(); });
        listen(scope);
        if (existingRun(scope)?.snapshot.elsewhere) publish(runFor(scope), { elsewhere: null });
        resolve(true);
      });
    }).catch(() => resolve(false));
  });
}

function releaseList(scope: string): void {
  held.get(scope)?.();
}

// --- what the tabs tell each other ------------------------------------------------------------------

type Message =
  | { kind: 'progress'; state: Elsewhere }
  | { kind: 'hello' }
  | { kind: 'take' }
  | { kind: 'let-go' };

const channels = new Map<string, BroadcastChannel>();
let stopForTake: (scope: string) => Promise<void> = async () => undefined;
let carryOnAfterTake: (scope: string) => void = () => undefined;

/** How the list's own module stops a run and starts one, given here so this module never imports
 * it (uploadRun.ts imports this one). */
export function keepHooks(hooks: { stop: (scope: string) => Promise<void>; carryOn: (scope: string) => void }): void {
  stopForTake = hooks.stop;
  carryOnAfterTake = hooks.carryOn;
}

function listen(scope: string): BroadcastChannel | null {
  const known = channels.get(scope);
  if (known) return known;
  if (typeof BroadcastChannel === 'undefined') return null;
  let line: BroadcastChannel;
  try { line = new BroadcastChannel(lockName(scope)); } catch { return null; }
  line.onmessage = (event: MessageEvent<Message>) => heard(scope, event.data);
  channels.set(scope, line);
  return line;
}

function say(scope: string, message: Message): void {
  try { listen(scope)?.postMessage(message); } catch { /* the channel closed */ }
}

function elsewhereOf(run: Run): Elsewhere {
  const { tally } = run.snapshot;
  return { running: run.snapshot.running, total: tally.total, settled: tally.settled, added: tally.added, bytes: tally.bytes, doneBytes: tally.doneBytes };
}

const NOTHING_YET: Elsewhere = { running: false, total: 0, settled: 0, added: 0, bytes: 0, doneBytes: 0 };

function heard(scope: string, message: Message | null): void {
  if (!message || typeof message !== 'object') return;
  const mine = held.has(scope);
  if (message.kind === 'hello' && mine) { const run = existingRun(scope); if (run) say(scope, { kind: 'progress', state: elsewhereOf(run) }); return; }
  if (message.kind === 'progress' && !mine) { publish(runFor(scope), { elsewhere: message.state }); return; }
  if (message.kind === 'take' && mine) { void handOver(scope); return; }
  // the other tab cleared its list: there is none to show (this tab's turn, waiting on the lock,
  // finds nothing kept and lets go again)
  if (message.kind === 'let-go' && !mine) { const run = existingRun(scope); if (run?.snapshot.elsewhere) publish(run, { elsewhere: null }); }
}

/** This tab's turn for the list, waited for while another tab has it, by scope. */
const turns = new Map<string, { stop: AbortController; got: Promise<boolean> }>();

/** Wait in line for the list while another tab has it. When that tab closes, crashes, is
 * discarded or lets go, this one takes the list and carries it on, by itself where it was
 * uploading moments ago and the browser still allows reading the songs. A tab waiting also tells
 * the browser that the tab with the list is holding up another (Chrome then never freezes it to
 * save energy while hidden). */
function waitTurn(scope: string): Promise<boolean> {
  const known = turns.get(scope);
  if (known) return known.got;
  if (!browserPacing.locks()) return Promise.resolve(false);
  const stop = new AbortController();
  const got = claimList(scope, stop.signal).then(async (mine) => {
    turns.delete(scope);
    if (!mine) return false;
    const run = runFor(scope);
    if (run.snapshot.elsewhere) publish(run, { elsewhere: null });
    restored.delete(scope);
    const carry = await restoreKept(scope);
    // nothing kept: no list anywhere, so this tab does not hold one either
    if (!runFor(scope).order.length) { releaseList(scope); return true; }
    if (carry) carryOnAfterTake(scope);
    return true;
  });
  turns.set(scope, { stop, got });
  return got;
}

/** This tab shows the list another tab has, and waits its turn for it. */
function showElsewhere(scope: string, state: Elsewhere | null): void {
  listen(scope);
  say(scope, { kind: 'hello' });
  const run = runFor(scope);
  publish(run, { elsewhere: state ?? run.snapshot.elsewhere ?? NOTHING_YET });
  void waitTurn(scope);
}

/** Another tab asked for the list: stop here, keep everything, and let go. */
async function handOver(scope: string): Promise<void> {
  const run = existingRun(scope);
  const wasRunning = Boolean(run?.snapshot.running);
  if (run) {
    await stopForTake(scope);
    await writeNow(scope, wasRunning);
  }
  const deps = run?.deps ?? null;
  forgetRun(scope);
  forgetSaved(scope);
  releaseList(scope);
  // this tab now shows the other one's list, as any other tab does
  const left = runFor(scope);
  left.deps = deps;
  showElsewhere(scope, run ? elsewhereOf(run) : NOTHING_YET);
}

/** "Use this tab instead": ask the tab that has the list to let go, then bring it back here. */
export async function takeList(scope: string): Promise<boolean> {
  // this tab is already in line for it: asked to let go, the other tab hands it to that wait
  const turn = waitTurn(scope);
  say(scope, { kind: 'take' });
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<false>((resolve) => { timer = setTimeout(() => resolve(false), TAKE_WAIT_MS); });
  const got = await Promise.race([turn, late]);
  clearTimeout(timer);
  return got;
}

// --- keeping the list ---------------------------------------------------------------------------------

/** What was last written for each song of each list, by its key, to write only what changed. */
const saved = new Map<string, Map<string, string>>();
const savedList = new Map<string, string>();
const writeTimers = new Map<string, ReturnType<typeof setTimeout>>();
const toldAt = new Map<string, number>();
let watching = false;

function forgetSaved(scope: string): void {
  saved.delete(scope);
  savedList.delete(scope);
  const timer = writeTimers.get(scope);
  if (timer) clearTimeout(timer);
  writeTimers.delete(scope);
}

/** States a song is kept in. One on its way is kept as waiting: it carries on from the server's
 * record of what landed. */
function keptState(state: FileState): FileState {
  return state === 'checking' || state === 'uploading' || state === 'finishing' || state === 'verifying' || state === 'stopped' ? 'waiting' : state;
}

function rowOf(run: Run, entry: Entry, item: UploadItem, order: number): KeptRow {
  return {
    scope: run.scope, key: entry.key, order, name: item.name, size: item.size, lastModified: entry.lastModified ?? 0,
    ...(entry.type ? { type: entry.type } : {}),
    ...(entry.handle ? { handle: entry.handle } : {}), ...(entry.root ? { root: entry.root } : {}), ...(entry.sha ? { sha: entry.sha } : {}),
    ...(entry.session ? { upload: entry.session.id } : {}),
    state: keptState(item.state), held: item.held, ...(item.why ? { why: item.why } : {}), ...(item.detail ? { detail: item.detail } : {}), keepCopy: entry.keepCopy,
    // an added song is followed until it is ready to mix, after a reload too (cloud.upload_pipeline)
    ...(item.asset ? { asset: item.asset } : {}), ...(item.code ? { code: item.code } : {}),
  };
}

const signature = (row: KeptRow) => [row.order, row.state, row.held, row.why ?? '', row.detail ?? '', row.sha ?? '', row.upload ?? '', row.keepCopy, row.handle ? 1 : 0, row.asset ?? '', row.code ?? ''].join('|');

async function writeNow(scope: string, running?: boolean): Promise<void> {
  const timer = writeTimers.get(scope);
  if (timer) clearTimeout(timer);
  writeTimers.delete(scope);
  const run = existingRun(scope);
  if (!run || !holdsList(scope) || !keepsGoing()) return;
  const before = saved.get(scope) ?? new Map<string, string>();
  const now = new Map<string, string>();
  const put: KeptRow[] = [];
  run.order.forEach((id, order) => {
    const entry = run.entries.get(id);
    const item = run.items.get(id);
    if (!entry || !item) return;
    const row = rowOf(run, entry, item, order);
    const sign = signature(row);
    now.set(entry.key, sign);
    if (before.get(entry.key) !== sign) put.push(row);
  });
  const drop = [...before.keys()].filter((key) => !now.has(key));
  if (!run.order.length) {
    // an emptied list is forgotten, with any copies its songs kept, and another tab may have it
    forgetSaved(scope);
    void dropCopies(scope);
    await forgetKept(scope);
    releaseList(scope);
    say(scope, { kind: 'let-go' });
    return;
  }
  const list: KeptList = { scope, savedAt: Date.now(), running: running ?? run.snapshot.running, duplicates: run.snapshot.duplicates };
  const listSign = `${list.running}|${list.duplicates}`;
  // the list's own record is written with every change, so its date says when it was last seen
  const listChanged = savedList.get(scope) !== listSign || put.length > 0 || drop.length > 0;
  if (!listChanged) return;
  if (await writeKept(scope, put, drop, list)) {
    saved.set(scope, now);
    savedList.set(scope, listSign);
  }
}

function changed(): void {
  for (const scope of held.keys()) {
    const run = existingRun(scope);
    if (!run) continue;
    if (!writeTimers.has(scope)) writeTimers.set(scope, setTimeout(() => { void writeNow(scope); }, WRITE_AFTER_MS));
    // the other tabs hear how this one is doing, at most once a second
    const last = toldAt.get(scope) ?? 0;
    if (Date.now() - last >= TELL_EVERY_MS) { toldAt.set(scope, Date.now()); say(scope, { kind: 'progress', state: elsewhereOf(run) }); }
  }
}

function writeAll(): void {
  for (const scope of held.keys()) void writeNow(scope);
}

function watch(): void {
  if (watching || typeof window === 'undefined') return;
  watching = true;
  subscribeRuns(changed);
  // the copies songs keep on the device are made for the lists this tab has (cloud.upload_resume)
  watchCopies(holdsList);
  // hidden or closing: written at once, not a moment later
  window.addEventListener('pagehide', writeAll);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') writeAll(); });
}

/** Songs were chosen in this tab: take the list (false when another tab has it) and keep it. */
export async function keepList(scope: string): Promise<boolean> {
  if (!keepsGoing()) return true;
  watch();
  if (!(await claimList(scope))) { showElsewhere(scope, null); return false; }
  return true;
}

/** The list was cleared: forget it here and on this device, and let another tab have one. */
export function dropKept(scope: string): void {
  if (!keepsGoing()) return;
  forgetSaved(scope);
  void forgetKept(scope);
  void dropCopies(scope);
  if (held.has(scope)) { releaseList(scope); say(scope, { kind: 'let-go' }); }
}

/** Sign-out, or the account changed: nothing is kept, no list is held, no tab is told more. */
export function dropEveryKept(): void {
  for (const turn of turns.values()) turn.stop.abort();
  turns.clear();
  for (const scope of [...held.keys()]) releaseList(scope);
  for (const scope of [...saved.keys()]) forgetSaved(scope);
  for (const line of channels.values()) { try { line.close(); } catch { /* closed */ } }
  channels.clear();
  restored.clear();
  void forgetEveryKept();
  void dropEveryCopy();
}

// --- bringing the list back ----------------------------------------------------------------------------

const restored = new Set<string>();

const SETTLED_KEPT: ReadonlySet<FileState> = new Set(['added', 'already', 'skipped']);
/** A kept song whose file may still be wanted: one not finished with, or one set aside as already
 * in the library while the member had not chosen skip or keep copies, whose copy uploadCopies.ts
 * keeps for "Upload a copy anyway" (until 2026-12-06 a reload dropped it, T-20261130-772c). */
const wantsItsFile = (row: KeptRow) => !SETTLED_KEPT.has(row.state) || (row.state === 'already' && row.held);

/** Bring back the list kept for `scope`, once per visit. Resolves true when it should carry on by
 * itself (it was uploading moments ago and the browser still allows reading every file). */
export async function restoreKept(scope: string): Promise<boolean> {
  if (!keepsGoing() || restored.has(scope)) return false;
  restored.add(scope);
  watch();
  const run = runFor(scope);
  if (run.order.length) return false;
  const locks = browserPacing.locks();
  if (locks && !held.has(scope) && await heldElsewhere(locks, lockName(scope))) { showElsewhere(scope, null); return false; }
  const kept = await readKept(scope);
  const resume = resumes();
  // copies with no list to name them are of no use to anyone
  if (!kept) { void dropCopies(scope); return false; }
  const age = Date.now() - kept.list.savedAt;
  const nothingLeft = kept.rows.every((row) => SETTLED_KEPT.has(row.state));
  if (age > KEEP_FOR_MS || (nothingLeft && age > DONE_KEEP_MS)) { await forgetKept(scope); void dropCopies(scope); return false; }
  if (!(await claimList(scope))) { showElsewhere(scope, null); return false; }
  // songs chosen while this was read win: the kept list is not laid over them
  if (run.order.length) return false;
  // the copies songs kept on this device, read before anything is drawn so none of them is ever
  // shown as a song to choose again (left by an earlier visit with cloud.upload_resume on, they go)
  const copies = resume ? await readCopies(scope, kept.rows.filter(wantsItsFile)) : new Map<string, File>();
  if (!resume) void dropCopies(scope);
  if (run.order.length) return false;
  const sign = new Map<string, string>();
  for (const row of kept.rows) {
    const id = newId();
    const toGo = !SETTLED_KEPT.has(row.state);
    const copy = wantsItsFile(row) ? copies.get(row.key) : undefined;
    const away = toGo && !copy ? (row.handle ? 'ask' : 'choose') : undefined;
    run.keys.add(row.key);
    run.order.push(id);
    run.entries.set(id, {
      key: row.key, lastModified: row.lastModified, tries: 0, keepCopy: row.keepCopy, askedAgain: false, base: 0, queued: false,
      ...(copy ? { file: copy } : {}), ...(row.type ? { type: row.type } : {}),
      ...(row.handle ? { handle: row.handle } : {}), ...(row.root ? { root: row.root } : {}), ...(row.sha ? { sha: row.sha } : {}),
    });
    // a song that needed attention is tried again when the list carries on
    const folder = folderOf(row.key);
    run.items.set(id, {
      id, name: row.name, size: row.size, state: toGo ? 'waiting' : row.state, sent: 0, resumed: false, held: row.held,
      ...(toGo ? { away } : { ...(row.why ? { why: row.why } : {}), ...(row.detail ? { detail: row.detail } : {}), ...(row.asset ? { asset: row.asset } : {}), ...(row.code ? { code: row.code } : {}) }),
      ...(copy ? { keep: 'copy' as const } : {}),
      ...(folder ? { folder } : {}),
    });
    sign.set(row.key, signature(row));
    if (row.upload) run.remembered.add(row.upload);
  }
  saved.set(scope, sign);
  savedList.set(scope, `${kept.list.running}|${kept.list.duplicates}`);
  publish(run, { kept: { savedAt: kept.list.savedAt, wasRunning: kept.list.running }, duplicates: kept.list.duplicates, unseen: false });
  if (!resume) {
    if (!kept.list.running || age > BY_ITSELF_MS) return false;
    const away = [...run.entries.values()].filter((entry) => !entry.file);
    if (!away.length || away.some((entry) => !entry.handle)) return false;
    return allAllowed(away.map((entry) => entry.root ?? entry.handle!));
  }
  // every song the browser still allows reading comes back now, with no prompt, however long ago
  // the list stopped: the rest wait for one press (the browser asks once for all of them)
  const asked = [...run.entries].filter(([id, entry]) => !entry.file && entry.handle && run.items.get(id)?.away === 'ask');
  if (asked.length) {
    const back = await readAgain(asked.map(([, entry]) => entry), false);
    for (const [id, entry] of asked) {
      const answer = back.get(entry);
      const item = run.items.get(id);
      if (!answer || !item || run.entries.get(id) !== entry) continue;
      if (answer.file) attachFile(run, id, answer.file, { keep: 'handle' });
      else if (answer.why === 'gone') run.items.set(id, { ...item, away: 'choose', detail: MOVED });
    }
    publish(run);
  }
  // a list that was uploading carries on by itself with every song that came back
  return kept.list.running && [...run.entries.values()].some((entry) => Boolean(entry.file));
}
