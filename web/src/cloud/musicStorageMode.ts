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
    await cancelUploads().catch(() => undefined);
  }
  window.dispatchEvent(new CustomEvent(STORAGE_MODE_EVENT, { detail: next }));
  return next;
}

/** Immediately fence active browser uploads when another device switches the workspace to device mode. */
export async function handleStorageModeEvent(payload: { mode?: string; revision?: number }): Promise<void> {
  if (payload?.mode === 'device') {
    await cancelUploads().catch(() => undefined);
  }
  window.dispatchEvent(new CustomEvent(STORAGE_MODE_EVENT, { detail: payload }));
}

export function migrationProgressLine(migration: StorageMigrationSummary | null): string | null {
  if (!migration || migration.total === 0) return null;
  const where = migration.target_mode === 'cloud' ? 'in Cloud' : 'on this device';
  return `${migration.verified} of ${migration.total} songs ready ${where}`;
}
