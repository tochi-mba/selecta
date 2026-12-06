import { navigate } from '../../router';
import { showTitle } from '../backgroundImport';
import { endWords } from './uploadPageWords';
import { everyRun, publish, subscribeRuns, type Run } from './uploadRunState';

// What a member away from the tab sees of an upload (`cloud.upload_keeps_going`).
//
// - The tab's title and its icon carry the progress while the tab is hidden: "37% uploaded", a
//   ring that fills, a tick when it is done, a mark when it needs the member. Both go back to the
//   page's own the moment the member looks.
// - A long upload that ends, or stops for the member, while the tab is hidden sends one system
//   notification, only where the member allowed SelectaDJ's notifications. The page offers that
//   with a press (UploadBatch.tsx); nothing here ever asks.
// - Bytes that stop moving while the run goes on (every song waiting for a check, say) take the
//   time left away rather than leave a stale figure counting.

/** A run that went on this long is worth a notification when it ends out of sight. */
export const LONG_RUN_MS = 60_000;
/** Bytes still for this long, with the run going: no time left is said. */
export const STALL_MS = 12_000;
const LOOK_EVERY_MS = 4_000;

const SUFFIX = ' · SelectaDJ';
const hidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';

// --- the tab's icon -------------------------------------------------------------------------------

const RING = 2 * Math.PI * 12;

/** A theme colour, read from the page's own tokens (styles/tokens.css), so the tab icon follows
 * light and dark and never paints a colour of its own (S4-0090-01). `currentColor` stands in where
 * no stylesheet has loaded, which an SVG favicon draws as black. */
function token(name: string): string {
  if (typeof document === 'undefined' || typeof getComputedStyle === 'undefined') return 'currentColor';
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || 'currentColor';
}

/** The tab's icon for an upload: a ring that fills with `share`, a tick, or a mark asking for a look. */
export function iconFor(look: { share: number } | 'done' | 'look'): string {
  const ACCENT = token('--accent');
  const INK = token('--bg');
  const TRACK = token('--line');
  const WARN = token('--warn');
  let body: string;
  if (look === 'done') {
    body = `<circle cx='16' cy='16' r='15' fill='${ACCENT}'/><path d='M9 16.5l4.5 4.5L23 11.5' fill='none' stroke='${INK}' stroke-width='3.6' stroke-linecap='round' stroke-linejoin='round'/>`;
  } else if (look === 'look') {
    body = `<circle cx='16' cy='16' r='15' fill='${WARN}'/><rect x='14.2' y='7.5' width='3.6' height='11' rx='1.8' fill='${INK}'/><circle cx='16' cy='23.2' r='2.1' fill='${INK}'/>`;
  } else {
    const filled = Math.max(0.04, Math.min(1, look.share)) * RING;
    body = `<circle cx='16' cy='16' r='15' fill='${INK}'/><circle cx='16' cy='16' r='12' fill='none' stroke='${TRACK}' stroke-width='5'/>`
      + `<circle cx='16' cy='16' r='12' fill='none' stroke='${ACCENT}' stroke-width='5' stroke-linecap='round' stroke-dasharray='${filled.toFixed(1)} ${RING.toFixed(1)}' transform='rotate(-90 16 16)'/>`
      + `<circle cx='16' cy='16' r='4' fill='${ACCENT}'/>`;
  }
  return `data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>${body}</svg>`)}`;
}

/** The page's own icons, by link, while ours is shown. */
const ownIcons = new Map<HTMLLinkElement, string>();

function showIcon(href: string | null): void {
  if (typeof document === 'undefined') return;
  if (href === null) {
    for (const [link, own] of ownIcons) link.href = own;
    ownIcons.clear();
    return;
  }
  const links = Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel~="icon"]'));
  for (const link of links) {
    if (!ownIcons.has(link)) ownIcons.set(link, link.getAttribute('href') ?? '');
    if (link.href !== href) link.href = href;
  }
}

// --- the notification ------------------------------------------------------------------------------

const NOTIFY_ASKED = 'selecta.upload.notify-asked';

/** Whether the page may offer notifications now: the browser has them, the member has not
 * answered the browser, and has not said no thanks here. */
export function mayOfferNotifications(): boolean {
  if (typeof Notification === 'undefined' || Notification.permission !== 'default') return false;
  try { return localStorage.getItem(NOTIFY_ASKED) === null; } catch { return true; }
}

/** The member pressed to be told (true) or said no thanks (false). Asking is the browser's prompt,
 * from that press. */
export async function answerNotifications(yes: boolean): Promise<void> {
  try { localStorage.setItem(NOTIFY_ASKED, yes ? 'asked' : 'no'); } catch { /* not kept: offered again next visit */ }
  if (!yes || typeof Notification === 'undefined') return;
  try { await Notification.requestPermission(); } catch { /* an older browser that wants a callback: no prompt, no notification */ }
}

const UPLOAD_PATH = '/upload';

/** The notification about `scope`'s uploads. A member's own opens Upload music when pressed: in
 * the page, or on a phone through the service worker, which reads `data.open` (cloud-sw.js). */
export function uploadNotice(body: string, scope: string): NotificationOptions & { data?: { open: string } } {
  return { body, tag: `selecta-upload-${scope}`, icon: '/icons/selecta-192.png', ...(scope.includes('/') ? {} : { data: { open: UPLOAD_PATH } }) };
}

function tell(body: string, scope: string): void {
  if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
  const options = uploadNotice(body, scope);
  const open = () => { window.focus(); if (options.data) navigate(options.data.open); };
  try {
    const shown = new Notification('SelectaDJ', options);
    shown.onclick = () => { open(); shown.close(); };
  } catch {
    // phones show notifications only through the service worker, where there is one
    void navigator.serviceWorker?.getRegistration?.()
      .then((registration) => registration?.showNotification('SelectaDJ', options))
      .catch(() => undefined); // a notification the system refuses is only a missing notification; the page says the same
  }
}

/** A notification pressed on a phone reaches the page through the service worker (cloud-sw.js),
 * which asks the tab to open the page it names: the page moves itself, so an upload going on in
 * it carries on, and says so, or the worker loads the page there instead (T-20261130-1405). */
export function openFromWorker(event: Pick<MessageEvent, 'data' | 'ports'>): void {
  const data = event.data as { type?: unknown; path?: unknown } | null;
  if (data?.type !== 'cloud-open' || typeof data.path !== 'string' || !/^\/(?![/\\])/.test(data.path)) return;
  // the worker has brought the tab forward already
  navigate(data.path);
  event.ports?.[0]?.postMessage('opened');
}

type WorkerMessages = { addEventListener(type: 'message', listener: (event: MessageEvent) => void): void; removeEventListener(type: 'message', listener: (event: MessageEvent) => void): void };
const workerMessages = (): WorkerMessages | null => (typeof navigator !== 'undefined' && navigator.serviceWorker ? navigator.serviceWorker : null);

// --- following every run -----------------------------------------------------------------------------

/** What each run was last seen doing, to notice the moment it ends or starts asking. */
const was = new Map<string, { running: boolean; asking: boolean }>();
let stopWatching: (() => void) | null = null;
let looker: number | null = null;

function percentOf(run: Run): number {
  const { tally } = run.snapshot;
  return tally.bytes ? Math.min(99, Math.floor((tally.doneBytes / tally.bytes) * 100)) : 0;
}

function needsLook(run: Run): boolean {
  const { snapshot } = run;
  return Boolean(snapshot.ask || snapshot.rights) || (!snapshot.running && (snapshot.tally.failed > 0 || snapshot.tally.held > 0 || snapshot.tally.toGo + snapshot.tally.stopped > 0));
}

function update(): void {
  const runs = everyRun().filter((run) => run.snapshot.tally.total > 0);
  // a still bar is looked for every few seconds while anything uploads; it never reads the server
  const anyGoing = runs.some((run) => run.snapshot.running);
  if (anyGoing && looker === null && typeof window !== 'undefined') looker = window.setInterval(lookForStalls, LOOK_EVERY_MS);
  if (!anyGoing && looker !== null) { window.clearInterval(looker); looker = null; }
  for (const run of runs) {
    const before = was.get(run.scope) ?? { running: false, asking: false };
    const asking = Boolean(run.snapshot.ask);
    const ranLong = run.startedAt > 0 && Date.now() - run.startedAt >= LONG_RUN_MS;
    // a run moved to another tab is not over: that tab carries it on
    if (hidden() && ranLong && run.snapshot.halt !== 'moved') {
      if (before.running && !run.snapshot.running) tell([endWords(run.snapshot), run.snapshot.problem ?? ''].filter(Boolean).join(' '), run.scope);
      else if (!before.asking && asking) tell('Uploads need you: confirm the upload rights to carry on.', run.scope);
    }
    was.set(run.scope, { running: run.snapshot.running, asking });
  }
  if (!hidden()) { showTitle(null); showIcon(null); return; }
  const going = runs.find((run) => run.snapshot.running);
  const ended = runs.find((run) => !run.snapshot.running && run.snapshot.unseen);
  if (going && (going.snapshot.ask || going.snapshot.rights)) { showTitle(`Uploads need you${SUFFIX}`); showIcon(iconFor('look')); }
  else if (going && going.snapshot.offline) { showTitle(`Waiting to upload${SUFFIX}`); showIcon(iconFor({ share: percentOf(going) / 100 })); }
  else if (going) { showTitle(`${percentOf(going)}% uploaded${SUFFIX}`); showIcon(iconFor({ share: percentOf(going) / 100 })); }
  else if (ended && needsLook(ended)) { showTitle(`Uploads need a look${SUFFIX}`); showIcon(iconFor('look')); }
  else if (ended) { showTitle(`Uploads finished${SUFFIX}`); showIcon(iconFor('done')); }
  else { showTitle(null); showIcon(null); }
}

/** Bytes that stopped moving: no time left until they move again. */
function lookForStalls(): void {
  const now = Date.now();
  for (const run of everyRun()) {
    const { snapshot } = run;
    if (!snapshot.running || snapshot.offline || snapshot.stalled) continue;
    if (run.movedAt > 0 && now - run.movedAt >= STALL_MS) {
      run.samples = 0;
      run.rough = null;
      run.rateAt = 0;
      publish(run, { rate: null, stalled: true });
    }
  }
}

/** Follow the runs for a member away from the tab; idempotent. Returns the stop. */
export function watchAway(): () => void {
  if (stopWatching || typeof document === 'undefined') return stopWatching ?? (() => undefined);
  const unhear = subscribeRuns(update);
  document.addEventListener('visibilitychange', update);
  workerMessages()?.addEventListener('message', openFromWorker);
  update();
  stopWatching = () => {
    unhear();
    document.removeEventListener('visibilitychange', update);
    workerMessages()?.removeEventListener('message', openFromWorker);
    if (looker !== null) window.clearInterval(looker);
    looker = null;
    stopWatching = null;
    showTitle(null);
    showIcon(null);
  };
  return stopWatching;
}

/** The member has looked: the title and icon are the page's own again. */
export function seenAway(): void {
  if (!hidden()) { showTitle(null); showIcon(null); }
}

/** Sign-out: nothing more is followed or said. */
export function endAway(): void {
  stopWatching?.();
  was.clear();
}
