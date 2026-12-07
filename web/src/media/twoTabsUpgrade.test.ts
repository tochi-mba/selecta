import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RecipeStore } from '../cloud/recipeStore';
import { fakeIndexedDb, type FakeIndexedDb } from './fakeIndexedDb';
import { mediaDbName, type StoredSong } from './store';

// T-20261124-846a: two tabs after a deploy that upgrades a browser database. An open tab (the old
// code) holds a connection; the new tab opens the next version. A browser asks every other tab to
// let go (versionchange) and holds the new tab's open, blocked, until they have. The stores close
// on versionchange (product audit, area F), so the new tab upgrades at once and finds everything
// the old tab stored. Modelled with the repo's fake IndexedDB in its upgrade mode; the same walk
// in a real browser is web/e2e-cloud/two-tabs-upgrade.cloud.ts.

const song = (songId: number, title: string): StoredSong => ({
  songId,
  identity: { content_sha256: String(songId).padStart(64, '0'), title, artist: 'Artist' },
  ref: { kind: 'repick', name: `${title}.mp3`, size: 3 },
  importedAt: 1700000000000,
});

/** The new tab: the next version of `name`, keeping every store, as a deploy's upgrade does. */
function openNewer(idb: FakeIndexedDb, name: string, version: number) {
  return new Promise<{ db: IDBDatabase; blocked: boolean }>((resolve, reject) => {
    let blocked = false;
    const request = idb.open(name, version);
    request.onupgradeneeded = () => undefined;
    request.onblocked = () => { blocked = true; };
    request.onsuccess = () => resolve({ db: request.result, blocked });
    request.onerror = () => reject(request.error);
  });
}

let idb: FakeIndexedDb;

beforeEach(() => {
  idb = fakeIndexedDb({ upgrades: true });
  vi.stubGlobal('indexedDB', idb);
  vi.resetModules();
});
afterEach(async () => {
  (await import('../flags')).setFlags(null);
  vi.unstubAllGlobals();
});

describe('the library index, with another tab upgrading it', () => {
  it('lets go, so the new tab upgrades unblocked and finds every song', async () => {
    const { MediaStore } = await import('./store');
    const oldTab = await MediaStore.open('ws-1');
    await oldTab.put(song(1, 'One'));
    await oldTab.put(song(2, 'Two'));

    const newTab = await openNewer(idb, mediaDbName('ws-1'), 3);
    expect(newTab.blocked).toBe(false);
    expect((idb.rows(mediaDbName('ws-1'), 'songs') as StoredSong[]).map((row) => row.songId).sort()).toEqual([1, 2]);

    // the old tab carries on from its memory for this visit, saying it is no longer stored
    expect((await oldTab.get(2))?.identity.title).toBe('Two');
    expect(oldTab.degraded).toBe(true);
    await oldTab.put(song(3, 'Three'));
    expect((await oldTab.get(3))?.identity.title).toBe('Three');
    // what it adds now is this visit's only: the database belongs to the newer code
    expect((idb.rows(mediaDbName('ws-1'), 'songs') as StoredSong[]).map((row) => row.songId).sort()).toEqual([1, 2]);
  });

  it('a tab opening after the upgrade with the old code is refused and runs from memory, never hanging', async () => {
    const { MediaStore } = await import('./store');
    (await MediaStore.open('ws-2')).release();
    await openNewer(idb, mediaDbName('ws-2'), 3);
    const late = await MediaStore.open('ws-2');
    expect(late.degraded).toBe(true);
  });
});

describe('the mix outbox, with another tab upgrading it', () => {
  // this tab's own modules, loaded afresh with the outbox (vi.resetModules above)
  function downServer(OfflineError: new () => Error): RecipeStore {
    return {
      current: () => null,
      setCurrent: () => undefined,
      create: async () => { throw new OfflineError(); },
      read: async () => { throw new OfflineError(); },
      list: async () => { throw new OfflineError(); },
    } as unknown as RecipeStore;
  }

  it('lets go, so the new tab upgrades unblocked and finds the mixes waiting to sync', async () => {
    (await import('../flags')).setFlags({ 'cloud.mix_outbox': true });
    const { configureConnection, reportOffline } = await import('../cloud/connection');
    const { OfflineError } = await import('../cloud/resilientRequest');
    configureConnection({ reset: true, probe: async () => false });
    reportOffline();
    const { outboxWaiting, withOutbox } = await import('../cloud/outbox');
    const box = withOutbox(downServer(OfflineError), 'ws-out');
    await box.create('Made on the train', [1, 2, 3]);
    expect(await outboxWaiting('ws-out')).toBe(1);

    const newTab = await openNewer(idb, 'selecta-mix-outbox', 2);
    expect(newTab.blocked).toBe(false);
    expect(idb.rows('selecta-mix-outbox', 'ops')).toHaveLength(1);
    // the old tab still answers (its next open is refused, so it falls back to this visit's memory)
    await expect(outboxWaiting('ws-out')).resolves.toBeTypeOf('number');
    configureConnection({ reset: true, probe: async () => false });
  });
});
