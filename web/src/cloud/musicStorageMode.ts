import type { Api } from './api';
import { cancelUploads } from './cloudUploadQueue';

export type MusicStorageMode = 'device' | 'cloud';

export type StorageMigrationSummary = {
  id: string;
  mode_revision: number;
  target_mode: MusicStorageMode;
  status: 'active' | 'completed' | 'superseded';
  total: number;
  verified: number;
  pending: number;
  in_progress: number;
  waiting_device: number;
  failed: number;
};

export type MusicStorageState = {
  mode: MusicStorageMode;
  explicit_mode: MusicStorageMode | null;
  revision: number;
  can_use_cloud: boolean;
  cloud_active: boolean;
  migration: StorageMigrationSummary | null;
};

export const STORAGE_MODE_EVENT = 'selecta:storage-mode-changed';

export async function readMusicStorage(api: Api, workspaceId: string): Promise<MusicStorageState> {
  return api<MusicStorageState>('/account/music-storage', undefined, workspaceId);
}

export async function switchMusicStorage(
  api: Api,
  workspaceId: string,
  opts: { mode: MusicStorageMode; expectedRevision?: number; rightsWordingSha256?: string },
): Promise<MusicStorageState> {
  const next = await api<MusicStorageState>(
    '/account/music-storage',
    {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        mode: opts.mode,
        ...(opts.expectedRevision !== undefined ? { expected_revision: opts.expectedRevision } : {}),
        ...(opts.rightsWordingSha256 ? { rights_wording_sha256: opts.rightsWordingSha256 } : {}),
      }),
    },
    workspaceId,
  );
  if (next.mode === 'device') {
    await cancelUploads().catch(() => undefined); // the server refuses uploads in device mode and ends open ones (identity/music_storage.py)
  }
  window.dispatchEvent(new CustomEvent(STORAGE_MODE_EVENT, { detail: next }));
  return next;
}

/** Immediately fence active browser uploads when another device switches the workspace to device mode. */
export async function handleStorageModeEvent(payload: { mode?: string; revision?: number }): Promise<void> {
  if (payload?.mode === 'device') {
    await cancelUploads().catch(() => undefined); // the server refuses uploads in device mode and ends open ones (identity/music_storage.py)
  }
  window.dispatchEvent(new CustomEvent(STORAGE_MODE_EVENT, { detail: payload }));
}

/** What is left of saving the cloud library to this device, while that is still going on.
 *
 * Only for a switch to On this device: a song with a copy in the cloud library waits until that
 * copy is saved here, or found already here, and checked (RestoreCloudLibrary reports each one), so
 * the number goes down as the work is done. Songs that were never uploaded need nothing, and are
 * not counted. A switch to Cloud storage uploads nothing by itself, so since 2026-12-06 it starts
 * no migration at all and nothing is said for it (T-20261129-39ab). */
export function migrationProgressLine(migration: StorageMigrationSummary | null): string | null {
  if (!migration || migration.target_mode !== 'device' || migration.status !== 'active') return null;
  const left = migration.total - migration.verified;
  if (left <= 0) return null;
  return left === 1
    ? '1 song in your cloud library has not been checked on this device yet.'
    : `${left.toLocaleString()} songs in your cloud library have not been checked on this device yet.`;
}
