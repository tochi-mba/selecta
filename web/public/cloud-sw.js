// SelectaDJ Cloud's app-shell service worker (`cloud.offline_shell`).
//
// It keeps only the app shell: the page (index.html) and the built, hashed scripts and styles
// under /assets/ (all of them, from the build's list), plus the manifest and icons. A reload with no connection then opens SelectaDJ
// instead of the browser's error page. It never keeps an /api answer, an audio file or anything
// from another site: the library's own offline copy lives in the page's IndexedDB, and music
// stays in the member's own files.
//
// - The page is network first: a fresh copy whenever the network answers, the kept copy when it
//   does not (or takes longer than 6 seconds).
// - /assets/ files are named by their content hash, so a kept copy is always right: cache first.
// - The kiosk player (/kiosk, kiosk-sw.js), the Rooms pages (/r/..., /display) and the other
//   entries are left alone.
// - A notification SelectaDJ showed through this worker (a phone shows them no other way) brings a
//   SelectaDJ tab forward when pressed, or opens one, at the page the notification names: an
//   upload's opens Upload music (`cloud.upload_keeps_going`).
// The page registers this worker only in Cloud with the flag on, and unregisters it (and deletes
// its cache) when the flag is off.

const CACHE = 'selectadj-cloud-shell';
const PAGE = '/index.html';
const PAGE_TIMEOUT_MS = 6000;
/** The build's list of its own scripts and styles (shellFiles.vite.ts). */
const SHELL_FILES = '/shell-files.json';
/** Hashed files kept at most; the oldest go first, so old builds do not pile up. */
const MAX_FILES = 400;

self.addEventListener('install', (event) => {
  // the build's own files are kept from the start, so no page waits on a first online visit
  event.waitUntil(Promise.all([self.skipWaiting(), keep([])]));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

function leftAlone(url) {
  const path = url.pathname;
  return path.startsWith('/api/')
    || path === '/kiosk' || path.startsWith('/kiosk/') || path.startsWith('/kiosk.')
    || path.startsWith('/r/') || path === '/display' || path.startsWith('/display.') || path.startsWith('/display/')
    || path === '/guest.html' || path.endsWith('-sw.js')
    || path.endsWith('-harness.html');
}

function isShellFile(url) {
  const path = url.pathname;
  return path.startsWith('/assets/') || path.startsWith('/icons/') || path === '/manifest.webmanifest';
}

function looksLikePage(answer) {
  return answer.ok && answer.type === 'basic' && (answer.headers.get('content-type') || '').includes('text/html');
}

async function trim(cache) {
  const keys = (await cache.keys()).filter((request) => new URL(request.url).pathname.startsWith('/assets/'));
  for (const request of keys.slice(0, Math.max(0, keys.length - MAX_FILES))) await cache.delete(request);
}

async function page(request) {
  const cache = await caches.open(CACHE);
  const network = fetch(request).then(async (answer) => {
    if (looksLikePage(answer)) await cache.put(PAGE, answer.clone());
    return answer;
  });
  // a late failure after the kept copy was served is nobody's error
  network.catch(() => undefined);
  const timeout = new Promise((resolve) => setTimeout(() => resolve(null), PAGE_TIMEOUT_MS));
  try {
    const first = await Promise.race([network, timeout]);
    if (first) return first;
    const kept = await cache.match(PAGE);
    return kept || await network;
  } catch {
    const kept = await cache.match(PAGE);
    if (kept) return kept;
    throw new Error('offline and no kept page');
  }
}

async function shellFile(request) {
  const cache = await caches.open(CACHE);
  const url = new URL(request.url);
  const hashed = url.pathname.startsWith('/assets/');
  // ignoreVary: the server may answer with "Vary: Origin" (its CORS layer), and the page's module
  // scripts send an Origin header that a copy kept by the warm-up below never had; a shell file is
  // the same bytes whoever asked, so a kept copy is never missed for that
  const kept = await cache.match(request, { ignoreSearch: !hashed, ignoreVary: true });
  if (kept && hashed) return kept;
  try {
    const answer = await fetch(request);
    if (answer.ok && answer.type === 'basic') {
      await cache.put(request, answer.clone());
      if (hashed) await trim(cache);
    }
    return answer;
  } catch (problem) {
    if (kept) return kept;
    throw problem;
  }
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || leftAlone(url)) return;
  // audio and video (and any ranged read) are never kept
  if (request.destination === 'audio' || request.destination === 'video' || request.headers.has('range')) return;
  if (request.mode === 'navigate') {
    event.respondWith(page(request));
    return;
  }
  if (isShellFile(url)) event.respondWith(shellFile(request));
});

// The page tells the worker which shell files it already loaded before the worker was in
// charge, so the very first visit is enough for an offline reload. The worker then keeps every
// script and style the build lists in /shell-files.json (shellFiles.vite.ts), so a page never
// opened online still opens offline. Only same-origin shell files are accepted.
self.addEventListener('message', (event) => {
  const data = event.data || {};
  if (data.type === 'cloud-shell-warm' && Array.isArray(data.urls)) {
    event.waitUntil((async () => {
      const cache = await caches.open(CACHE);
      if (!(await cache.match(PAGE))) {
        try {
          const answer = await fetch(PAGE, { cache: 'no-cache' });
          if (looksLikePage(answer)) await cache.put(PAGE, answer);
        } catch {
          // offline right now: the next page load keeps it
        }
      }
      await keep(data.urls);
    })());
  }
  if (data.type === 'cloud-shell-forget') event.waitUntil(caches.delete(CACHE));
});

/** Keep these shell files and every one the build lists, skipping those already kept. Never
 * throws: a file that will not come is fetched again when a page asks for it. */
async function keep(urls) {
  const cache = await caches.open(CACHE);
  let listed = [];
  try {
    const answer = await fetch(SHELL_FILES, { cache: 'no-cache' });
    if (answer.ok) listed = (await answer.json()).files || [];
  } catch {
    // offline or an older build with no list: the files the page loaded are still kept
  }
  for (const raw of [...urls, ...listed].slice(0, MAX_FILES)) {
    try {
      const url = new URL(String(raw), self.location.origin);
      if (url.origin !== self.location.origin || !isShellFile(url) || leftAlone(url)) continue;
      if (await cache.match(url.href, { ignoreVary: true })) continue;
      const answer = await fetch(url.href);
      if (answer.ok && answer.type === 'basic') await cache.put(url.href, answer);
    } catch {
      // one file missing is not worth failing the rest
    }
  }
}

// --- a pressed notification ------------------------------------------------------------------------

/** How long a tab has to say it opened the page itself before the worker opens it there. */
const OPEN_ANSWER_MS = 1500;

/** The page a notification names, on this site only, or null for none (the tab only comes forward). */
function pageNamed(data) {
  if (!data || typeof data.open !== 'string') return null;
  try {
    const url = new URL(data.open, self.location.origin);
    if (url.origin !== self.location.origin || leftAlone(url) || isShellFile(url)) return null;
    return url.pathname + url.search;
  } catch {
    return null;
  }
}

/** Where a tab is, as a path on this site. */
function placeOf(tab) {
  const url = new URL(tab.url);
  return url.pathname + url.search;
}

/** Whether a tab is SelectaDJ Cloud (never the kiosk player, a room's screen or another entry). */
function isCloudTab(tab) {
  try {
    const url = new URL(tab.url);
    return url.origin === self.location.origin && !leftAlone(url);
  } catch {
    return false;
  }
}

/** Ask the tab to open the page itself, keeping what is going on in it (an upload carries on);
 * true once it says it did. A tab whose page does not answer is opened there instead. */
function askToOpen(tab, path) {
  return new Promise((resolve) => {
    let channel = null;
    const settle = (opened) => { clearTimeout(timer); if (channel) channel.port1.close(); resolve(opened); };
    const timer = setTimeout(() => settle(false), OPEN_ANSWER_MS);
    try {
      channel = new MessageChannel();
      channel.port1.onmessage = () => settle(true);
      tab.postMessage({ type: 'cloud-open', path }, [channel.port2]);
    } catch {
      settle(false);
    }
  });
}

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const path = pageNamed(event.notification.data);
  event.waitUntil((async () => {
    const tabs = (await self.clients.matchAll({ type: 'window', includeUncontrolled: true })).filter(isCloudTab);
    const tab = tabs.find((one) => path && placeOf(one) === path) || tabs.find((one) => one.focused) || tabs[0];
    if (!tab) {
      if (self.clients.openWindow) await self.clients.openWindow(path || '/');
      return;
    }
    const front = (await tab.focus().catch(() => null)) || tab;
    if (!path || placeOf(front) === path) return;
    if (await askToOpen(front, path)) return;
    if (front.navigate) await front.navigate(path).catch(() => undefined);
  })());
});
