import { useState } from 'react';
import { Notice, SettingsCard } from './AccountLayout';
import type { Api } from './api';

export type CloudRestoreAsset = {
  assetId: string;
  /** the catalogue song this upload is, found by its fingerprint; null when none matches, and
   * then the file is still saved but there is no song to report it against */
  songId: number | null;
  fileName: string;
  sha256: string;
  size: number;
};

type DirectoryPickerWindow = Window & {
  showDirectoryPicker?: (options?: { mode?: 'read' | 'readwrite' }) => Promise<FileSystemDirectoryHandle>;
};

async function sha256Hex(buffer: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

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

/** Restore cloud originals to one chosen device folder with reconnect-before-download, collision-safe
 * naming, byte/SHA-256 verification, and archive-download fallback for browsers without File System Access. */
export function RestoreCloudLibrary({
  api,
  workspaceId,
  modeRevision,
  assets,
  onVerified,
}: {
  api: Api;
  workspaceId: string;
  modeRevision: number;
  assets: readonly CloudRestoreAsset[];
  onVerified?: (songId: number, assetId: string) => void;
}) {
  const [done, setDone] = useState(0);
  const [reattached, setReattached] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const canWriteDirect = typeof window !== 'undefined' && typeof (window as DirectoryPickerWindow).showDirectoryPicker === 'function';

  /** Tells the account one song is now on this device; an upload that is no catalogue song has
   * nothing to tell. */
  const report = async (item: CloudRestoreAsset) => {
    if (item.songId === null) return;
    await api('/account/music-storage/migration/item', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ mode_revision: modeRevision, song_id: item.songId, state: 'verified', asset_id: item.assetId }),
    }, workspaceId);
    onVerified?.(item.songId, item.assetId);
  };

  const restoreDirect = async () => {
    const picker = (window as DirectoryPickerWindow).showDirectoryPicker;
    if (!picker || running) return;
    setRunning(true);
    setError('');
    setDone(0);
    setReattached(0);
    try {
      const dir = await picker({ mode: 'readwrite' });
      const existingNames = new Set<string>();
      const existingBySha = new Map<string, string>();
      // Reconnect before downloading: hash existing files in destination folder first.
      const entries = (dir as unknown as { values: () => AsyncIterable<FileSystemHandle> }).values();
      for await (const handle of entries) {
        if (handle.kind !== 'file') continue;
        existingNames.add(handle.name);
        const file = await (handle as FileSystemFileHandle).getFile();
        const hex = await sha256Hex(await file.arrayBuffer());
        existingBySha.set(hex, handle.name);
      }
      let verifiedCount = 0;
      let reattachedCount = 0;
      for (const item of assets) {
        if (existingBySha.has(item.sha256.toLowerCase())) {
          reattachedCount += 1;
          verifiedCount += 1;
          setReattached(reattachedCount);
          setDone(verifiedCount);
          await report(item);
          continue;
        }
        // Fresh short-lived signed URL per file so multi-hour restores never hit URL expiry.
        const signed = await api<{ url: string }>(`/assets/${encodeURIComponent(item.assetId)}/playback-url`, undefined, workspaceId);
        const response = await fetch(signed.url);
        if (!response.ok) throw new Error(`Could not download ${item.fileName}.`);
        const bytes = await response.arrayBuffer();
        if (item.size > 0 && bytes.byteLength !== item.size) {
          throw new Error(`Size mismatch while verifying ${item.fileName}.`);
        }
        const actualSha = await sha256Hex(bytes);
        if (actualSha.toLowerCase() !== item.sha256.toLowerCase()) {
          throw new Error(`File verification failed for ${item.fileName}.`);
        }
        const targetName = uniqueFileName(item.fileName, existingNames);
        const fileHandle = await dir.getFileHandle(targetName, { create: true });
        const writable = await fileHandle.createWritable();
        await writable.write(bytes);
        await writable.close();
        verifiedCount += 1;
        setDone(verifiedCount);
        await report(item);
      }
    } catch (problem) {
      // closing the folder picker is not a problem to report
      if ((problem as Error)?.name === 'AbortError') return;
      setError((problem as Error).message || 'Saving stopped before every song was checked. Songs already saved are kept; choose the same folder to carry on.');
    } finally {
      setRunning(false);
    }
  };

  // drawn as the rest of Account is: one card, its one action at the right
  return (
    <SettingsCard
      id="music-restore"
      title="Save your cloud library to this device"
      about="Choose a folder and SelectaDJ saves each song in your cloud library into it, checking every file. A song already in that folder is recognised and not downloaded again. Your cloud library stays as it is."
      busy={running}
      actions={canWriteDirect ? (
        <button type="button" className="primary" disabled={running || assets.length === 0} aria-busy={running || undefined} onClick={() => void restoreDirect()}>
          {running ? `Saving ${done} of ${assets.length}…` : assets.length === 1 ? 'Choose a folder for 1 song' : `Choose a folder for ${assets.length} songs`}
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
          {`${done} of ${assets.length} ${assets.length === 1 ? 'song' : 'songs'} checked on this device${reattached > 0 ? ` (${reattached} already there, not downloaded again)` : ''}.`}
        </Notice>
      )}
      {error && <Notice tone="danger" role="alert">{error}</Notice>}
    </SettingsCard>
  );
}
