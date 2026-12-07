import { expect, Page, test } from '@playwright/test';
import { build } from 'vite';

// T-20261124-846a: two open tabs when a deploy upgrades a browser database, in a real browser.
//
// The shipped web/src/media/store.ts (the library index) and web/src/cloud/outbox.ts (mixes
// waiting to sync) are bundled (e2e-cloud/twoTabsEntry.ts) into two pages of one browser context,
// so they share the origin's IndexedDB as two tabs do. The first page is the tab left open from
// before the deploy; the second opens the next version of the same database, as the new code
// would. The browser then fires versionchange on the first page's connection and holds the second
// page's open, blocked, until it closes. Each store closes on versionchange (product audit,
// area F), so the upgrade goes through at once, and the new tab finds everything the old one
// stored, while the old tab carries on from its memory for the rest of its visit.
// The same rules, modelled with the repo's fake IndexedDB: web/src/media/twoTabsUpgrade.test.ts.

let bundle = '';

test.beforeAll(async () => {
  const built = await build({
    configFile: false,
    logLevel: 'silent',
    build: {
      write: false,
      minify: false,
      lib: { entry: new URL('./twoTabsEntry.ts', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'), formats: ['iife'], name: 'SelectaTabs' },
    },
  });
  const outputs = (Array.isArray(built) ? built : [built]) as { output: { code?: string; isEntry?: boolean }[] }[];
  bundle = outputs[0].output.filter((chunk) => chunk.isEntry).map((chunk) => chunk.code ?? '').join('\n');
  // only the page's own script: a worker the code pulls in is its own file, and joined into the
  // tag as module code it stopped the whole tag running
  expect(bundle).toContain('selecta-mix-outbox');
});

/** A blank page on the server's origin, with the shipped stores on `window.SelectaTabs`. */
async function tab(page: Page) {
  await page.route('**/e2e/two-tabs', (route) => route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>tab</title>' }));
  await page.goto('/e2e/two-tabs');
  await page.addScriptTag({ content: bundle });
}

async function forget(page: Page, name: string) {
  await page.evaluate((database) => new Promise<void>((done) => {
    const gone = indexedDB.deleteDatabase(database);
    gone.onsuccess = gone.onerror = gone.onblocked = () => done();
  }), name);
}

/** The new tab's open of the next version, keeping every store: whether it was ever blocked, the
 * version it got and the rows of one store. Never resolving means the old tab held it for ever. */
function openNewer(page: Page, name: string, version: number, store: string) {
  return page.evaluate(({ name, version, store }) => new Promise<{ blocked: boolean; version: number; rows: unknown[] }>((resolve, reject) => {
    let blocked = false;
    const request = indexedDB.open(name, version);
    request.onupgradeneeded = () => undefined;
    request.onblocked = () => { blocked = true; };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      const all = db.transaction(store).objectStore(store).getAll();
      all.onsuccess = () => {
        resolve({ blocked, version: db.version, rows: all.result });
        db.close();
      };
      all.onerror = () => reject(all.error);
    };
  }), { name, version, store });
}

test('after a deploy upgrades the library index, the old tab lets go and the new one finds every song', async ({ context }) => {
  const old = await context.newPage();
  const fresh = await context.newPage();
  await tab(old);
  await tab(fresh);
  await forget(old, 'selecta-media-ws-two-tabs');
  await old.evaluate(async () => {
    type Tabs = typeof import('./twoTabsEntry');
    const tabs = (window as unknown as { SelectaTabs: Tabs }).SelectaTabs;
    const store = await tabs.MediaStore.open('two-tabs');
    (window as unknown as { library: typeof store }).library = store;
    for (const [songId, title] of [[1, 'One'], [2, 'Two']] as const) {
      await store.put({ songId, identity: { content_sha256: String(songId).repeat(64), title, artist: 'Artist' }, ref: { kind: 'repick', name: `${title}.mp3`, size: 3 }, importedAt: 1 });
    }
  });
  const upgraded = await openNewer(fresh, 'selecta-media-ws-two-tabs', 3, 'songs');
  expect({ ...upgraded, rows: (upgraded.rows as { songId: number }[]).map((row) => row.songId).sort() }).toEqual({ blocked: false, version: 3, rows: [1, 2] });
  const after = await old.evaluate(async () => {
    const store = (window as unknown as { library: { degraded: boolean; get: (id: number) => Promise<{ identity: { title: string } } | undefined> } }).library;
    return { degraded: store.degraded, two: (await store.get(2))?.identity.title ?? null };
  });
  expect(after, 'the old tab carries on from memory and says it no longer stores').toEqual({ degraded: true, two: 'Two' });
});

test('after a deploy upgrades the mix outbox, the old tab lets go and the new one finds the mix waiting to sync', async ({ context }) => {
  const old = await context.newPage();
  const fresh = await context.newPage();
  await tab(old);
  await tab(fresh);
  await forget(old, 'selecta-mix-outbox');
  const waiting = await old.evaluate(async () => {
    type Tabs = typeof import('./twoTabsEntry');
    const tabs = (window as unknown as { SelectaTabs: Tabs }).SelectaTabs;
    tabs.setFlags({ 'cloud.mix_outbox': true });
    tabs.configureConnection({ reset: true, probe: async () => false });
    tabs.reportOffline();
    const offline = () => { throw new tabs.OfflineError(); };
    const server = { current: () => null, setCurrent: () => undefined, create: async () => offline(), read: async () => offline(), list: async () => offline() };
    const box = tabs.withOutbox(server as unknown as Parameters<Tabs['withOutbox']>[0], 'two-tabs');
    await box.create('Made on the train', [1, 2, 3]);
    return tabs.outboxWaiting('two-tabs');
  });
  expect(waiting).toBe(1);
  const upgraded = await openNewer(fresh, 'selecta-mix-outbox', 2, 'ops');
  expect({ blocked: upgraded.blocked, version: upgraded.version, ops: upgraded.rows.length }).toEqual({ blocked: false, version: 2, ops: 1 });
  // the old tab still answers rather than hanging on a database it may no longer open
  const still = await old.evaluate(async () => {
    type Tabs = typeof import('./twoTabsEntry');
    return (window as unknown as { SelectaTabs: Tabs }).SelectaTabs.outboxWaiting('two-tabs');
  });
  expect(typeof still).toBe('number');
});
