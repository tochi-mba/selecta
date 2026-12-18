import { isAbort } from '../../errors';
import { captureArt } from '../../media/art';
import { fileSha256 } from '../../media/identity';
import { displayNames } from '../../media/importer';
import { betterUploadCandidate, isPlaceholderArtist, sameSong, type SongCandidate } from '../../media/songMatch';
import { readFileTags } from '../../media/tags';
import { announce } from '../../ui/controls';
import { CloudError } from '../api';
import { getConnection, isOnline, reportUnreachable, serviceAnswers, waitForOnline } from '../connection';
import { uploadRows, uploadSnapshot } from '../cloudUploadQueue';
import { backoffMs, canHeal, classify, FAILURE_WORDS, plainMessage } from '../resilientRequest';
import { rightsAsked } from '../uploadConsent';
import { isChecking, waitForCheck } from '../uploadChecks';
import { resumableFor, sendParts, unfinishedUploads, type UploadDone, type UploadEntry, type UploadSession, type UploadStatus } from '../uploadParts';
import { keepsGoing } from './uploadKeep';
import { CHECK_FAILED, CONNECTION_LOST, DECLINED, endWords, memberWords, NO_ROOM, NO_ROOM_REST, NOT_AUDIO, NOT_FINISHED, NOT_READABLE, NOT_STARTED, RAN_OUT_OF_TIME, RIGHTS_FIRST, SAME_IN_LIST, SERVICE_DOWN, songs } from './uploadPageWords';
import { patch, publish, type Attestation, type FailWhy, type Halt, type Run } from './uploadRunState';
import { browserPut, progressFetch, type Put } from './uploadTransport';

// The upload run's work (`cloud.upload_page`): for each chosen song, read it, ask the cloud
// library about it, send it and finish it.
//
// - Two songs move at a time, each with up to two pieces on their way (one after any trouble).
// - A song is read and asked about just before its turn, a few at a time (`planGroup` in one
//   request), never the whole list up front: the first byte leaves in seconds however many songs
//   were chosen, and only a handful of songs hold Cloud storage ahead of being sent.
// - A song that matches an upload that did not finish (the same bytes and size) carries on from
//   what already reached storage.
// - A song the library already has is set aside, not asked about: the run goes on, and the page
//   asks once for all of them.
// - One song's trouble is that song's: a dropped connection is waited out and tried again, a
//   refusal is said in plain words, and the rest carry on. Only what stops every song stops the
//   run (the sign-in ended, uploads are switched off, the service is down).
// - With `storage.upload_check_worker` a song whose bytes are all sent says "Checking" while a
//   SelectaDJ worker checks it, and the next songs go meanwhile: its answer comes through the
//   account's live updates or one batched question for every song being checked (uploadChecks.ts),
//   and the run ends once every check has answered.
// - With `cloud.upload_keeps_going`: SelectaDJ's service not answering (a restart, a laptop just
//   woken) is waited out however long it takes without spending a song's goes, a busy check is
//   waited for, a piece that lands gives a song its goes back, and Cloud storage running out stops
//   the run with the rest waiting for room rather than refusing them one by one.

/** Everything a test may change; nothing else does. */
export const UPLOAD_TUNING: {
  filesAtOnce: number;
  piecesAtOnce: number;
  planGroup: number;
  /** How many goes a song or a question gets when the trouble can pass. */
  tries: number;
  retryMs: (attempt: number) => number;
  put: Put;
  hash: (file: Blob, signal: AbortSignal) => Promise<string>;
  now: () => number;
  /** Whether SelectaDJ's service answers right now (connection.ts), asked when a request failed. */
  answers: () => Promise<boolean>;
  /** How many times a song waits for a busy check before that counts against it. */
  busyWaits: number;
} = {
  filesAtOnce: 2,
  piecesAtOnce: 2,
  planGroup: 5,
  tries: 4,
  retryMs: (attempt) => backoffMs(attempt, 2_000, 30_000),
  put: browserPut,
  hash: (file, signal) => fileSha256(file, { signal }),
  now: () => Date.now(),
  answers: serviceAnswers,
  busyWaits: 20,
};

/** The member said no to an organisation's upload statement. */
class Declined extends Error {}


function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted || ms <= 0) { resolve(); return; }
    const done = () => { clearTimeout(timer); signal.removeEventListener('abort', done); resolve(); };
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', done);
  });
}

function resetRate(run: Run): void {
  run.rateAt = 0;
  run.rateMoved = run.moved;
  run.samples = 0;
  run.rough = null;
}

/** Wait out a failure that can pass: for the connection when it is gone, else a growing pause. */
async function waitToRetry(run: Run, attempt: number, signal: AbortSignal): Promise<void> {
  resetRate(run);
  if (!isOnline()) {
    const browserOffline = typeof navigator !== 'undefined' && navigator.onLine === false;
    const waitReason = browserOffline || getConnection().status === 'offline' ? 'offline' : 'unreachable';
    publish(run, { offline: true, waitReason, rate: null, stalled: false });
    await waitForOnline(signal).catch(() => undefined); // the wait ends either way; a stop is checked just below
    // the wait is over: the bar is not called still for the time it waited
    run.movedAt = Date.now();
    if (!signal.aborted) publish(run, { offline: false, waitReason: null });
    return;
  }
  if (run.snapshot.rate !== null) publish(run, { rate: null });
  await sleep(UPLOAD_TUNING.retryMs(attempt), signal);
}

/** A failure that can pass, with SelectaDJ's service itself not answering (a restart, a laptop
 * waking with no network yet): the whole tab is told, and the caller waits for it to come back
 * without spending one of the song's goes (`cloud.upload_keeps_going`). The question goes to the
 * service's own status, so storage refusing one piece is never mistaken for it. */
async function serviceDown(): Promise<boolean> {
  if (!keepsGoing() || !isOnline()) return false;
  if (await UPLOAD_TUNING.answers().catch(() => false)) return false;
  reportUnreachable();
  return true;
}

type Verdict =
  | { kind: 'again' }
  | { kind: 'halt'; why: Halt; words: string }
  | { kind: 'fail'; why: FailWhy; words: string }
  | { kind: 'gone' };

/** What one failure means. `sendParts`' own messages name a piece of the file, so they are never
 * shown: anything that is not the service's answer is the connection, and is tried again. */
function judge(problem: unknown): Verdict {
  if (!(problem instanceof CloudError)) {
    if (classify(problem) === 'signed_out') return { kind: 'halt', why: 'sign_in', words: FAILURE_WORDS.signed_out };
    return { kind: 'again' };
  }
  if (problem.status === 401) return { kind: 'halt', why: 'sign_in', words: FAILURE_WORDS.signed_out };
  if (problem.status === 413 || problem.code === 'storage_quota_exceeded' || problem.code === 'over_quota_read_only') return { kind: 'fail', why: 'room', words: NO_ROOM };
  if (problem.status === 403) return { kind: 'halt', why: 'refused', words: plainMessage(problem) };
  // the upload is gone, or ran out of time before it could be kept: the song is asked about afresh
  if (problem.status === 404 || problem.code === 'upload_expired') return { kind: 'gone' };
  if (canHeal(classify(problem))) return { kind: 'again' };
  return { kind: 'fail', why: 'other', words: plainMessage(problem) };
}

/** An organisation's upload statement, from a refused plan (ADR-0449). */
function attestationOf(problem: unknown): Attestation | null {
  const value = (problem ?? {}) as { code?: string; payload?: unknown };
  const payload = (value.payload ?? {}) as { detail?: unknown };
  const detail = (payload.detail ?? payload) as { code?: string; statement?: unknown; statement_version?: unknown };
  const code = value.code ?? detail.code;
  if (!code || !['upload_attestation_required', 'batch_overfull', 'batch_taken'].includes(code)) return null;
  if (typeof detail.statement !== 'string' || typeof detail.statement_version !== 'string') return null;
  return { statement: detail.statement, version: detail.statement_version };
}

/** Stop the run with songs still to go: those on their way stop, the rest stay as they are. */
export function halt(run: Run, why: Halt, words: string | null = null): void {
  if (run.snapshot.halt === null) publish(run, { halt: why, problem: words });
  run.stopAll?.abort();
}

function settle(run: Run, id: number, change: Parameters<typeof patch>[2]): void {
  const entry = run.entries.get(id);
  if (entry) entry.stop = undefined;
  // the service's words pass through memberWords, so an id or a reservation never reaches the page
  patch(run, id, 'detail' in change ? { ...change, detail: memberWords(change.detail) } : change);
}

/** Let go of an upload the run will not use, and the Cloud storage held for it. Best effort: the
 * server lets it lapse anyway. */
export function letGo(run: Run, sessionId: string): void {
  const deps = run.deps;
  if (!deps) return;
  run.claimed.delete(sessionId);
  void deps.api(`/uploads/${encodeURIComponent(sessionId)}`, { method: 'DELETE' }, deps.workspaceId).catch(() => undefined); // best effort: the server lets an unfinished session lapse anyway
}

/** Tell the account and the Library that songs arrived, at most every few seconds. */
function accepted(run: Run): void {
  run.acceptedTimer ??= setTimeout(() => { run.acceptedTimer = null; run.deps?.onAccepted?.(); }, 2_000);
}

/** Songs whose turn has not come and that have not been read yet. */
const waitingIds = (run: Run) => run.order.filter((id) => {
  const entry = run.entries.get(id);
  // a song kept from an earlier visit waits for its file before its turn can come
  return run.items.get(id)?.state === 'waiting' && Boolean(entry?.file) && !entry?.queued;
});

/** Cloud storage ran out: this song did not fit, and with the list kept the rest wait for room
 * rather than each being refused in turn. */
function noRoom(run: Run, id: number): void {
  settle(run, id, { state: 'failed', why: 'room', detail: NO_ROOM });
  if (keepsGoing()) halt(run, 'room', NO_ROOM_REST);
}

/** Put a song that has been read and asked about in line. It says "waiting" until a lane is free. */
function queue(run: Run, id: number): void {
  const entry = run.entries.get(id);
  if (!entry) return;
  entry.queued = true;
  entry.stop = undefined;
  // stopped while it was being asked about: it keeps its upload for a later Carry on
  if (run.items.get(id)?.state === 'checking') patch(run, id, { state: 'waiting' });
  run.ready.push(id);
}

// --- asking the cloud library about a few songs --------------------------------------------------

type Spec = { name: string; size: number; content_type?: string; sha256: string; title?: string; artist?: string };

async function askMember(run: Run, wanted: Attestation, signal: AbortSignal): Promise<boolean> {
  const answer = new Promise<boolean>((resolve) => {
    const stopped = () => resolve(false);
    signal.addEventListener('abort', stopped, { once: true });
    // one answer only: the dialog closes after a yes, and that close is not a no
    run.answer = (yes) => { run.answer = null; signal.removeEventListener('abort', stopped); resolve(yes); };
  });
  publish(run, { ask: wanted });
  announce('Uploads need a look: confirm the upload rights to carry on.');
  const yes = await answer;
  run.answer = null;
  publish(run, { ask: null });
  return yes;
}

/** Plan some songs in one request. An organisation is asked for its upload statement once for the
 * run, then every plan names that confirmed batch. */
async function planGroup(run: Run, specs: Spec[], signal: AbortSignal): Promise<{ uploads: UploadEntry[] }> {
  const deps = run.deps!;
  const body = JSON.stringify({ files: specs, ...(deps.venueId ? { venue_id: deps.venueId } : {}) });
  const ask = () => deps.api<{ uploads: UploadEntry[] }>('/uploads/plan', { method: 'POST', body, ...(run.batchId ? { headers: { 'X-Upload-Batch': run.batchId } } : {}) }, deps.workspaceId);
  try {
    return await ask();
  } catch (problem) {
    const wanted = attestationOf(problem);
    if (!wanted) throw problem;
    if (!(await askMember(run, wanted, signal))) throw new Declined();
    // every song this run has still to ask about is in the batch the member confirms
    const count = Math.max(specs.length, specs.length + waitingIds(run).length);
    const batch = await deps.api<{ batch_id: string }>('/business/uploads/attestation', { method: 'POST', body: JSON.stringify({ file_count: count, statement_version: wanted.version, attested: true }) }, deps.workspaceId);
    run.batchId = batch.batch_id;
    return ask();
  }
}

/** Sessions the device upload queue (cloudUploadQueue.ts) is sending into: never taken over here. */
function queueSessions(run: Run): Set<string> {
  if (uploadSnapshot().workspaceId !== run.deps?.workspaceId) return new Set();
  return new Set(uploadRows().map((row) => row.sessionId).filter((id): id is string => Boolean(id)));
}

function makeReady(run: Run, id: number, session: UploadSession, resumed: boolean, songMeta?: SongCandidate): void {
  const entry = run.entries.get(id);
  if (!entry) return;
  entry.session = session;
  run.claimed.add(session.id);
  if (songMeta && !isPlaceholderArtist(songMeta.artist)) run.claimedSongs.push(songMeta);
  patch(run, id, { resumed });
  queue(run, id);
}

async function takePlanned(
  run: Run,
  id: number,
  planned: UploadEntry,
  batchSessionIds: ReadonlySet<string>,
  songMeta?: SongCandidate,
): Promise<void> {
  const deps = run.deps!;
  const entry = run.entries.get(id);
  if (!entry) { if (planned.session) letGo(run, planned.session.id); return; }
  if (planned.refused) {
    if (planned.refusal_code === 'quota') noRoom(run, id);
    // a refusal at the plan with no code of its own is about the file's size (storage/uploads.py)
    else settle(run, id, { state: 'skipped', detail: planned.refused, code: planned.refusal_code ?? ((run.items.get(id)?.size ?? 0) > 0 ? 'file_too_large' : 'empty_file') });
    return;
  }
  const session = planned.session;
  if (!session) { settle(run, id, { state: 'failed', why: 'other', detail: NOT_STARTED }); return; }
  if (planned.same_as) {
    letGo(run, session.id);
    if (planned.same_song || batchSessionIds.has(planned.same_as) || run.claimed.has(planned.same_as)) {
      settle(run, id, { state: 'already', held: false, detail: SAME_IN_LIST });
      return;
    }
    // an upload of the same bytes from before this run, which the list did not know: carry it on
    const earlier = await deps.api<UploadStatus>(`/uploads/${encodeURIComponent(planned.same_as)}`, {}, deps.workspaceId);
    if (earlier.upload.status === 'accepted') { settle(run, id, { state: 'already', held: false, detail: undefined }); return; }
    makeReady(run, id, { ...session, id: planned.same_as, status: earlier.upload.status }, true, songMeta);
    return;
  }
  if (planned.duplicate_of && !entry.keepCopy && run.snapshot.duplicates !== 'keep') {
    // set aside with nothing held for it; "keep copies" asks about it afresh
    letGo(run, session.id);
    const first = run.snapshot.duplicates === 'undecided' && run.snapshot.tally.held === 0;
    settle(run, id, { state: 'already', held: run.snapshot.duplicates === 'undecided', detail: undefined });
    if (first) announce('Some of these songs are already in your library. Choose to skip them or keep copies.');
    return;
  }
  makeReady(run, id, session, false, songMeta);
}

/** Read the next few waiting songs and ask about them together. Every song it takes leaves
 * "waiting" (or the run is halted), so the run always moves on. */
async function prepare(run: Run, signal: AbortSignal): Promise<void> {
  const group = waitingIds(run).slice(0, UPLOAD_TUNING.planGroup);
  if (!group.length) return;
  const fresh: { id: number; spec: Spec; songMeta?: SongCandidate }[] = [];
  const taken = queueSessions(run);
  for (const id of group) {
    const entry = run.entries.get(id);
    if (!entry || signal.aborted) continue;
    // stopped earlier with its upload still open: straight back in line
    if (entry.session) { run.claimed.add(entry.session.id); queue(run, id); continue; }
    entry.stop = new AbortController();
    const stopOne = () => entry.stop?.abort();
    signal.addEventListener('abort', stopOne);
    const file = entry.file!;
    patch(run, id, { state: 'checking', detail: undefined, why: undefined });
    try {
      entry.sha ??= await UPLOAD_TUNING.hash(file, entry.stop.signal);
    } catch (problem) {
      if (!entry.stop.signal.aborted && !isAbort(problem)) settle(run, id, { state: 'failed', why: 'file', detail: NOT_READABLE });
      continue;
    } finally {
      signal.removeEventListener('abort', stopOne);
    }
    if (entry.stop.signal.aborted) continue;
    // Cache any embedded cover picture locally on idle (ADR-0478, library.art_embedded)
    captureArt(file, entry.sha);
    // Fall back to filename parsing when embedded audio tags cannot be read.
    const tags = await readFileTags(file).catch(() => null);
    const named = displayNames(tags ?? {}, file.name);
    const hasArtist = !isPlaceholderArtist(named.artist);
    const songMeta: SongCandidate | undefined = hasArtist
      ? { title: named.title, artist: named.artist, fileName: file.name, size: file.size }
      : undefined;
    // Cross-batch deduplication within the same run: skip if an equal-or-better copy was already claimed,
    // while allowing a clean recording through when an earlier batch only claimed a (Mixed) copy.
    if (songMeta && !entry.keepCopy) {
      const prior = run.claimedSongs.find((c) => sameSong(c, songMeta));
      if (prior && betterUploadCandidate(prior, songMeta) <= 0) {
        settle(run, id, { state: 'already', held: false, detail: SAME_IN_LIST });
        continue;
      }
    }
    const open = run.pending.filter((session) => !run.claimed.has(session.id) && !taken.has(session.id));
    const earlier = entry.keepCopy ? null : resumableFor(open, { size: file.size, sha256: entry.sha });
    if (earlier) makeReady(run, id, earlier, true, songMeta);
    else fresh.push({
      id,
      songMeta,
      spec: {
        name: file.name,
        size: file.size,
        ...(file.type ? { content_type: file.type } : {}),
        sha256: entry.sha,
        ...(songMeta ? { title: songMeta.title, artist: songMeta.artist } : {}),
      },
    });
  }
  // the member stopped the run while these were read: back to waiting, nothing asked
  const backToWaiting = () => { for (const { id } of fresh) if (run.items.get(id)?.state === 'checking') patch(run, id, { state: 'waiting' }); };
  if (signal.aborted) { backToWaiting(); return; }
  const live = fresh.filter(({ id }) => run.items.get(id)?.state === 'checking');
  if (!live.length) return;
  for (let attempt = 1; ; attempt += 1) {
    try {
      const planned = await planGroup(run, live.map((one) => one.spec), signal);
      const batchSessionIds = new Set(
        planned.uploads.map((one) => one.session?.id).filter((sid): sid is string => Boolean(sid)),
      );
      for (const one of planned.uploads) {
        const mine = live[one.index];
        if (!mine) { if (one.session) letGo(run, one.session.id); continue; }
        try {
          await takePlanned(run, mine.id, one, batchSessionIds, mine.songMeta);
        } catch (problem) {
          settle(run, mine.id, { state: 'failed', why: 'other', detail: problem instanceof CloudError ? plainMessage(problem) : NOT_STARTED });
        }
      }
      // a song the answer did not mention is never left "checking"
      for (const { id } of live) if (run.items.get(id)?.state === 'checking') settle(run, id, { state: 'failed', why: 'other', detail: NOT_STARTED });
      return;
    } catch (problem) {
      const asked = rightsAsked(problem);
      if (asked) { backToWaiting(); publish(run, { rights: asked }); halt(run, 'rights', RIGHTS_FIRST); return; }
      if (problem instanceof Declined) { backToWaiting(); halt(run, signal.aborted ? 'member' : 'declined', signal.aborted ? null : DECLINED); return; }
      const verdict = judge(problem);
      if (verdict.kind === 'halt') { backToWaiting(); halt(run, verdict.why, verdict.words); return; }
      if (verdict.kind === 'fail' && verdict.why === 'room' && keepsGoing()) {
        // no room for any of them: the first says so, the rest wait in line for room
        const [first, ...rest] = live;
        for (const { id } of rest) if (run.items.get(id)?.state === 'checking') patch(run, id, { state: 'waiting' });
        noRoom(run, first.id);
        return;
      }
      if (verdict.kind === 'fail' || verdict.kind === 'gone') {
        const words = verdict.kind === 'fail' ? verdict.words : NOT_STARTED;
        for (const { id } of live) settle(run, id, { state: 'failed', why: verdict.kind === 'fail' ? verdict.why : 'other', detail: words });
        return;
      }
      run.hadError = true;
      // the service itself is not answering: wait for it, however long, without spending a go
      if (await serviceDown()) {
        await waitToRetry(run, attempt, signal);
        if (signal.aborted) { backToWaiting(); return; }
        attempt -= 1;
        continue;
      }
      if (attempt >= UPLOAD_TUNING.tries) { backToWaiting(); halt(run, 'service', SERVICE_DOWN); return; }
      await waitToRetry(run, attempt, signal);
      if (signal.aborted) { backToWaiting(); return; }
    }
  }
}

// --- sending one song ----------------------------------------------------------------------------

function noteRate(run: Run): void {
  const now = UPLOAD_TUNING.now();
  if (!run.rateAt) { run.rateAt = now; run.rateMoved = run.moved; return; }
  const elapsed = now - run.rateAt;
  if (elapsed < 1_000) return;
  const instant = ((run.moved - run.rateMoved) / elapsed) * 1000;
  run.rateAt = now;
  run.rateMoved = run.moved;
  run.samples += 1;
  run.rough = run.rough === null ? instant : run.rough * 0.7 + instant * 0.3;
  // said only once a few seconds agree, so the first second's burst never promises anything
  if (run.samples >= 3) run.snapshot = { ...run.snapshot, rate: run.rough };
}

async function sendOne(run: Run, id: number, signal: AbortSignal): Promise<void> {
  const deps = run.deps!;
  const entry = run.entries.get(id);
  const session = entry?.session;
  const file = entry?.file;
  if (!entry || !session || !file) return;
  let busy = 0;
  entry.stop = new AbortController();
  const stop = entry.stop;
  const stopOne = () => stop.abort();
  signal.addEventListener('abort', stopOne);
  try {
    for (;;) {
      entry.base = 0;
      let last = 0;
      const onBytes = (sent: number) => {
        if (sent > last) {
          run.movedAt = Date.now();
          // moving again: the time left comes back once it is steady (uploadAway.ts took it away)
          if (run.snapshot.stalled) run.snapshot = { ...run.snapshot, stalled: false };
        }
        run.moved += Math.max(0, sent - last);
        last = sent;
        noteRate(run);
        patch(run, id, { sent: Math.min(file.size, entry.base + sent) }, true);
      };
      patch(run, id, { state: 'uploading', detail: undefined, why: undefined });
      try {
        const done = await sendParts(deps.api, deps.workspaceId, file, session, (landed, total, resumedFrom) => {
          entry.base = Math.min(file.size, resumedFrom * session.part_size);
          if (landed === resumedFrom) patch(run, id, { sent: entry.base, resumed: resumedFrom > 0 || run.items.get(id)?.resumed === true }, true);
          // a piece that landed means the trouble passed: a long song on a line that drops now
          // and then (a phone switching apps, a train) is not refused for drops it got past
          else if (keepsGoing()) entry.tries = 0;
          if (landed >= total && run.items.get(id)?.state === 'uploading') patch(run, id, { state: 'finishing', sent: file.size });
        }, progressFetch(UPLOAD_TUNING.put, onBytes), { inFlight: () => (run.hadError ? 1 : UPLOAD_TUNING.piecesAtOnce), signal: stop.signal });
        if (isChecking(done)) {
          // every byte is sent and a worker checks it; this lane takes the next song meanwhile,
          // and the upload stays this song's (kept on this device) until the answer comes
          settle(run, id, { state: 'verifying', sent: file.size });
          watchCheck(run, id, session.id);
          return;
        }
        run.claimed.delete(session.id);
        entry.session = undefined;
        finished(run, id, done);
        return;
      } catch (problem) {
        // stopped by the member, or the whole run stopped: what was sent stays sent
        if (stop.signal.aborted) {
          if (!entry.removed && run.items.get(id)?.state !== 'stopped') patch(run, id, { state: 'stopped', detail: undefined });
          return;
        }
        const verdict = judge(problem);
        if (verdict.kind === 'halt') { patch(run, id, { state: 'stopped' }); halt(run, verdict.why, verdict.words); return; }
        if (verdict.kind === 'fail' && verdict.why === 'room') {
          // no room to keep it: tried again (its upload kept) once there is room, and with the list
          // kept the rest wait for that too
          noRoom(run, id);
          return;
        }
        if (verdict.kind === 'fail') {
          // the refused upload is let go at once, so the Cloud storage held for it is free whether
          // the member tries again (a fresh upload of the song) or dismisses it
          letGo(run, session.id);
          entry.session = undefined;
          settle(run, id, { state: 'failed', why: verdict.why, detail: verdict.words });
          return;
        }
        if (verdict.kind === 'gone') {
          // its upload lapsed or was cleared: ask about the song afresh, once
          run.claimed.delete(session.id);
          entry.session = undefined;
          if (entry.askedAgain) settle(run, id, { state: 'failed', why: 'other', detail: NOT_FINISHED });
          else { entry.askedAgain = true; patch(run, id, { state: 'waiting', sent: 0, resumed: false }); }
          return;
        }
        run.hadError = true;
        // the service is not answering (a restart), or a check is busy: neither is this song's
        // trouble, so neither spends one of its goes
        const down = await serviceDown();
        const checkBusy = !down && keepsGoing() && classify(problem) === 'busy' && busy < UPLOAD_TUNING.busyWaits;
        if (checkBusy) busy += 1;
        if (!down && !checkBusy) entry.tries += 1;
        if (entry.tries >= UPLOAD_TUNING.tries) { settle(run, id, { state: 'failed', why: 'connection', detail: CONNECTION_LOST }); return; }
        await waitToRetry(run, Math.max(1, checkBusy ? busy : entry.tries), stop.signal);
        if (stop.signal.aborted) {
          if (!entry.removed && run.items.get(id)?.state !== 'stopped') patch(run, id, { state: 'stopped', detail: undefined });
          return;
        }
      }
    }
  } finally {
    signal.removeEventListener('abort', stopOne);
    if (entry.stop === stop) entry.stop = undefined;
  }
}

/** A song's answer from the cloud library: added, refused (with the reason), or not finished. */
function finished(run: Run, id: number, done: UploadDone): void {
  const item = run.items.get(id);
  const size = item?.size ?? 0;
  const entry = run.entries.get(id);
  if (done.status === 'accepted') { settle(run, id, { state: 'added', sent: size, ...(done.asset_id ? { asset: done.asset_id } : {}) }); accepted(run); }
  // refused at the last step for room (a hold that lapsed and no longer fits): the room card
  else if (done.status === 'rejected' && done.rejection_code === 'quota') noRoom(run, id);
  // the upload ended without becoming a song (it ran out of time, or its bytes were lost): its
  // session is over, so the song is asked about afresh once, by itself, rather than failing
  else if ((done.status === 'expired' || done.status === 'aborted') && entry && !entry.askedAgain) {
    entry.askedAgain = true;
    patch(run, id, { state: 'waiting', sent: 0, resumed: false, detail: undefined, why: undefined });
    if (run.snapshot.running) wake(run);
  } else if (done.status === 'expired') settle(run, id, { state: 'failed', why: 'other', detail: RAN_OUT_OF_TIME });
  // a check that could not finish is worth another go: a fresh upload of the song
  else if (done.status === 'rejected' && done.rejection_code === 'upload_check_failed') settle(run, id, { state: 'failed', why: 'other', detail: done.error || CHECK_FAILED });
  else if (done.status === 'rejected') settle(run, id, { state: 'skipped', detail: done.error || NOT_AUDIO, ...(done.rejection_code ? { code: done.rejection_code } : {}) });
  else settle(run, id, { state: 'failed', why: 'other', detail: done.error || NOT_FINISHED });
}

/** Wait, without holding a lane, for the check of a song whose bytes are all sent. */
function watchCheck(run: Run, id: number, sessionId: string): void {
  const deps = run.deps;
  if (!deps || run.checks.has(id)) return;
  const waiting = waitForCheck(deps.api, deps.workspaceId, sessionId).then((done) => {
    run.claimed.delete(sessionId);
    const entry = run.entries.get(id);
    if (entry?.session?.id === sessionId) entry.session = undefined;
    // taken out of the list meanwhile: nothing to say
    if (run.items.get(id)?.state === 'verifying') finished(run, id, done);
  }).finally(() => { run.checks.delete(id); });
  run.checks.set(id, waiting);
}

/** Every check still going has answered, or the run was stopped. */
async function checksAnswered(run: Run, signal: AbortSignal): Promise<void> {
  const stopped = new Promise<void>((resolve) => {
    if (signal.aborted) resolve();
    else signal.addEventListener('abort', () => resolve(), { once: true });
  });
  while (run.checks.size && !signal.aborted) await Promise.race([Promise.all([...run.checks.values()]), stopped]);
}

// --- the run -------------------------------------------------------------------------------------

function topUp(run: Run, signal: AbortSignal): void {
  if (run.preparing || signal.aborted || run.ready.length >= UPLOAD_TUNING.filesAtOnce || !waitingIds(run).length) return;
  // prepare settles each song's own failure; a throw ends only this round, and the next topUp reads again
  run.preparing = prepare(run, signal).catch(() => undefined).finally(() => { run.preparing = null; });
}

async function nextReady(run: Run, signal: AbortSignal): Promise<number | null> {
  for (;;) {
    if (signal.aborted) return null;
    const id = run.ready.shift();
    if (id !== undefined) {
      const entry = run.entries.get(id);
      if (entry) entry.queued = false;
      // taken out or stopped while it waited its turn
      const mine = Boolean(entry) && run.items.get(id)?.state === 'waiting';
      // it is on its way before more songs are read, so it is never put in line a second time
      if (mine) patch(run, id, { state: 'uploading', detail: undefined, why: undefined });
      topUp(run, signal);
      if (mine) return id;
      continue;
    }
    topUp(run, signal);
    if (!run.preparing) return null;
    await run.preparing;
  }
}

async function worker(run: Run, signal: AbortSignal): Promise<void> {
  for (;;) {
    const id = await nextReady(run, signal);
    if (id === null) return;
    await sendOne(run, id, signal);
  }
}

/** Bring the number of songs moving up to the limit. Called when a run starts and when songs are
 * added to one that is going, so a late song never waits behind a single lane. */
export function wake(run: Run): void {
  const signal = run.stopAll?.signal;
  if (!signal || signal.aborted || !run.deps) return;
  while (run.active < Math.max(1, UPLOAD_TUNING.filesAtOnce)) {
    run.active += 1;
    // sendOne settles each song's own failure; a throw ends only this lane, and the run ends with the last one
    void worker(run, signal).catch(() => undefined).finally(() => {
      run.active -= 1;
      if (run.active === 0) run.idle?.();
    });
  }
}

/** Run until nothing is left to do or the run is stopped. The caller holds `run.stopAll`. */
export async function drive(run: Run): Promise<void> {
  const deps = run.deps;
  const signal = run.stopAll?.signal;
  if (!deps || !signal) return;
  run.ready = [];
  run.claimedSongs = [];
  run.hadError = false;
  run.moved = 0;
  run.rateAt = 0;
  run.samples = 0;
  run.rough = null;
  announce(`Uploading ${songs(run.snapshot.tally.toGo)}.`);
  run.pending = await unfinishedUploads(deps.api, deps.workspaceId).catch(() => [] as UploadSession[]);
  if (!signal.aborted) {
    await new Promise<void>((resolve) => {
      run.idle = resolve;
      wake(run);
    });
  }
  run.idle = null;
  await run.preparing;
  // songs sent and being checked: the run is over when each has its answer
  await checksAnswered(run, signal);
  // songs in line when the run stopped wait again, their uploads kept for next time
  for (const entry of run.entries.values()) entry.queued = false;
  for (const [id, item] of run.items) if (item.state === 'checking') patch(run, id, { state: 'waiting' });
  run.ready = [];
}

/** Said once when a run ends. */
export function sayEnd(run: Run): void {
  announce(endWords(run.snapshot));
}
