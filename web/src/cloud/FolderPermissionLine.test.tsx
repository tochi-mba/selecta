import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { MediaStore, runImport, saveWatchedFolder, type DirectoryHandleLike, type WatchedFolder } from '../media';
import { fakeIndexedDb } from '../media/fakeIndexedDb';
import { captureRequest, fakeDirectory } from '../media/testFixtures';
import { FolderPermissionLine, folderPermissionWords } from './FolderPermissionLine';
import { bindWatch, loadFolders } from './folderWatch';
import { clearImportSession } from './importSession';

// T-20261125-1343: a watched folder whose permission lapsed is said on every page, with Allow.

const WS = 'ws-lapse';
let unbind: (() => void) | null = null;
let store: MediaStore;
const record = (id: string, handle: DirectoryHandleLike): WatchedFolder => ({
  kind: 'folder', id, workspaceId: WS, handle, name: handle.name, addedAt: 1, checkedAt: Date.now() - 60_000,
  songs: 12, lastNew: 0, missing: 0, state: 'watching',
});

beforeEach(async () => {
  vi.stubGlobal('indexedDB', fakeIndexedDb());
  setFlags({ 'cloud.music_folders': true, 'cloud.resilient_import': false, 'cloud.content_cache': false });
  store = await MediaStore.open(WS);
});
afterEach(() => {
  act(() => { unbind?.(); });
  unbind = null;
  clearImportSession();
  setFlags(null);
  vi.unstubAllGlobals();
});

describe('a folder the browser stopped letting SelectaDJ read', () => {
  it('names one folder or counts several, and says what still works', () => {
    expect(folderPermissionWords(['Music'])).toBe('SelectaDJ stopped checking Music for new songs because the browser wants your permission again. Songs already added still play.');
    expect(folderPermissionWords(['Music', 'Mixes'])).toContain('2 of your music folders');
  });

  it('is said with Allow, and goes once the browser allows it', async () => {
    let permission = 'prompt';
    const lapsed = Object.assign(fakeDirectory('Downloads', []), {
      queryPermission: async () => permission,
      requestPermission: vi.fn(async () => { permission = 'granted'; return permission; }),
    });
    await saveWatchedFolder(record('f1', fakeDirectory('Music', [])));
    await saveWatchedFolder(record('f2', lapsed));
    const { request } = captureRequest();
    const importer = (async () => ({ imported: 0, duplicates: 0, failed: 0, skipped: 0, cancelled: false, paused: false })) as unknown as typeof runImport;
    unbind = bindWatch({ request, openStore: async () => store, workspaceId: WS, importer }, { firstCheck: false });
    await act(async () => { await loadFolders(WS); });
    render(<FolderPermissionLine workspaceId={WS} />);
    expect(screen.getByRole('note')).toHaveTextContent('SelectaDJ stopped checking Downloads for new songs');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Allow Downloads' })); });
    await waitFor(() => expect(screen.queryByRole('note')).toBeNull());
    expect(lapsed.requestPermission).toHaveBeenCalled();
  });
});
