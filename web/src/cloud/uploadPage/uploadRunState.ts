import { changes } from '../../store';
import type { SongCandidate } from '../../media/songMatch';
import type { Api } from '../api';
import type { UploadRights } from '../uploadConsent';
import type { UploadSession } from '../uploadParts';

// The upload run's state (`cloud.upload_page`): the list of chosen songs and how each is doing.
//
// It lives outside React, as the device import does (importSession.ts), so an upload keeps going
// when the member opens another page of SelectaDJ: the page and the line above every page both
// read the same snapshot. One run per place songs go to (a workspace, or one venue of an
// organisation). The files themselves stay in this tab's memory, so a closed or reloaded tab ends
// the run; what reached storage is kept by the server and carried on when the same file is chosen
// again (uploadParts.ts). With `cloud.upload_keeps_going` the list itself is also kept on this
// device (uploadKeep.ts), with the handles that let Chrome and Edge read the files again.

/** Where one song is. */
export type FileState =
  /** chosen, its turn has not come */
  | 'waiting'
  /** being read, and asked about */
  | 'checking'
  | 'uploading'
  /** every byte is sent; the cloud library is finishing the upload */
  | 'finishing'
  /** every byte arrived and SelectaDJ is checking it is real audio (`storage.upload_check_worker`):
   * the next songs go meanwhile */
  | 'verifying'
  | 'added'
  /** nothing sent: the cloud library has it, or it is the same as another song in the list */
  | 'already'
  /** not taken, with the reason (too big, empty, not audio after all) */
  | 'skipped'
  /** it could go, but did not: the reason and a way to try again */
  | 'failed'
  /** stopped by the member; what was sent is kept */
  | 'stopped';

export type FailWhy = 'room' | 'connection' | 'file' | 'other';

export type UploadItem = {
  readonly id: number;
  readonly name: string;
  readonly size: number;
  readonly state: FileState;
  /** Bytes that have reached storage so far. */
  readonly sent: number;
  /** It carries on from an upload that did not finish earlier. */
  readonly resumed: boolean;
  /** Already in the library, and set aside until the member says skip or keep copies. */
  readonly held: boolean;
  readonly why?: FailWhy;
  /** The reason, in plain words. */
  readonly detail?: string;
  /** Kept from an earlier visit (`cloud.upload_keeps_going`) and its file is not in this tab yet:
   * 'ask' SelectaDJ may read it again once the browser allows it, 'choose' it has to be chosen
   * again. */
  readonly away?: 'ask' | 'choose';
  /** How it comes back after a reload with no choosing again (`cloud.upload_resume`): 'handle' the
   * browser can give the file again, 'copy' a copy waits in this site's storage on the device.
   * None: a reload would ask for it to be chosen again. */
  readonly keep?: 'handle' | 'copy';
  /** The stored song an added upload became, so Upload music can follow it until it is ready to
   * mix (`cloud.upload_pipeline`). */
  readonly asset?: string;
  /** The server's stable reason a song was not taken (`audio_check`'s refusal codes, `quota`),
   * or the one the page gives a refusal that came without one, for grouping problems. */
  readonly code?: string;
  /** The folder the song was chosen from, where the browser said, for grouping by album. */
  readonly folder?: string;
};

/** Why a run with songs still to go is not moving. 'room': Cloud storage ran out, so the rest
 * wait (`cloud.upload_keeps_going`); 'moved': another tab took the list over. */
export type Halt = 'member' | 'rights' | 'declined' | 'service' | 'sign_in' | 'refused' | 'room' | 'moved';

export type Tally = {
  total: number;
  bytes: number;
  /** Bytes dealt with in this run: a song that is finished with counts whole. */
  doneBytes: number;
  waiting: number;
  checking: number;
  /** Uploading, finishing, or sent and being checked. */
  uploading: number;
  added: number;
  already: number;
  /** Of `already`: set aside for the skip or keep answer. */
  held: number;
  skipped: number;
  failed: number;
  /** Of `failed`: no room left in Cloud storage. */
  noRoom: number;
  stopped: number;
  /** Finished with, nothing more to do: added, already there or skipped. */
  settled: number;
  /** Still to go in a run: waiting, checking or uploading. */
  toGo: number;
  /** Bytes of the songs not yet started. */
  waitingBytes: number;
  /** Of `waiting`: kept from an earlier visit with no file in this tab yet, and of those, the ones
   * SelectaDJ may read again once the browser allows it. */
  away: number;
  awayAsk: number;
  /** Songs still to finish whose file is in this tab only: a reload would ask for each to be
   * chosen again (`cloud.upload_resume`). */
  unkept: number;
};

/** Another tab of this browser has the upload list (`cloud.upload_keeps_going`). */
export type Elsewhere = { running: boolean; total: number; settled: number; added: number; bytes: number; doneBytes: number };

/** The list came back from this device after a reload or a closed tab. */
export type Kept = { savedAt: number; wasRunning: boolean };

export type Attestation = { statement: string; version: string };

export type RunSnapshot = {
  readonly items: readonly UploadItem[];
  readonly tally: Tally;
  readonly running: boolean;
  readonly halt: Halt | null;
  /** Plain words for a halt that has some to say. */
  readonly problem: string | null;
  /** The run is waiting for the connection and carries on by itself. */
  readonly offline: boolean;
  /** Why the run is waiting: the browser has no network ('offline') or the API isn't answering ('unreachable'). */
  readonly waitReason?: 'offline' | 'unreachable' | null;
  /** Files left out of the list because they are not music the cloud library takes. */
  readonly ignored: number;
  /** Songs left out because the list was full (only with `cloud.upload_pipeline` off: on, the
   * list takes everything chosen). */
  readonly overflow: number;
  readonly duplicates: 'undecided' | 'skip' | 'keep';
  /** An organisation's upload statement, waiting for the member's answer. */
  readonly ask: Attestation | null;
  /** The personal upload statement a refused start carried. */
  readonly rights: UploadRights | null;
  /** Bytes a second, once it is steady; null before. */
  readonly rate: number | null;
  /** A run has ended and the member has not looked at how it went. */
  readonly unseen: boolean;
  /** Bytes have not moved for a while although the run is going: no time left is said. */
  readonly stalled?: boolean;
  /** Kept from an earlier visit (`cloud.upload_keeps_going`). */
  readonly kept?: Kept | null;
  /** Another tab has the list, with how it is doing as that tab last said. */
  readonly elsewhere?: Elsewhere | null;
  /** The browser is being asked to let SelectaDJ read the kept files again. */
  readonly asking?: boolean;
  /** The last press asked and the browser did not allow reading some kept songs: they wait for
   * another press (`cloud.upload_resume`). */
  readonly notAllowed?: boolean;
  /** The device has no room left for a copy of every song still to go, so some would have to be
   * chosen again after a reload (`cloud.upload_resume`, uploadCopies.ts). */
  readonly copies?: 'short' | null;
};

const NO_TALLY: Tally = Object.freeze({
  total: 0, bytes: 0, doneBytes: 0, waiting: 0, checking: 0, uploading: 0, added: 0, already: 0, held: 0, skipped: 0, failed: 0, noRoom: 0,
  stopped: 0, settled: 0, toGo: 0, waitingBytes: 0, away: 0, awayAsk: 0, unkept: 0,
});

export const EMPTY_RUN: RunSnapshot = Object.freeze({
  items: Object.freeze([]) as readonly UploadItem[], tally: NO_TALLY, running: false, halt: null, problem: null, offline: false, waitReason: null, ignored: 0,
  overflow: 0, duplicates: 'undecided', ask: null, rights: null, rate: null, unseen: false,
});

export type RunDeps = {
  api: Api;
  workspaceId: string;
  /** A business venue the songs are for (ADR-0448 per-venue storage). */
  venueId?: string;
  /** Told when songs were added, so the account's storage and the Library read again. */
  onAccepted?: () => void;
};

/** A file handle a browser with the File System Access pickers gives (`cloud.upload_keeps_going`):
 * kept on this device so the file can be read again after a reload. */
export type FileHandleLike = {
  kind: 'file';
  name: string;
  getFile: () => Promise<File>;
  queryPermission?: (descriptor?: { mode?: 'read' | 'readwrite' }) => Promise<string>;
  requestPermission?: (descriptor?: { mode?: 'read' | 'readwrite' }) => Promise<string>;
};

/** The handle whose permission covers a file: a chosen folder, or the file itself. */
export type RootHandleLike = {
  kind: 'file' | 'directory';
  name: string;
  queryPermission?: (descriptor?: { mode?: 'read' | 'readwrite' }) => Promise<string>;
  requestPermission?: (descriptor?: { mode?: 'read' | 'readwrite' }) => Promise<string>;
};

/** What the run keeps for one song that the page never needs: the file and its upload. */
export type Entry = {
  /** None for a song kept from an earlier visit until its file is back in this tab. */
  file?: File;
  key: string;
  /** Where the file can be read again after a reload, where the browser gave a handle. */
  handle?: FileHandleLike;
  root?: RootHandleLike;
  /** The file's last change, so a kept fingerprint is used only for the very same file. */
  lastModified?: number;
  /** The file's kind as the browser said it, so a copy read back after a reload says the same. */
  type?: string;
  sha?: string;
  session?: UploadSession;
  /** Stops this one song. */
  stop?: AbortController;
  /** Taken out of the list while it was on its way. */
  removed?: boolean;
  tries: number;
  /** The member said keep copies, so a copy already in the library does not set it aside. */
  keepCopy: boolean;
  /** Its upload was gone and it was asked about once more. */
  askedAgain: boolean;
  /** Bytes already in storage when this go began. */
  base: number;
  /** Read, asked about and in line for its turn: it still says "waiting", and is not read again. */
  queued: boolean;
};

export type Run = {
  scope: string;
  deps: RunDeps | null;
  order: number[];
  items: Map<number, UploadItem>;
  entries: Map<number, Entry>;
  keys: Set<string>;
  snapshot: RunSnapshot;
  /** Stops the whole run. */
  stopAll: AbortController | null;
  /** Checked and ready for their turn. */
  ready: number[];
  preparing: Promise<void> | null;
  /** Uploads that did not finish, as the server listed them when the run began. */
  pending: UploadSession[];
  /** Sessions this run is sending into. */
  claimed: Set<string>;
  /** Song identities already queued or sent in this run, for cross-batch dedupe. */
  claimedSongs: SongCandidate[];
  /** Uploads songs of a list kept from an earlier visit were going into: never listed as ones that
   * did not finish, and carried on when their song's turn comes (`cloud.upload_keeps_going`). */
  remembered: Set<string>;
  /** An organisation's confirmed batch, sent with every plan of this run. */
  batchId: string | null;
  answer: ((yes: boolean) => void) | null;
  hadError: boolean;
  /** Songs being sent right now, and what to call when none is. */
  active: number;
  idle: (() => void) | null;
  /** Bytes sent in this run, for the rate. */
  moved: number;
  rateAt: number;
  rateMoved: number;
  samples: number;
  /** The rate as measured, before it is steady enough to say. */
  rough: number | null;
  acceptedTimer: ReturnType<typeof setTimeout> | null;
  /** Songs whose bytes are all sent, waiting for SelectaDJ's check of them, by song. */
  checks: Map<number, Promise<void>>;
  flushTimer: ReturnType<typeof setTimeout> | null;
  /** When bytes last moved, for saying no time left while nothing moves. */
  movedAt: number;
  /** When this run began, for a notification only after a long one. */
  startedAt: number;
};

/** One run per workspace, or per venue of an organisation. */
export function scopeOf(workspaceId: string, venueId?: string): string {
  return venueId ? `${workspaceId}/${venueId}` : workspaceId;
}

const runs = new Map<string, Run>();
const listeners = changes();
let nextId = 1;

export function newId(): number {
  return nextId++;
}

export function runFor(scope: string): Run {
  let run = runs.get(scope);
  if (!run) {
    run = {
      scope, deps: null, order: [], items: new Map(), entries: new Map(), keys: new Set(), snapshot: EMPTY_RUN, stopAll: null, ready: [],
      preparing: null, pending: [], claimed: new Set(), claimedSongs: [], remembered: new Set(), batchId: null, answer: null, hadError: false, active: 0, idle: null, moved: 0,
      rateAt: 0, rateMoved: 0, samples: 0, rough: null, acceptedTimer: null, checks: new Map(), flushTimer: null, movedAt: 0, startedAt: 0,
    };
    runs.set(scope, run);
  }
  return run;
}

export function existingRun(scope: string): Run | null {
  return runs.get(scope) ?? null;
}

export function everyRun(): Run[] {
  return [...runs.values()];
}

export function forgetRun(scope: string): void {
  const run = runs.get(scope);
  if (run?.flushTimer) clearTimeout(run.flushTimer);
  if (run?.acceptedTimer) clearTimeout(run.acceptedTimer);
  runs.delete(scope);
}

export function snapshotOf(scope: string): RunSnapshot {
  return runs.get(scope)?.snapshot ?? EMPTY_RUN;
}

export function subscribeRuns(listener: () => void): () => void {
  return listeners.subscribe(listener);
}

/** Tell every reader to look again, after runs were forgotten. */
export function tellEveryone(): void {
  listeners.emit();
}

const SETTLED: ReadonlySet<FileState> = new Set(['added', 'already', 'skipped']);
const TO_GO: ReadonlySet<FileState> = new Set(['waiting', 'checking', 'uploading', 'finishing', 'verifying']);

function tallyOf(items: readonly UploadItem[]): Tally {
  const tally = { ...NO_TALLY };
  for (const item of items) {
    tally.total += 1;
    tally.bytes += item.size;
    const toGo = TO_GO.has(item.state);
    tally.doneBytes += toGo ? Math.min(item.sent, item.size) : item.size;
    if (toGo) tally.toGo += 1;
    if (SETTLED.has(item.state)) tally.settled += 1;
    if (item.state === 'waiting') {
      tally.waiting += 1;
      tally.waitingBytes += item.size;
      if (item.away) { tally.away += 1; if (item.away === 'ask') tally.awayAsk += 1; }
    } else if (item.state === 'checking') tally.checking += 1;
    else if (item.state === 'uploading' || item.state === 'finishing' || item.state === 'verifying') tally.uploading += 1;
    else if (item.state === 'added') tally.added += 1;
    else if (item.state === 'already') { tally.already += 1; if (item.held) tally.held += 1; }
    else if (item.state === 'skipped') tally.skipped += 1;
    else if (item.state === 'failed') { tally.failed += 1; if (item.why === 'room') tally.noRoom += 1; }
    else if (item.state === 'stopped') tally.stopped += 1;
    if (isUnkept(item)) tally.unkept += 1;
  }
  return tally;
}

/** A song the run still has to finish whose file is in this tab only: a reload would ask for it to
 * be chosen again (one set aside as already in the library is finished with until the member asks
 * for a copy). */
export function isUnkept(item: UploadItem): boolean {
  return !SETTLED.has(item.state) && !item.away && !item.keep;
}

/** A song's file is back in this tab (chosen again, read through its handle, or its copy): it
 * carries on from where it stopped. The item is redrawn by the caller's next publish. */
export function attachFile(run: Run, id: number, file: File, how: { handle?: FileHandleLike; root?: RootHandleLike; keep?: 'handle' | 'copy' } = {}): void {
  const entry = run.entries.get(id);
  const item = run.items.get(id);
  if (!entry || !item) return;
  // a file that changed since is read afresh
  if (entry.lastModified && entry.lastModified !== file.lastModified) entry.sha = undefined;
  entry.file = file;
  entry.lastModified = file.lastModified;
  if (file.type) entry.type = file.type;
  if (how.handle) { entry.handle = how.handle; entry.root = how.root ?? how.handle; }
  run.items.set(id, { ...item, size: file.size, away: undefined, detail: undefined, ...(how.keep ? { keep: how.keep } : {}) });
}

/** Tell everyone now: the list and its counts are built again from what the run holds. */
export function publish(run: Run, change: Partial<Omit<RunSnapshot, 'items' | 'tally'>> = {}): void {
  if (run.flushTimer) { clearTimeout(run.flushTimer); run.flushTimer = null; }
  const items = run.order.map((id) => run.items.get(id)!).filter(Boolean);
  run.snapshot = { ...run.snapshot, ...change, items, tally: tallyOf(items) };
  listeners.emit();
}

/** How often a song's bytes redraw the page: a figure that moved, not a state that changed. */
const PROGRESS_EVERY_MS = 120;

/** Tell everyone soon: for bytes moving, which arrive far more often than anyone can read. */
function publishSoon(run: Run): void {
  run.flushTimer ??= setTimeout(() => { run.flushTimer = null; publish(run); }, PROGRESS_EVERY_MS);
}

/** Change one song. The item is replaced, never altered, so a row that did not change is not
 * drawn again. */
export function patch(run: Run, id: number, change: Partial<Omit<UploadItem, 'id'>>, soon = false): void {
  const item = run.items.get(id);
  if (!item) return;
  run.items.set(id, { ...item, ...change });
  if (soon) publishSoon(run);
  else publish(run);
}
