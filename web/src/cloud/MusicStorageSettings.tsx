import { errorText } from '../errors';
import { useCallback, useEffect, useState } from 'react';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { Skeleton } from '../ui/Skeleton';
import { Badge, Notice, SettingsCard, SettingsRow } from './AccountLayout';
import type { Api, Asset } from './api';
import { useNeedsConnection } from './connection';
import { RestoreCloudLibrary, type CloudRestoreAsset } from './RestoreCloudLibrary';
import {
  STORAGE_MODE_EVENT,
  migrationProgressLine,
  readMusicStorage,
  switchMusicStorage,
  type MusicStorageMode,
  type MusicStorageState,
} from './musicStorageMode';

/** The two choices, in the words the glossary settles (docs/glossary.md): what each one keeps
 * where. Nothing here says "move": a file on a device is never moved or deleted, and a song in the
 * cloud library is never deleted by switching. */
export const STORAGE_CHOICES: Record<MusicStorageMode, { name: string; about: string }> = {
  device: {
    name: 'On this device',
    about: 'Songs stay in the folders you choose on your devices. This browser reads and mixes them there, and nothing is uploaded.',
  },
  cloud: {
    name: 'Cloud storage',
    about: 'Songs you upload are kept privately in your cloud library and play on every device you sign in on. Songs in your folders stay on their device unless you upload them.',
  },
};

/** What switching does to the songs the account already has, said before (to On this device) and
 * after (to Cloud storage) the switch. */
export const SWITCH_WORDS = {
  toDeviceTitle: 'Stop uploading and keep new music on this device?',
  toDevice: 'Uploading stops, and any upload still running is cancelled. Songs already in your cloud library stay there and keep playing, and they still count toward your Cloud storage. Nothing is deleted. Afterwards you can save them to a folder on this device, and you can switch back at any time.',
  nowCloud: 'Cloud storage is on. Songs on your devices stay where they are. Upload the ones you want on every device from the Library: Add music, then Upload to your cloud library.',
  nowDevice: 'New music now stays on this device. Songs already in your cloud library are still there and still play.',
} as const;

/** The Music storage setting (ADR-0455/0465/0489), drawn as the rest of Account is: one card, a
 * row for each choice with what it means, and the choice in use marked. An account that cannot use
 * Cloud storage has no choice to make, so it is shown nothing (MusicStorageSection). */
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
  const [asking, setAsking] = useState(false);
  // what the switch made in this visit did, said once under the rows
  const [switched, setSwitched] = useState<MusicStorageMode | null>(null);
  const offline = useNeedsConnection();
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
      setSwitched(next.mode);
      onChanged(next);
    } catch (problem) {
      setError(errorText(problem) || 'Could not update where your music is kept.');
    } finally {
      setBusy(false);
    }
  };

  const row = (mode: MusicStorageMode) => {
    const choice = STORAGE_CHOICES[mode];
    const inUse = state.mode === mode;
    // On this device stops uploads that may be running, so it asks first; Cloud storage stops nothing
    const press = () => (mode === 'device' ? setAsking(true) : void choose('cloud'));
    return (
      <SettingsRow title={choice.name} about={choice.about}>
        {inUse
          ? <Badge tone="ok">In use</Badge>
          : <button type="button" disabled={busy || !!offline || (mode === 'cloud' && !state.can_use_cloud)} aria-busy={busy || undefined} onClick={press}>{`Switch to ${choice.name}`}</button>}
      </SettingsRow>
    );
  };

  return (
    <SettingsCard
      id="music-storage"
      title="Music storage"
      about="Where the songs you add are kept. Switching never deletes a file, on your devices or in your cloud library."
      busy={busy}
    >
      <div className="acct-rows" role="group" aria-label="Where your music is kept" data-mode={state.mode}>
        {row('device')}
        {row('cloud')}
      </div>
      {offline && <p className="needs-connection">{offline}</p>}
      {switched && !error && <Notice tone="ok">{switched === 'cloud' ? SWITCH_WORDS.nowCloud : SWITCH_WORDS.nowDevice}</Notice>}
      {progress && <Notice tone="info">{progress}</Notice>}
      {error && <Notice tone="danger" role="alert">{error}</Notice>}
      {asking && (
        <ConfirmDialog
          title={SWITCH_WORDS.toDeviceTitle}
          body={SWITCH_WORDS.toDevice}
          confirmLabel="Switch to On this device"
          cancelLabel="Keep Cloud storage"
          working="Switching…"
          onConfirm={() => choose('device')}
          onClose={() => setAsking(false)}
        />
      )}
    </SettingsCard>
  );
}

/** The page sizes asked for: the most each list route takes (`GET /api/assets` 100,
 * `GET /api/local-media/songs` 1,000). tests/test_phase3_storage_mode.py reads these two lines and
 * runs the same requests against the real routes, so a size the server refuses fails there. */
export const ASSET_PAGE = 100;
export const SONG_PAGE = 1000;

/** Each catalogue song's id by the fingerprint of its file, so a restored file is reported
 * against the song it is (the migration keeps one item per catalogue song). Read to the end: a
 * page that does not move the cursor on stops it. */
async function songIdsByFingerprint(api: Api, workspaceId: string): Promise<Map<string, number>> {
  const found = new Map<string, number>();
  let after = 0;
  for (;;) {
    const query: string = after === 0 ? `/local-media/songs?limit=${SONG_PAGE}` : `/local-media/songs?limit=${SONG_PAGE}&after=${after}`;
    const answer = await api<{ songs?: { id: number; content_sha256?: string | null }[]; next?: number | null }>(query, undefined, workspaceId);
    for (const song of answer.songs ?? []) {
      const print = song.content_sha256?.toLowerCase();
      if (print && !found.has(print)) found.set(print, song.id);
    }
    if (answer.next === undefined || answer.next === null || answer.next <= after) break;
    after = answer.next;
  }
  return found;
}

/** Every upload in the cloud library, read to the end (T-20261129-744e: the list once stopped at
 * 10,000, and asked for pages the server refuses). A cursor seen before stops it. */
async function fetchRestoreAssets(api: Api, workspaceId: string): Promise<CloudRestoreAsset[]> {
  const collected: CloudRestoreAsset[] = [];
  // a catalogue that cannot be read still lets the files be saved; they are just not reported
  const songs = await songIdsByFingerprint(api, workspaceId).catch(() => new Map<string, number>());
  const seen = new Set<string>();
  let cursor: string | null = null;
  for (;;) {
    const query: string = cursor ? `/assets?limit=${ASSET_PAGE}&cursor=${encodeURIComponent(cursor)}` : `/assets?limit=${ASSET_PAGE}`;
    const response: { assets: Asset[]; next_cursor?: string | null } = await api<{ assets: Asset[]; next_cursor?: string | null }>(query, undefined, workspaceId);
    for (const asset of response.assets ?? []) {
      if (!asset.sha256) continue;
      collected.push({
        assetId: asset.id,
        songId: songs.get(asset.sha256.toLowerCase()) ?? null,
        fileName: asset.name,
        sha256: asset.sha256,
        size: asset.size,
      });
    }
    if (!response.next_cursor || seen.has(response.next_cursor)) break;
    seen.add(response.next_cursor);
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
  // null until the uploads are read: the card never offers a run before it knows what to save
  const [restoreAssets, setRestoreAssets] = useState<CloudRestoreAsset[] | null>(null);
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

  const restoringNow = Boolean(
    state
    && state.mode === 'device'
    && state.migration?.target_mode === 'device'
    && state.migration?.status === 'active',
  );
  // once shown, the card stays for this visit: the run's last word is still there when the
  // account says every song is checked and the switch is done
  const [restoreSeen, setRestoreSeen] = useState(false);
  useEffect(() => { if (restoringNow) setRestoreSeen(true); }, [restoringNow]);
  const restoring = restoringNow || (restoreSeen && state?.mode === 'device');

  useEffect(() => {
    if (!restoring) return;
    let active = true;
    setRestoreAssets(null);
    setRestoreError('');
    void fetchRestoreAssets(api, workspaceId)
      .then((items) => {
        if (active) setRestoreAssets(items);
      })
      .catch((problem) => {
        if (active) setRestoreError(errorText(problem) || 'Could not load your cloud library songs to save.');
      });
    return () => { active = false; };
  }, [api, workspaceId, restoring]);

  if (!state) return null;
  // Music on devices only, with no Cloud storage to turn on: there is no choice to make, so no
  // setting is drawn (a control nobody can use). Songs still being saved back keep their panel.
  const choosable = state.can_use_cloud || state.mode === 'cloud';

  return (
    <>
      {choosable && (
        <MusicStorageSettings
          api={api}
          workspaceId={workspaceId}
          state={state}
          onChanged={(next) => {
            setState(next);
            onModeChanged?.();
          }}
        />
      )}
      {restoring && (
        restoreError ? (
          <Notice tone="danger" role="alert">{restoreError}</Notice>
        ) : restoreAssets === null ? (
          <Skeleton variant="rows" lines={3} label="Loading the songs in your cloud library" />
        ) : (
          <RestoreCloudLibrary
            api={api}
            workspaceId={workspaceId}
            modeRevision={state.revision}
            assets={restoreAssets}
            left={state.migration ? Math.max(0, state.migration.total - state.migration.verified) : 0}
            onProgress={(migration) => setState((now) => (now && now.revision === migration.mode_revision ? { ...now, migration } : now))}
          />
        )
      )}
    </>
  );
}
