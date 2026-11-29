import { useCallback, useEffect, useState } from 'react';
import type { Api, Asset } from './api';
import { RestoreCloudLibrary, type CloudRestoreAsset } from './RestoreCloudLibrary';
import {
  STORAGE_MODE_EVENT,
  migrationProgressLine,
  readMusicStorage,
  switchMusicStorage,
  type MusicStorageMode,
  type MusicStorageState,
} from './musicStorageMode';

/** Workspace music storage selector (ADR-0455/0465/0489): never uses the word "Move" because
 * local originals on disk are never deleted or moved, and cloud originals are never auto-deleted
 * on switching back to this device. */
export function MusicStorageSettings({
  api,
  workspaceId,
  state,
  onChanged,
}: {
  api: Api;
  workspaceId: string;
  state: MusicStorageState;
  onChanged: (next: MusicStorageState) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const progress = migrationProgressLine(state.migration);

  const choose = async (mode: MusicStorageMode) => {
    if (busy || mode === state.mode) return;
    setBusy(true);
    setError('');
    try {
      const next = await switchMusicStorage(api, workspaceId, {
        mode,
        expectedRevision: state.revision,
      });
      onChanged(next);
    } catch (problem) {
      setError((problem as Error).message || 'Could not update where your music is kept.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="boxed stack" aria-label="Music storage">
      <h2>Music storage</h2>
      <p className="hint">
        Choose where SelectaDJ keeps and prepares your songs. Switching never deletes your original files.
      </p>
      <div className="row" role="group" aria-label="Where your music is kept">
        <button
          type="button"
          className={state.mode === 'device' ? 'primary' : undefined}
          aria-pressed={state.mode === 'device'}
          disabled={busy}
          onClick={() => void choose('device')}
        >
          On this device
        </button>
        <button
          type="button"
          className={state.mode === 'cloud' ? 'primary' : undefined}
          aria-pressed={state.mode === 'cloud'}
          disabled={busy || !state.can_use_cloud}
          onClick={() => void choose('cloud')}
        >
          Cloud storage
        </button>
      </div>
      {state.mode === 'device' ? (
        <p className="hint">
          Your browser prepares, mixes and exports audio on this device. Your audio files never upload.
        </p>
      ) : (
        <p className="hint">
          Uploaded files stay private in your cloud library and can play on any signed-in device.
        </p>
      )}
      {progress && <p role="status">{progress}</p>}
      {error && <p className="warn" role="alert">{error}</p>}
    </section>
  );
}

async function fetchRestoreAssets(api: Api, workspaceId: string): Promise<CloudRestoreAsset[]> {
  const collected: CloudRestoreAsset[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < 50; page += 1) {
    const query: string = cursor ? `/assets?limit=200&cursor=${encodeURIComponent(cursor)}` : '/assets?limit=200';
    const response: { assets: Asset[]; next_cursor?: string | null } = await api<{ assets: Asset[]; next_cursor?: string | null }>(query, undefined, workspaceId);
    for (const asset of response.assets ?? []) {
      if (!asset.sha256) continue;
      collected.push({
        assetId: asset.id,
        songId: collected.length + 1,
        fileName: asset.name,
        sha256: asset.sha256,
        size: asset.size,
      });
    }
    if (!response.next_cursor) break;
    cursor = response.next_cursor;
  }
  return collected;
}

/** Self-contained Account Settings section for music storage and cloud-to-device restore. */
export function MusicStorageSection({
  api,
  workspaceId,
  onModeChanged,
}: {
  api: Api;
  workspaceId: string;
  onModeChanged?: () => void;
}) {
  const [state, setState] = useState<MusicStorageState | null>(null);
  const [restoreAssets, setRestoreAssets] = useState<CloudRestoreAsset[]>([]);
  const [restoreLoading, setRestoreLoading] = useState(false);
  const [restoreError, setRestoreError] = useState('');

  const load = useCallback(() => {
    void readMusicStorage(api, workspaceId)
      .then((next) => setState(next))
      .catch(() => setState(null));
  }, [api, workspaceId]);

  useEffect(() => {
    load();
    const onEvent = () => load();
    window.addEventListener(STORAGE_MODE_EVENT, onEvent);
    return () => window.removeEventListener(STORAGE_MODE_EVENT, onEvent);
  }, [load]);

  const restoring = Boolean(
    state
    && state.mode === 'device'
    && state.migration?.target_mode === 'device'
    && state.migration?.status === 'active',
  );

  useEffect(() => {
    if (!restoring) return;
    let active = true;
    setRestoreLoading(true);
    setRestoreError('');
    void fetchRestoreAssets(api, workspaceId)
      .then((items) => {
        if (active) setRestoreAssets(items);
      })
      .catch((problem) => {
        if (active) setRestoreError((problem as Error).message || 'Could not load your cloud songs to restore.');
      })
      .finally(() => {
        if (active) setRestoreLoading(false);
      });
    return () => { active = false; };
  }, [api, workspaceId, restoring]);

  if (!state) return null;

  return (
    <>
      <MusicStorageSettings
        api={api}
        workspaceId={workspaceId}
        state={state}
        onChanged={(next) => {
          setState(next);
          onModeChanged?.();
        }}
      />
      {restoring && (
        restoreLoading ? (
          <p className="hint" role="status">Loading your cloud library songs…</p>
        ) : restoreError ? (
          <p className="warn" role="alert">{restoreError}</p>
        ) : (
          <RestoreCloudLibrary
            api={api}
            workspaceId={workspaceId}
            modeRevision={state.revision}
            assets={restoreAssets}
          />
        )
      )}
    </>
  );
}
