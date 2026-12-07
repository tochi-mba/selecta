import { errorText } from '../errors';
import { useState } from 'react';
import { fileSha256 } from '../media/identity';
import { Notice, SettingsCard } from './AccountLayout';
import { CloudError, type Api } from './api';
import type { StorageMigrationSummary } from './musicStorageMode';

export type CloudRestoreAsset = {
  assetId: string;
  /** the catalogue song this upload is, found by its fingerprint; null when none matches, and
   * then the file is still saved but there is no song to report it against */
  songId: number | null;
  fileName: string;
  sha256: string;
  size: number;
};

/** A song the account asks this device to save: one migration item, held for this device a few
 * minutes (`POST /account/music-storage/migration/lease`). */
type Held = { song_id: number; asset_id: string | null };

type DirectoryPickerWindow = Window & {
  showDirectoryPicker?: (options?: { mode?: 'read' | 'readwrite' }) => Promise<FileSystemDirectoryHandle>;
};

type Folder = FileSystemDirectoryHandle & { values: () => AsyncIterable<FileSystemHandle> };

/** How many songs one ask holds: few, so a run stopped part way leaves little held. */
const HOLD = 4;
/** How many folders deep songs already saved are looked for. */
const FOLDER_DEPTH = 8;
const DEVICE_KEY = 'selecta.restore-device';

/** This browser's name in the account's list of songs to save, kept so a run it stopped part way
 * takes back at once the songs it held (the account lets a device carry on with its own). */
function restoreDeviceId(): string {
  try {
    const kept = localStorage.getItem(DEVICE_KEY);
    if (kept && /^[A-Za-z0-9-]{8,64}$/.test(kept)) return kept;
    const made = crypto.randomUUID();
    localStorage.setItem(DEVICE_KEY, made);
    return made;
  } catch {
    return crypto.randomUUID();
  }
}

const hex = (bytes: Uint8Array) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');

function uniqueFileName(base: string, taken: Set<string>): string {
  if (!taken.has(base)) {
    taken.add(base);
    return base;
  }
  const dot = base.lastIndexOf('.');
  const stem = dot > 0 ? base.slice(0, dot) : base;
  const ext = dot > 0 ? base.slice(dot) : '';
  for (let n = 2; n < 10_000; n += 1) {
    const candidate = `${stem} (${n})${ext}`;
    if (!taken.has(candidate)) {
      taken.add(candidate);
      return candidate;
    }
  }
  const fallback = `${stem}-${Date.now()}${ext}`;
  taken.add(fallback);
  return fallback;
}

/** What the chosen folder already holds: the names at its top (a new file never takes one) and
 * every file in it and in the folders inside it, by size. Reading a size does not read the file. */
async function lookIn(dir: Folder): Promise<{ names: Set<string>; bySize: Map<number, FileSystemFileHandle[]> }> {
  const names = new Set<string>();
  const bySize = new Map<number, FileSystemFileHandle[]>();
  const walk = async (folder: Folder, depth: number) => {
    for await (const handle of folder.values()) {
      if (depth === 0) names.add(handle.name);
      if (handle.kind === 'directory') {
        if (depth < FOLDER_DEPTH) await walk(handle as Folder, depth + 1);
        continue;
      }
      const file = await (handle as FileSystemFileHandle).getFile().catch(() => null); // a file that will not read is skipped
      if (!file) continue;
      bySize.set(file.size, [...(bySize.get(file.size) ?? []), handle as FileSystemFileHandle]);
    }
  };
  await walk(dir, 0);
  return { names, bySize };
}

/** Whether the folder already holds this song: only a file of its exact size is read, a piece at
 * a time, and each file is read once however many songs ask. */
async function foundIn(item: CloudRestoreAsset, bySize: Map<number, FileSystemFileHandle[]>, prints: Map<FileSystemFileHandle, string>): Promise<boolean> {
  for (const handle of bySize.get(item.size) ?? []) {
    let print = prints.get(handle);
    if (print === undefined) {
      print = await handle.getFile().then((file) => fileSha256(file)).catch(() => '');
      prints.set(handle, print);
    }
    if (print === item.sha256.toLowerCase()) return true;
  }
  return false;
}

/** Save one song's cloud original into the folder a piece at a time, checking its size and every
 * byte as they come. A file that is not the song is thrown away, so the folder never keeps one. */
async function saveInto(dir: Folder, item: CloudRestoreAsset, names: Set<string>, url: string): Promise<FileSystemFileHandle> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not download ${item.fileName}.`);
  const { sha256 } = await import('@noble/hashes/sha2.js');
  const hash = sha256.create();
  const name = uniqueFileName(item.fileName, names);
  const handle = await dir.getFileHandle(name, { create: true });
  const writable = await handle.createWritable();
  let size = 0;
  const take = async (bytes: Uint8Array<ArrayBuffer>) => {
    hash.update(bytes);
    size += bytes.byteLength;
    await writable.write(bytes);
  };
  try {
    if (response.body) {
      const reader = response.body.getReader();
      for (let piece = await reader.read(); !piece.done; piece = await reader.read()) await take(piece.value);
    } else {
      await take(new Uint8Array(await response.arrayBuffer()));
    }
    if (item.size > 0 && size !== item.size) throw new Error(`Size mismatch while verifying ${item.fileName}.`);
    if (hex(hash.digest()) !== item.sha256.toLowerCase()) throw new Error(`File verification failed for ${item.fileName}.`);
  } catch (problem) {
    // nothing written is kept: a writable stream changes the file only when it is closed
    await writable.abort().catch(() => undefined);
    await dir.removeEntry(name).catch(() => undefined); // an entry that will not go is the empty file the stream made
    names.delete(name);
    throw problem;
  }
  await writable.close();
  return handle;
}

/** One upload the list read before the run did not have; null when it is gone. */
async function oneAsset(api: Api, workspaceId: string, assetId: string): Promise<CloudRestoreAsset | null> {
  try {
    const { asset } = await api<{ asset: { id: string; name: string; size: number; sha256: string | null } }>(`/assets/${encodeURIComponent(assetId)}`, undefined, workspaceId);
    return asset.sha256 ? { assetId: asset.id, songId: null, fileName: asset.name, sha256: asset.sha256, size: asset.size } : null;
  } catch (problem) {
    if (problem instanceof CloudError && problem.status === 404) return null;
    throw problem;
  }
}

const STOPPED = 'Saving stopped before every song was checked. Songs already saved are kept; choose the same folder to carry on.';

/** Restore cloud originals to one chosen device folder (T-20261129-744e). The account says which
 * songs are still to save, a few at a time, so a run stopped part way carries on where it was and
 * two devices never save the same song at once. A song already in the folder, or in a folder
 * inside it, is recognised and not downloaded again. A download is read a piece at a time, so a
 * long song never sits in memory whole, and checked by size and SHA-256 before it is kept.
 * Browsers without File System Access are pointed at the archive download. */
export function RestoreCloudLibrary({
  api,
  workspaceId,
  modeRevision,
  assets,
  left,
  onProgress,
}: {
  api: Api;
  workspaceId: string;
  modeRevision: number;
  assets: readonly CloudRestoreAsset[];
  /** songs the account still waits for (its migration's total less those checked) */
  left: number;
  /** the account's count after each song is checked, so Account counts down with it */
  onProgress?: (migration: StorageMigrationSummary) => void;
}) {
  const [done, setDone] = useState(0);
  const [reattached, setReattached] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  // songs another device was still holding when this run ran out of songs to take
  const [elsewhere, setElsewhere] = useState(0);
  // uploads that are no catalogue song are saved all the same, after the songs the account holds
  const unlinked = assets.filter((asset) => asset.songId === null);
  // once a run saved them, they are not offered again this visit
  const [unlinkedSaved, setUnlinkedSaved] = useState(false);
  const [goal, setGoal] = useState(left + unlinked.length);
  const canWriteDirect = typeof window !== 'undefined' && typeof (window as DirectoryPickerWindow).showDirectoryPicker === 'function';
  const toSave = running ? goal : left + (unlinkedSaved ? 0 : unlinked.length);

  const tell = async (item: Held, state: 'verified' | 'pending', device: string) => {
    const answer = await api<{ migration?: StorageMigrationSummary | null }>('/account/music-storage/migration/item', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ mode_revision: modeRevision, song_id: item.song_id, state, device_id: device, ...(item.asset_id ? { asset_id: item.asset_id } : {}) }),
    }, workspaceId);
    if (answer?.migration) onProgress?.(answer.migration);
  };

  const restoreDirect = async () => {
    const picker = (window as DirectoryPickerWindow).showDirectoryPicker;
    if (!picker || running) return;
    const aim = left + (unlinkedSaved ? 0 : unlinked.length);
    setRunning(true);
    setError('');
    setDone(0);
    setReattached(0);
    setElsewhere(0);
    setGoal(aim);
    const device = restoreDeviceId();
    const byAsset = new Map(assets.map((asset) => [asset.assetId, asset]));
    const handled = new Set<string>();
    let holding: Held[] = [];
    try {
      const dir = (await picker({ mode: 'readwrite' })) as Folder;
      const { names, bySize } = await lookIn(dir);
      const prints = new Map<FileSystemFileHandle, string>();
      let saved = 0;
      let found = 0;
      const keep = async (item: CloudRestoreAsset) => {
        handled.add(item.assetId);
        if (await foundIn(item, bySize, prints)) {
          found += 1;
          setReattached(found);
        } else {
          // a fresh short-lived signed URL per file, so a run of hours never meets an expired one
          const signed = await api<{ url: string }>(`/assets/${encodeURIComponent(item.assetId)}/playback-url`, undefined, workspaceId);
          const saved = await saveInto(dir, item, names, signed.url);
          // a second upload of the same bytes finds this file rather than saving it twice
          bySize.set(item.size, [...(bySize.get(item.size) ?? []), saved]);
          prints.set(saved, item.sha256.toLowerCase());
        }
      };
      for (;;) {
        const answer = await api<{ items?: Held[] }>('/account/music-storage/migration/lease', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ mode_revision: modeRevision, device_id: device, limit: HOLD }),
        }, workspaceId);
        holding = [...(answer.items ?? [])];
        if (!holding.length) break;
        while (holding.length) {
          const item = holding[0];
          const asset = item.asset_id ? byAsset.get(item.asset_id) ?? await oneAsset(api, workspaceId, item.asset_id) : null;
          // an upload removed since the switch leaves nothing in the cloud library to save
          if (asset) await keep(asset);
          await tell(item, 'verified', device);
          holding.shift();
          saved += 1;
          setDone(saved);
        }
      }
      if (!unlinkedSaved) {
        for (const asset of unlinked) {
          if (handled.has(asset.assetId)) continue;
          await keep(asset);
          saved += 1;
          setDone(saved);
        }
        setUnlinkedSaved(true);
      }
      setElsewhere(Math.max(0, aim - saved));
    } catch (problem) {
      // the songs this run still held go back for any device to take at once
      await Promise.all(holding.map((item) => tell(item, 'pending', device).catch(() => undefined)));
      // closing the folder picker is not a problem to report
      if ((problem as Error)?.name === 'AbortError') return;
      if (problem instanceof CloudError && problem.code === 'mode_revision_stale') {
        setError('Where your music is kept was changed again, so saving stopped. Songs already saved are kept.');
        return;
      }
      setError(errorText(problem) || STOPPED);
    } finally {
      setRunning(false);
    }
  };

  // drawn as the rest of Account is: one card, its one action at the right
  return (
    <SettingsCard
      id="music-restore"
      title="Save your cloud library to this device"
      about="Choose a folder and SelectaDJ saves each song in your cloud library into it, checking every file. A song already in that folder, or in a folder inside it, is recognised and not downloaded again. Your cloud library stays as it is."
      busy={running}
      actions={canWriteDirect ? (
        <button type="button" className="primary" disabled={running || toSave === 0} aria-busy={running || undefined} onClick={() => void restoreDirect()}>
          {running ? `Saving ${done} of ${toSave}…` : toSave === 1 ? 'Choose a folder for 1 song' : `Choose a folder for ${toSave} songs`}
        </button>
      ) : undefined}
    >
      {!canWriteDirect && (
        <p className="acct-help">
          This browser cannot save into a folder. Use Download a copy above for one file with every song, then choose the folder you unpack it into from the Library.
        </p>
      )}
      {done > 0 && (
        <Notice tone="ok">
          {`${done} of ${goal} ${goal === 1 ? 'song' : 'songs'} checked on this device${reattached > 0 ? ` (${reattached} already there, not downloaded again)` : ''}.`}
        </Notice>
      )}
      {elsewhere > 0 && !running && (
        <Notice tone="info">
          {`${elsewhere === 1 ? '1 song is' : `${elsewhere} songs are`} being saved by another of your devices. If the count above has not gone down in a few minutes, choose a folder again.`}
        </Notice>
      )}
      {error && <Notice tone="danger" role="alert">{error}</Notice>}
    </SettingsCard>
  );
}
