import { ComponentType, lazy, LazyExoticComponent, useEffect, useState } from 'react';
import { buildMark, newReference, reportProblem, supportHref } from '../support';

// A deploy under an open tab (docs/engineering/product-audit.md, gap 4). Route chunks are hashed
// files, and a deploy removes the old ones, so a tab opened yesterday can fail to fetch a page.
// Every lazy page goes through `lazyPage`: a failed import is tried once more, then the page is
// replaced by a calm "SelectaDJ has been updated" panel with a Reload button (or, with no
// connection, a panel saying the page needs the internet: nothing was updated). Nothing reloads by
// itself, so music that is playing keeps playing until the person chooses. A per-session marker
// stops a reload loop: after one reload for an update, the panel offers support instead.

export const UPDATED_WORDS = 'SelectaDJ has been updated. Reload to carry on.';
const RELOADED = 'selecta.reloadedForUpdate';
const EVENT = 'selecta:stale-build';
let stale = false;

/** Whether an error is a page file that could not be fetched (old build gone, or offline). */
export function isChunkLoadError(error: unknown): boolean {
  const text = `${(error as { name?: string })?.name ?? ''} ${(error as { message?: string })?.message ?? error ?? ''}`;
  return /dynamically imported module|Importing a module script failed|error loading dynamically imported|Unable to preload CSS|ChunkLoadError|Loading chunk [\w-]+ failed|Failed to fetch module/i.test(text);
}

/** Say, once, that this tab runs an old build. */
export function markStale(): void {
  if (stale) return;
  stale = true;
  reportProblem(newReference(), 'stale_build');
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(EVENT));
}

export function isStale(): boolean {
  return stale;
}

/** Whether this tab already reloaded once for an update in this session. */
export function reloadedBefore(): boolean {
  try { return sessionStorage.getItem(RELOADED) !== null; } catch { return false; }
}

/** Reload for an update, remembering it for this session so a still-broken page cannot loop. */
export function reloadForUpdate(): void {
  try { sessionStorage.setItem(RELOADED, String(Date.now())); } catch { /* private mode: still reload */ }
  window.location.reload();
}

/** Whether the browser says it has no connection. */
function offline(): boolean {
  return typeof navigator !== 'undefined' && navigator.onLine === false;
}

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** A lazy page that can also be fetched ahead of time. `preload` resolves once the page's code is
 * here; it never rejects, because a page that fails to load says so itself when it is shown. */
type PreloadablePage<T extends ComponentType<any>> = LazyExoticComponent<T> & {
  preload: () => Promise<void>;
  loaded: () => boolean;
};

/** `React.lazy`, with one retry and the updated panel instead of a crash or a blank page.
 *
 * A page transition (shell/sceneTransition.ts) preloads the page it is going to, so the new page is
 * captured as itself rather than as its skeleton. Once the code is here, React is handed a thenable
 * that is already settled and calls back at once, so it renders the page without suspending. */
export function lazyPage<T extends ComponentType<any>>(load: () => Promise<{ default: T }>): PreloadablePage<T> {
  let module: { default: T } | null = null;
  let loading: Promise<{ default: T }> | null = null;
  // an import that resolved to nothing counts as a page file that did not arrive
  const loaded = async (): Promise<{ default: T }> => {
    const value = await load();
    if (!value?.default) throw new Error('Failed to fetch module: the page file came back empty');
    return value;
  };
  const fetchOnce = async (): Promise<{ default: T }> => {
    try {
      return await loaded();
    } catch (first) {
      if (!isChunkLoadError(first)) throw first;
      await wait(600);
      try {
        return await loaded();
      } catch (second) {
        if (!isChunkLoadError(second)) throw second;
        if (offline()) return { default: OfflinePagePanel as unknown as T };
        markStale();
        return { default: StaleBuildPanel as unknown as T };
      }
    }
  };
  const start = (): Promise<{ default: T }> => {
    if (!loading) {
      loading = fetchOnce().then(
        (value) => { module = value; return value; },
        (error) => { loading = null; throw error; },
      );
    }
    return loading;
  };
  const page = lazy(() => {
    if (module) {
      const ready = module;
      // settled already: React reads the result during this call and does not suspend
      const settled = { status: 'fulfilled', value: ready, then: (resolve: (value: { default: T }) => unknown) => resolve(ready) };
      return settled as unknown as Promise<{ default: T }>;
    }
    return start();
  });
  return Object.assign(page, {
    preload: () => start().then(() => undefined, () => undefined),
    loaded: () => module !== null,
  });
}

/** Vite's own signal that a page's preloaded file failed. The error still reaches the import, so
 * `lazyPage` retries it and shows a panel: cancelling it made the import resolve to nothing, and
 * the page crashed. With no connection nothing was updated, so the tab is not marked stale. */
export function listenForStaleBuilds(): () => void {
  if (typeof window === 'undefined') return () => undefined;
  const preload = () => { if (!offline()) markStale(); };
  window.addEventListener('vite:preloadError', preload);
  return () => window.removeEventListener('vite:preloadError', preload);
}

export function useStale(): boolean {
  const [now, setNow] = useState(stale);
  useEffect(() => {
    const on = () => setNow(true);
    window.addEventListener(EVENT, on);
    if (stale) setNow(true);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return now;
}

/** What shows where a page could not be fetched. It arrives once (data-arrive, ADR-0477), which only
 * moves while the feel's motion is on. Reload has no busy state: the page is replaced at once. */
export function StaleBuildPanel() {
  const again = reloadedBefore();
  return (
    <main className="page stale-build" id="main" data-arrive="">
      <h1 className="display small">{again ? 'This page still will not open.' : 'SelectaDJ has been updated.'}</h1>
      <p className="lede" role="alert">{again
        ? 'Check your connection, then reload. If it keeps happening, contact support.'
        : 'Reload to carry on. Anything playing keeps playing until you do.'}</p>
      <div className="stale-build-actions">
        <button type="button" className="primary" onClick={reloadForUpdate}>Reload</button>
        {again && <a className="button" href={supportHref('A page will not open')}>Contact support</a>}
      </div>
    </main>
  );
}

/** What shows where a page's code could not be fetched with no connection: the page has not been
 * opened on this device yet, so its code is not kept here. */
function OfflinePagePanel() {
  return (
    <main className="page stale-build" id="main" data-arrive="">
      <h1 className="display small">This page needs the internet.</h1>
      <p className="lede" role="alert">It opens once you are back online. Anything playing keeps playing.</p>
      <div className="stale-build-actions">
        <button type="button" className="primary" onClick={() => window.location.reload()}>Try again</button>
      </div>
    </main>
  );
}

export const SLOW_PAGE_MS = 30_000;

/** Goes inside a page's loading fallback. A failed import is handled by `lazyPage`, but one that
 * stalls (a network that never answers) would leave the skeleton waiting for ever, so after a
 * generous limit this offers Reload. Nothing reloads by itself: music keeps playing until they do. */
export function SlowToArrive({ ms = SLOW_PAGE_MS }: { ms?: number }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), ms);
    return () => window.clearTimeout(timer);
  }, [ms]);
  if (!slow) return null;
  return (
    <p className="slow-to-arrive" role="status">
      <span>SelectaDJ is taking a while to open this. Reload to ask again; anything playing keeps playing until you do.</span>
      <button type="button" onClick={reloadForUpdate}>Reload</button>
    </p>
  );
}

/** The entry script's build mark in the site's current index.html, or null when unknown. */
async function liveBuild(): Promise<string | null> {
  try {
    const answer = await fetch('/index.html', { cache: 'no-store', headers: { Accept: 'text/html' } });
    if (!answer.ok) return null;
    const page = await answer.text();
    return page.match(/<script[^>]+type="module"[^>]+src="[^"]*\/assets\/([^"/]+)\.js"/)?.[1] ?? null;
  } catch {
    return null;
  }
}

export const VERSION_CHECK_MS = 30 * 60_000;

/** Whether the site now serves a newer build than this tab runs. Checked every half hour and when
 * the tab comes back into view; never on the dev server, whose entry is not hashed. */
export function useNewVersion(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const running = buildMark();
    if (!running || ready) return undefined;
    let live = true;
    const check = async () => {
      const latest = await liveBuild();
      if (live && latest && latest !== running) setReady(true);
    };
    const visible = () => { if (document.visibilityState === 'visible') void check(); };
    const timer = window.setInterval(() => void check(), VERSION_CHECK_MS);
    document.addEventListener('visibilitychange', visible);
    return () => { live = false; window.clearInterval(timer); document.removeEventListener('visibilitychange', visible); };
  }, [ready]);
  return ready;
}

function playing(): boolean {
  return typeof navigator !== 'undefined' && navigator.mediaSession?.playbackState === 'playing';
}

/** The quiet line at the foot of the screen: "SelectaDJ has been updated" when a page could not be
 * fetched, or "A new version is ready" when nothing is playing. Never moves the page (fixed). */
export function UpdateLine() {
  const isStaleNow = useStale();
  const fresh = useNewVersion();
  const [, tick] = useState(0);
  useEffect(() => {
    if (!fresh || isStaleNow) return undefined;
    const timer = window.setInterval(() => tick((value) => value + 1), 15_000);
    return () => window.clearInterval(timer);
  }, [fresh, isStaleNow]);
  if (!isStaleNow && !(fresh && !playing())) return null;
  return (
    <div className="update-line" role="status">
      <span>{isStaleNow ? UPDATED_WORDS : 'A new version of SelectaDJ is ready.'}</span>
      <button type="button" onClick={reloadForUpdate}>Reload</button>
    </div>
  );
}
