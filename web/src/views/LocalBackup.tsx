import { errorText } from '../errors';
import { ChangeEvent, useEffect, useState } from 'react';
import { Action, Dialog } from '../ui/controls';
import { words } from '../copy';
import { answerWithin } from '../api';
import { BytesRequest, useBytes } from '../requestContext';

type Preview = {
  token: string;
  created_utc: string;
  counts: { songs: number; drafts: number; ratings: number };
  replaces: string;
  skips: string;
};
type BackupStatus = { pending_restart: boolean; rollback_available: boolean; problem?: string | null };

/** Backups are long by nature, so the buttons have no Action limit; this one is generous, so only a
 * local server that never answers frees them, with words that say so. */
const BACKUP_LIMIT_MS = 10 * 60_000;

async function askBackup(bytes: BytesRequest, path: string, init?: RequestInit): Promise<Response> {
  const response = await bytes('/backup' + path, init);
  if (!response.ok) {
    let message = 'Could not work with this backup.';
    try {
      const data = await response.json();
      if (typeof data.detail === 'string') message = data.detail;
    } catch { /* unavailable body */ }
    throw new Error(message);
  }
  return response;
}

/** Backups contain local paths and user history. Neither the ZIP nor its contents
 * are uploaded to any external service; the destination is the local Selecta API. */
export function LocalBackup() {
  // ADR-0462: bytes come through the injected source, the local server's own /api here
  const bytes = useBytes();
  const backupRequest = (path: string, init?: RequestInit) => askBackup(bytes, path, init);
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [chosen, setChosen] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [issue, setIssue] = useState('');
  const [notice, setNotice] = useState('');
  const [working, setWorking] = useState(false);

  useEffect(() => {
    let live = true;
    void backupRequest('/status').then((response) => response.json()).then((next: BackupStatus) => {
      if (live) setStatus(next);
    }).catch(() => { /* no status: the waiting and rollback lines stay hidden, and every action reports its own failure */ });
    return () => { live = false; };
  }, []);

  const download = async () => {
    setWorking(true); setIssue(''); setNotice('');
    try {
      const blob = await answerWithin(backupRequest('').then((response) => response.blob()), BACKUP_LIMIT_MS);
      const url = URL.createObjectURL(blob);
      try {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = 'selectadj-local-backup.zip';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      setNotice('Backup downloaded. Keep it somewhere safe. It contains your song paths and preferences, but not your audio.');
    } catch (error) {
      setIssue(errorText(error));
      return false; // reported here, so the button draws no tick
    } finally { setWorking(false); }
  };

  const selectFile = (event: ChangeEvent<HTMLInputElement>) => {
    setChosen(event.target.files?.[0] ?? null);
    setPreview(null); setIssue(''); setNotice('');
  };

  const inspect = async () => {
    if (!chosen) return;
    setWorking(true); setIssue(''); setPreview(null);
    try {
      setPreview(await answerWithin(backupRequest('/preview', {
        method: 'POST', headers: { 'content-type': 'application/zip' }, body: chosen,
      }).then((response) => response.json() as Promise<Preview>), BACKUP_LIMIT_MS));
    } catch (error) { setIssue(errorText(error)); return false; }
    finally { setWorking(false); }
  };

  const confirm = async () => {
    if (!chosen || !preview) return;
    setWorking(true); setIssue('');
    try {
      // a staging that lands after the limit still says a restore is waiting, read from the server
      await answerWithin(backupRequest('/stage', {
        method: 'POST',
        headers: { 'content-type': 'application/zip', 'x-backup-token': preview.token },
        body: chosen,
      // a status that will not read leaves the waiting restore set just below
      }), BACKUP_LIMIT_MS, () => void backupRequest('/status').then((response) => response.json()).then(setStatus).catch(() => {}));
      setStatus((current) => ({ pending_restart: true, rollback_available: current?.rollback_available ?? false }));
      setNotice(words().restorePrepared);
      setChosen(null); setPreview(null);
    } catch (error) {
      setIssue(errorText(error));
      setPreview(null); // stale archive or edited file must be checked again
      return false;
    } finally { setWorking(false); }
  };

  return <section className="panel stack">
    <h2>Local data backup</h2>
    <p>Save your library records, drafts, feedback and preferences in a verified ZIP. Original music, audio caches and exports are not included; keep those files separately.</p>
    <Action working="Preparing download…" disabled={working} limit={0} run={download}>Download a backup</Action>
    {status?.pending_restart && <p className="warn" role="status">A validated restore is waiting for a restart. No running data has been replaced yet.</p>}
    {status?.rollback_available && <p className="hint">A pre-restore database rollback is preserved locally.</p>}
    {status?.problem && <p className="warn" role="alert">Restore was not applied: {status.problem}. Your current database has been kept.</p>}
    <h3>Restore a backup</h3>
    <p className="hint">Restoring replaces the current local database at the next restart. It cannot reconstruct music files that have moved or vanished.</p>
    <label>Choose a SelectaDJ backup ZIP
      <input type="file" accept=".zip,application/zip" onChange={selectFile} disabled={working} />
    </label>
    {/* MP-0293-06: `waiting`, not `disabled`, so the button keeps focus while it checks and the
        preview dialog can hand focus back to it on Cancel */}
    {chosen && <Action waiting={working} working="Checking archive…" limit={0} run={inspect}>Validate and preview restore</Action>}
    {issue && <p className="warn" role="alert">{issue}</p>}
    {notice && <p role="status">{notice}</p>}
    {preview && <Dialog title="Replace local data on next restart?" onClose={() => setPreview(null)}
      footer={<>
        <button onClick={() => setPreview(null)}>Cancel - keep current data</button>
        <Action className="primary" working="Preparing restore…" disabled={working} limit={0} run={confirm}>Confirm staged restore</Action>
      </>}>
      <p>Archive date: {preview.created_utc}</p>
      <p>This archive contains {preview.counts.songs} songs, {preview.counts.drafts} drafts, and {preview.counts.ratings} ratings.</p>
      <p><b>Will replace:</b> {preview.replaces}.</p>
      <p><b>Will not replace:</b> {preview.skips}.</p>
      <p className="warn">Your currently saved drafts, feedback and library records will be replaced after you restart the app. Original audio files remain untouched. Keep a fresh backup of your current data before proceeding.</p>
    </Dialog>}
  </section>;
}
