import { useState } from 'react';
import type { Api } from './api';

export type CloudRestoreAsset = {
  assetId: string;
  songId: number;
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
          await api('/account/music-storage/migration/item', {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ mode_revision: modeRevision, song_id: item.songId, state: 'verified', asset_id: item.assetId }),
          }, workspaceId);
          onVerified?.(item.songId, item.assetId);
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
          throw new Error(`Checksum mismatch while verifying ${item.fileName}.`);
        }
        const targetName = uniqueFileName(item.fileName, existingNames);
        const fileHandle = await dir.getFileHandle(targetName, { create: true });
        const writable = await fileHandle.createWritable();
        await writable.write(bytes);
        await writable.close();
        verifiedCount += 1;
        setDone(verifiedCount);
        await api('/account/music-storage/migration/item', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ mode_revision: modeRevision, song_id: item.songId, state: 'verified', asset_id: item.assetId }),
        }, workspaceId);
        onVerified?.(item.songId, item.assetId);
      }
    } catch (problem) {
      setError((problem as Error).message || 'Restore stopped before every song was verified.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <section className="boxed stack" aria-label="Restore cloud library to this device">
      <h3>Save your cloud library to this device</h3>
      <p className="hint">
        Existing files already in your folder are reconnected automatically without downloading again. Your cloud copies stay intact.
      </p>
      {canWriteDirect ? (
        <button type="button" className="primary" disabled={running || assets.length === 0} onClick={() => void restoreDirect()}>
          {running ? `Restoring ${done} of ${assets.length}…` : `Choose folder for ${assets.length} songs`}
        </button>
      ) : (
        <p className="hint">
          This browser cannot write directly to a folder. Download your library archive from Account data, then reconnect the folder in Library to verify every file.
        </p>
      )}
      {done > 0 && (
        <p role="status">
          {done} of {assets.length} songs verified on this device{reattached > 0 ? ` (${reattached} reconnected without downloading)` : ''}.
        </p>
      )}
      {error && <p className="warn" role="alert">{error}</p>}
    </section>
  );
}
