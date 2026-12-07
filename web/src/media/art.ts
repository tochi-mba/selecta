import { flagOn } from '../flags';
import { hasArt, putArt } from './artStore';
import { breathe } from './breathe';
import { artSupported, makeArt, type ArtRequest, type ArtResponse, type MadeArt } from './artWorker';
import { readFilePicture, type FilePicture } from './tags';

// Covers from the person's own files in Cloud (ADR-0478, FL-0478-01, flag `library.art_embedded`).
//
// The import hands each file it has just hashed to `captureArt` and moves on: it never waits for
// a cover and a cover can never fail it. One file at a time, when the page is idle, the picture
// is read from the file's tag region (`readFilePicture`), downscaled in a worker to two sizes with
// a palette hue, and kept on this device (`artStore.ts`). The picture is never uploaded.

export type { ArtSize, MadeArt } from './artWorker';

/** Files waiting for their cover. A File is a pointer to the disk, not its bytes, so a long
 * queue costs little; past this the rest of a very large import simply has no cover yet. */
const MAX_QUEUE = 20_000;
/** How long one picture may take in the worker before it is given up. */
const WORKER_TIMEOUT_MS = 20_000;
/** An idle worker is let go after this, so its memory is freed between imports. */
const WORKER_IDLE_MS = 30_000;

type Job = { file: File; sha: string };
const queue: Job[] = [];
const queued = new Set<string>();
let running = false;
/** How long the import must be quiet before covers start. */
const QUIET_MS = 4_000;
let quietTimer: ReturnType<typeof setTimeout> | undefined;

/** Queue a file's own picture to become its cover, keyed by the content hash the import just
 * computed. Returns at once; does nothing while the flag is off or where the browser cannot
 * decode pictures off the page. Never throws. */
export function captureArt(file: File, sha: string): void {
  try {
    if (!flagOn('library.art_embedded') || !artSupported()) return;
    if (queued.has(sha) || queue.length >= MAX_QUEUE) return;
    queued.add(sha);
    queue.push({ file, sha });
    // Covers wait for the import to go quiet. Reading pictures while hundreds of files are still
    // being hashed and registered competed with the import for the page, so the queue only starts
    // once no new file has arrived for a few seconds; a large import gets its covers at the end.
    // cloud.connect_covers: someone is watching the import, so now and then one cover is made at once
    if (arrivalListeners.size && !previewing && Date.now() - lastPreviewAt >= PREVIEW_GAP_MS) void preview({ file, sha });
    if (quietTimer !== undefined) clearTimeout(quietTimer);
    quietTimer = setTimeout(() => {
      quietTimer = undefined;
      if (!running) void drain();
    }, QUIET_MS);
  } catch {
    // a cover is never worth an import
  }
}

// ---------- covers arriving while someone watches (cloud.connect_covers, T-20261125-c52a) ----------
// Onboarding's check step shows real covers pouring in as files are checked. The queue above still
// waits for a quiet import, so this takes one file's picture at a time, at most one every
// PREVIEW_GAP_MS and only while a page is watching: a light trickle beside the import, never a
// second queue. A file with no picture simply shows nothing; nothing is drawn in its place.

/** The least time between two covers made while the import runs. */
export const PREVIEW_GAP_MS = 1_200;
/** How many arrived covers are remembered for a page that starts watching. */
export const ARRIVED_KEPT = 8;
let previewing = false;
let lastPreviewAt = 0;
const arrived: string[] = [];
const arrivalListeners = new Set<(shas: readonly string[]) => void>();

/** Told the latest covers made while files are checked (content hashes, newest last). Returns a
 * way to stop; while nobody listens no cover is made early. */
export function watchArrivingCovers(listener: (shas: readonly string[]) => void): () => void {
  arrivalListeners.add(listener);
  listener(arrived.slice());
  return () => { arrivalListeners.delete(listener); };
}

async function preview(job: Job): Promise<void> {
  previewing = true;
  lastPreviewAt = Date.now();
  try {
    if (!flagOn('cloud.connect_covers')) return;
    if (!(await hasArt(job.sha))) {
      const picture = await readFilePicture(job.file);
      const art = picture ? await makeArtOffPage(picture) : null;
      if (!art || !(await putArt(job.sha, art))) return;
    }
    if (arrived.includes(job.sha)) return;
    arrived.push(job.sha);
    if (arrived.length > ARRIVED_KEPT) arrived.splice(0, arrived.length - ARRIVED_KEPT);
    for (const listener of arrivalListeners) {
      try { listener(arrived.slice()); } catch { /* one watcher never stops the others */ }
    }
  } catch {
    // no cover is fine: the import never waits on one
  } finally {
    previewing = false;
  }
}

/** Tests only: forget what arrived. */
export function resetArrivingCoversForTests(): void {
  arrived.length = 0;
  arrivalListeners.clear();
  previewing = false;
  lastPreviewAt = 0;
}

function idle(): Promise<void> {
  // A hidden tab has no idle periods, so each cover waited out the timeout, itself held back to
  // once a minute after a few minutes away. Nobody is using a hidden page, so it simply takes turns.
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return breathe();
  return new Promise((resolve) => {
    const scope = globalThis as { requestIdleCallback?: (run: () => void, options?: { timeout: number }) => number };
    if (typeof scope.requestIdleCallback === 'function') scope.requestIdleCallback(() => resolve(), { timeout: 2_000 });
    else setTimeout(resolve, 50);
  });
}

async function drain(): Promise<void> {
  running = true;
  try {
    for (let job = queue.shift(); job; job = queue.shift()) {
      await idle();
      try {
        await captureOne(job);
      } catch {
        // an unreadable picture is no cover, and the next file carries on
      } finally {
        queued.delete(job.sha);
      }
    }
  } finally {
    running = false;
    scheduleWorkerRelease();
  }
}

async function captureOne({ file, sha }: Job): Promise<void> {
  if (!flagOn('library.art_embedded') || (await hasArt(sha))) return;
  const picture = await readFilePicture(file);
  if (!picture) return;
  const art = await makeArtOffPage(picture);
  if (art) await putArt(sha, art);
}

// ---------- the worker ----------

let worker: Worker | null = null;
/** No worker can be made here at all: covers are made on the page, at idle, as before. */
let workerBroken = false;
/** Workers that failed or hung in a row. One timeout is easy on a busy laptop, so a new worker is
 * made each time; after this many the covers are skipped for the visit rather than drawn on the
 * page, where decoding and scaling would hold the page on the machine that was already struggling. */
let workerFailures = 0;
export const WORKER_FAILURE_LIMIT = 3;
let releaseTimer: ReturnType<typeof setTimeout> | undefined;
let nextId = 1;

function scheduleWorkerRelease(): void {
  if (releaseTimer !== undefined) clearTimeout(releaseTimer);
  releaseTimer = setTimeout(() => {
    releaseTimer = undefined;
    if (running) return;
    worker?.terminate();
    worker = null;
  }, WORKER_IDLE_MS);
}

function spawn(): Worker | null {
  if (worker || workerBroken) return worker;
  try {
    if (typeof Worker !== 'function') throw new Error('no workers');
    worker = new Worker(new URL('./artWorker.ts', import.meta.url), { type: 'module' });
  } catch {
    workerBroken = true;
    worker = null;
  }
  return worker;
}

function inWorker(target: Worker, picture: FilePicture): Promise<MadeArt | null> {
  const id = nextId;
  nextId += 1;
  // a copy the worker can own outright: the picture's own buffer goes over without a second copy
  const bytes = picture.bytes.byteOffset === 0 && picture.bytes.byteLength === picture.bytes.buffer.byteLength
    ? picture.bytes.buffer as ArrayBuffer
    : picture.bytes.slice().buffer as ArrayBuffer;
  const request: ArtRequest = { id, mime: picture.mime, bytes };
  return new Promise((resolve, reject) => {
    const done = () => {
      clearTimeout(timer);
      target.removeEventListener('message', onMessage);
      target.removeEventListener('error', onError);
    };
    const onMessage = (event: MessageEvent<ArtResponse>) => {
      if (!event.data || event.data.id !== id) return;
      done();
      const art = event.data.art;
      resolve(art && art.small instanceof Blob && art.large instanceof Blob ? art : null);
    };
    const onError = () => {
      done();
      reject(new Error('The cover worker failed.'));
    };
    const timer = setTimeout(() => {
      done();
      reject(new Error('The cover took too long.'));
    }, WORKER_TIMEOUT_MS);
    target.addEventListener('message', onMessage);
    target.addEventListener('error', onError);
    try {
      target.postMessage(request, [bytes]);
    } catch (error) {
      done();
      reject(error);
    }
  });
}

/** In the worker where there is one; otherwise on the page, at idle, one at a time. */
export async function makeArtOffPage(picture: FilePicture): Promise<MadeArt | null> {
  if (workerFailures >= WORKER_FAILURE_LIMIT) return null;
  const target = spawn();
  if (target) {
    try {
      const art = await inWorker(target, picture);
      workerFailures = 0;
      return art;
    } catch {
      // a worker that failed or hung is let go and the next picture gets a new one; this one's
      // bytes were handed over, so it simply has no cover until the next import
      target.terminate();
      if (worker === target) worker = null;
      workerFailures += 1;
      return null;
    }
  }
  return makeArt(picture.bytes, picture.mime);
}

/** For tests: forget the worker and its failures. */
export function resetArtWorker(): void {
  worker?.terminate();
  worker = null;
  workerBroken = false;
  workerFailures = 0;
}
