import { useState } from 'react';
import type { Api } from './api';
import {
  migrationProgressLine,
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
      setError((problem as Error).message || 'Could not update music storage mode.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="boxed stack" aria-label="Music storage">
      <h2>Music storage</h2>
      <p className="hint">
        Choose where your workspace keeps and processes audio. Switching never deletes your original files.
      </p>
      <div className="row" role="radiogroup" aria-label="Workspace music storage mode">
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
          Your browser decodes, analyses, mixes and exports audio on this device. Audio files never upload.
        </p>
      ) : (
        <p className="hint">
          Uploaded files are kept privately in your workspace’s cloud library and can play on any signed-in device.
        </p>
      )}
      {progress && <p role="status">{progress}</p>}
      {error && <p className="warn" role="alert">{error}</p>}
    </section>
  );
}
