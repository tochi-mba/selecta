import { errorText } from '../errors';
import type { Request as RightsRequest } from '../api';
import { ChangeEvent, CSSProperties, DragEvent, ReactNode, useCallback, useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { displayNames } from '../media/importer';
import { isPlaceholderArtist } from '../media/songMatch';
import { readFileTags } from '../media/tags';
import { feelOn, feelParts, onFeelChange } from '../feel/root';
import { flagListed, useFlag } from '../flags';
import { Icon } from '../ui/Icon';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { countOf, Truncate } from '../ui/format';
import type { Account, Api } from './api';
import { completeOutcome, completeStatusWords, uploadSummary, UploadResult, withUnreached } from './libraryState';
import { settledCheck } from './uploadChecks';
import { fileSha256, resumableFor, sendParts, unfinishedUploads, UploadEntry, UploadSession, UploadStatus } from './uploadParts';
import { UnfinishedUploads } from './UnfinishedUploads';
import { RightsStatement } from './RightsStatement';
import { agreeToRights, readUploadRights, rightsAsked, type UploadRights } from './uploadConsent';
import { UploadPage } from './uploadPage/UploadPage';
import { memberWords } from './uploadPage/uploadPageWords';

type Item = UploadResult;

// Add music: choose files, upload them in parts, and carry on an unfinished upload after a
// refresh by choosing the same file again. While the account is over its storage limit the
// panel says why and uploading waits (`blocked`); the server refuses it anyway.
//
// `perFile` (`cloud.library_states`, ADR-0421 AV-0421-03): every chosen file ends with its own
// outcome (added, already there, skipped, needs attention, not uploaded), one file's failure
// doesn't stop the rest, and the closing message counts them instead of one "Upload finished".

type UploadsPanelProps = {
  api: Api;
  workspaceId: string;
  setError: (value: string) => void;
  setNotice: (value: string) => void;
  blocked: string | null;
  onAccepted?: () => void;
  perFile?: boolean;
  /** A business venue the files are for (ADR-0448 per-venue storage); none for the whole library. */
  venueId?: string;
  /** cloud.page_layout: what goes beside the files on a wide screen (the storage meter); given, the
   * panel is two columns, with what happens to uploads and the unfinished ones on the right. */
  side?: ReactNode;
  /** cloud.upload_page: the member's account, for Cloud storage used and left beside the list. */
  account?: Account;
};

/** Upload music. With `cloud.upload_page` on (and named as on by the account, since the page is
 * new work that sends), it is the page in uploadPage/UploadPage.tsx; off, the earlier panel below,
 * exactly as it was. */
export function UploadsPanel(props: UploadsPanelProps) {
  const fresh = useFlag('cloud.upload_page') && flagListed('cloud.upload_page');
  if (fresh) return <UploadPage api={props.api} workspaceId={props.workspaceId} venueId={props.venueId} blocked={props.blocked} onAccepted={props.onAccepted} account={props.account} />;
  return <EarlierUploadsPanel {...props} />;
}

function EarlierUploadsPanel({ api, workspaceId, setError, setNotice, blocked, onAccepted, perFile = true, venueId, side }: UploadsPanelProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState('');
  const [items, setItems] = useState<Item[]>([]);
  const [unfinished, setUnfinished] = useState<UploadSession[]>([]);
  // A duplicate's question waits for an answer in the shared dialog, never the browser's own prompt.
  const [question, setQuestion] = useState<string | null>(null);
  const answer = useRef<((keep: boolean) => void) | null>(null);
  const ask = (name: string) => new Promise<boolean>((resolve) => {
    answer.current = resolve;
    setQuestion(name);
  });
  const answered = (keep: boolean) => {
    const resolve = answer.current;
    answer.current = null;
    setQuestion(null);
    resolve?.(keep);
  };
  const [rights, setRights] = useState<string | null>(null);
  const rightsAnswer = useRef<((yes: boolean) => void) | null>(null);
  const askRights = (statement: string) => new Promise<boolean>((resolve) => {
    rightsAnswer.current = resolve;
    setRights(statement);
  });
  const answeredRights = (yes: boolean) => {
    const resolve = rightsAnswer.current;
    rightsAnswer.current = null;
    setRights(null);
    resolve?.(yes);
  };
  // cloud.move_to_cloud: a workspace that is not a business agrees to the upload statement once,
  // before its first upload; the plan is refused without it (409 rights_needed)
  const asksRights = useFlag('cloud.move_to_cloud') && flagListed('cloud.move_to_cloud');
  const rightsRequest = useMemo(() => ((path: string, init?: RequestInit) => api(path.replace(/^\/api(?=\/)/, ''), init, workspaceId)) as RightsRequest, [api, workspaceId]);
  const [statement, setStatement] = useState<UploadRights | null>(null);
  // Start upload waits for the answer, so a first upload never races the statement
  const [rightsKnown, setRightsKnown] = useState(!asksRights);
  const [statementChanged, setStatementChanged] = useState(false);
  useEffect(() => {
    if (!asksRights) { setRightsKnown(true); return undefined; }
    let live = true;
    setRightsKnown(false);
    // a failed read lets the upload go: a refused plan then shows the statement (rights_needed)
    void readUploadRights(rightsRequest).then((found) => { if (live) setStatement(found.applies && !found.accepted ? found : null); }, () => undefined)
      .finally(() => { if (live) setRightsKnown(true); });
    return () => { live = false; };
  }, [asksRights, rightsRequest]);
  const agree = async () => {
    if (!statement) return;
    const answer = await agreeToRights(rightsRequest, statement);
    setStatementChanged(answer.changed);
    setStatement(answer.changed ? answer.rights : null);
  };
  const selected = useCallback((event: ChangeEvent<HTMLInputElement>) => setFiles(Array.from(event.target.files ?? [])), []);
  // The drop zone always takes the files dropped on it (the browser never opens them instead), the
  // same way the picker does. Only the look of a file dragged over it (lifted, with a lit edge)
  // waits for a part of the feel to be on.
  const feeling = useSyncExternalStore(onFeelChange, () => feelParts().length > 0, () => false);
  const moving = useSyncExternalStore(onFeelChange, () => feelOn('motion'), () => false);
  const [dragging, setDragging] = useState(false);
  const carriesFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files');
  const dragOver = (event: DragEvent<HTMLLabelElement>) => {
    if (!carriesFiles(event)) return;
    // taken even while blocked, or the drop never reaches this zone and the browser opens the file
    event.preventDefault();
    if (blocked) { event.dataTransfer.dropEffect = 'none'; return; }
    if (feeling && !dragging) setDragging(true);
  };
  const dragLeave = (event: DragEvent<HTMLLabelElement>) => {
    // leaving for a child of the zone is not leaving the zone
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
    setDragging(false);
  };
  const dropped = (event: DragEvent<HTMLLabelElement>) => {
    setDragging(false);
    if (!carriesFiles(event)) return;
    // a blocked zone still keeps the browser from opening the file, but takes nothing
    event.preventDefault();
    if (blocked) return;
    setFiles(Array.from(event.dataTransfer.files ?? []));
  };

  const loadUnfinished = useCallback(async () => {
    try { setUnfinished(await unfinishedUploads(api, workspaceId)); } catch { /* the list is a convenience */ }
  }, [api, workspaceId]);
  useEffect(() => { void loadUnfinished(); }, [loadUnfinished]);

  const send = async (file: File, session: UploadSession, name: string, next: Item[]) => {
    try {
      const sent = await sendParts(api, workspaceId, file, session, (done, total, resumedFrom) => {
        setProgress(resumedFrom > 0
          ? `Carrying on ${file.name}: part ${Math.min(done + 1, total)} of ${total} (${resumedFrom} already uploaded)`
          : `Uploading ${file.name}: part ${Math.min(done + 1, total)} of ${total}`);
      });
      // storage.upload_check_worker: SelectaDJ checks the file it received before it is kept
      if (sent.status === 'checking') setProgress(`Checking ${file.name}`);
      const result = await settledCheck(api, workspaceId, session.id, sent);
      next.push(perFile
        ? { name, status: completeStatusWords(result.status), detail: result.error ?? undefined, outcome: completeOutcome(result.status) }
        : { name, status: result.status === 'accepted' ? 'Upload accepted' : result.status, detail: result.error ?? undefined });
      if (result.status === 'accepted') onAccepted?.();
    } catch (problem) {
      next.push({ name, status: 'Needs attention', detail: errorText(problem), outcome: 'failed' });
    }
  };

  const begin = async () => {
    if (!files.length || blocked || statement || !rightsKnown) return;
    setUploading(true); setError(''); setNotice(''); setItems([]);
    const next: Item[] = [];
    const chosen = files.map((file) => file.name);
    try {
      const pending = await unfinishedUploads(api, workspaceId).catch(() => [] as UploadSession[]);
      const fresh: { file: File; spec: { name: string; size: number; content_type?: string; sha256: string; title?: string; artist?: string } }[] = [];
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        setProgress(`Checking ${index + 1} of ${files.length}`);
        const digest = await fileSha256(file);
        const earlier = resumableFor(pending, { size: file.size, sha256: digest });
        if (earlier) {
          await send(file, earlier, file.name, next);
          setItems([...next]);
        } else {
          // Fall back to filename parsing when embedded audio tags cannot be read.
          const tags = await readFileTags(file).catch(() => null);
          const named = displayNames(tags ?? {}, file.name);
          const meta = !isPlaceholderArtist(named.artist) ? { title: named.title, artist: named.artist } : {};
          fresh.push({ file, spec: { name: file.name, size: file.size, content_type: file.type || undefined, sha256: digest, ...meta } });
        }
      }
      if (fresh.length) {
        const plan = (headers?: Record<string, string>) => api<{ uploads: UploadEntry[] }>('/uploads/plan', { method: 'POST', body: JSON.stringify({ files: fresh.map((item) => item.spec), ...(venueId ? { venue_id: venueId } : {}) }), headers }, workspaceId);
        let planned: { uploads: UploadEntry[] };
        try {
          planned = await plan();
        } catch (problem) {
          // cloud.move_to_cloud: the workspace has not agreed to the current statement yet
          const asked = rightsAsked(problem);
          if (asked) { setStatement(asked); throw new Error('Agree to the upload statement above, then start the upload again.'); }
          // A business organisation asks for the upload rights statement first
          // (ADR-0449): confirm it for this batch, then plan again naming the batch.
          const detail = attestationAsked(problem);
          if (!detail || !(await askRights(detail.statement))) throw problem;
          const batch = await api<{ batch_id: string }>('/business/uploads/attestation', { method: 'POST', body: JSON.stringify({ file_count: fresh.length, statement_version: detail.statement_version, attested: true }) }, workspaceId);
          planned = await plan({ 'X-Upload-Batch': batch.batch_id });
        }
        const batchSessionIds = new Set(
          planned.uploads.map((item) => item.session?.id).filter((id): id is string => Boolean(id)),
        );
        const one = async (entry: UploadEntry) => {
          if (entry.refused) { next.push({ name: entry.name, status: 'Skipped', detail: entry.refused, outcome: 'skipped' }); return; }
          let session = entry.session;
          const file = fresh[entry.index]?.file;
          if (!session || !file) {
            if (perFile) next.push({ name: entry.name, status: 'Needs attention', detail: 'SelectaDJ couldn’t start this upload. Choose the file again to try once more.', outcome: 'failed' });
            return;
          }
          if (entry.duplicate_of && !(await ask(entry.name))) {
            await api(`/uploads/${session.id}`, { method: 'DELETE' }, workspaceId);
            next.push({ name: entry.name, status: 'Skipped', detail: 'A matching copy is already in your library.', outcome: 'skipped' });
            setItems([...next]);
            return;
          }
          if (entry.same_as) {
            await api(`/uploads/${session.id}`, { method: 'DELETE' }, workspaceId);
            if (entry.same_song || batchSessionIds.has(entry.same_as)) {
              next.push({ name: entry.name, status: 'Already in your library', detail: 'This file matches another upload in this batch.', outcome: 'already' });
              setItems([...next]);
              return;
            }
            const resumed = await api<UploadStatus>(`/uploads/${entry.same_as}`, {}, workspaceId);
            if (resumed.upload.status === 'accepted') {
              next.push({ name: entry.name, status: 'Already in your library', detail: 'This file matches another upload in this batch.', outcome: 'already' });
              setItems([...next]);
              return;
            }
            session = { ...session, id: entry.same_as, status: resumed.upload.status };
          }
          await send(file, session, entry.name, next);
          setItems([...next]);
        };
        for (const entry of planned.uploads) {
          if (!perFile) { await one(entry); continue; }
          // One file's trouble (a refused cancel, a lost status) is that file's outcome only.
          try { await one(entry); } catch (problem) {
            next.push({ name: entry.name, status: 'Needs attention', detail: errorText(problem), outcome: 'failed' });
            setItems([...next]);
          }
        }
      }
      if (perFile) {
        const all = withUnreached(next, chosen, 'SelectaDJ didn’t get to this file. Choose it again to upload it.');
        setItems(all);
        setNotice(uploadSummary(all).text);
      } else {
        setItems([...next]);
        setNotice('Upload finished. If anything was interrupted, choose the same file again to carry on.');
      }
    } catch (problem) {
      setError(errorText(problem));
      if (perFile) {
        // The batch stopped (the plan itself was refused, say): every file still gets its line.
        const all = withUnreached(next, chosen, `Not uploaded: ${errorText(problem)}`);
        setItems(all);
        setNotice(uploadSummary(all).text);
      }
    }
    finally { setUploading(false); setProgress(''); void loadUnfinished(); }
  };

  const aboutId = useId();
  const about = 'Files transfer directly to private object storage. SelectaDJ checks the actual audio format, file size and duration before accepting an upload.';
  const blockedLine = blocked && <p className="cloud-inline-error" role="status">{blocked}</p>;
  const unfinishedList = <UnfinishedUploads api={api} workspaceId={workspaceId} sessions={unfinished} onChanged={() => void loadUnfinished()} />;
  const drop = (
    <label className={`cloud-drop${blocked ? ' disabled' : ''}`} data-lift={feeling && !blocked ? '' : undefined} data-drag={dragging || undefined} onDragOver={dragOver} onDragLeave={dragLeave} onDrop={dropped}>
      <input type="file" multiple disabled={Boolean(blocked)} accept="audio/*,.aiff,.aif,.flac,.mp3,.m4a,.wav,.ogg,.opus" onChange={selected} />
      <span className="cloud-drop-icon"><Icon name="plus" size="hero" /></span>
      <strong>{files.length ? `${countOf(files.length, 'file')} selected` : 'Choose music files'}</strong>
      <small>MP3, FLAC, WAV, AIFF, M4A, AAC and Ogg audio</small>
    </label>
  );
  const rightsFirst = statement && <RightsStatement rights={statement} changed={statementChanged} onAgree={agree} />;
  const actions = (
    <div className="cloud-upload-actions">
      <button className="primary" disabled={!files.length || uploading || Boolean(blocked) || Boolean(statement) || !rightsKnown} onClick={() => void begin()}>{uploading ? 'Uploading…' : 'Start upload'}</button>
      {progress && <span role="status">{progress}</span>}
    </div>
  );
  // each file's line arrives as its upload ends, and an accepted one ticks (feel motion only)
  const results = items.length > 0 && <ul className="cloud-upload-list" aria-label={perFile ? 'Each file’s result' : undefined} data-stagger={moving || undefined}>{items.map((item, index) => <li key={`${item.name}-${index}`} data-outcome={perFile ? item.outcome : undefined} style={moving ? ({ '--i': index } as CSSProperties) : undefined}><Truncate text={item.name} /><b>{moving && item.outcome === 'added' && <UploadTick />}{item.status}</b>{item.detail && <small>{memberWords(item.detail)}</small>}</li>)}</ul>;
  return (
    <section className="cloud-upload-panel" data-columns={side ? '' : undefined}>
      {side ? (
        <>
          <div className="cloud-upload-main">
            <div className="cloud-upload-intro"><p className="cloud-eyebrow">Private library</p><h2>Add your tracks</h2></div>
            {blockedLine}{rightsFirst}{drop}{actions}{results}
          </div>
          <div className="cloud-upload-side">
            {side}
            <section className="cloud-upload-about" aria-labelledby={aboutId}><h3 id={aboutId}>What happens to uploads</h3><p>{about}</p></section>
            {unfinishedList}
          </div>
        </>
      ) : (
        <>
          <div className="cloud-upload-intro"><p className="cloud-eyebrow">Private library</p><h2>Add your tracks</h2><p>{about}</p></div>
          {blockedLine}{unfinishedList}{rightsFirst}{drop}{actions}{results}
        </>
      )}
      {rights !== null && (
        <ConfirmDialog
          title="Confirm the upload rights"
          body={rights}
          confirmLabel="I confirm"
          cancelLabel="Don't upload"
          onConfirm={() => answeredRights(true)}
          onClose={() => answeredRights(false)}
        />
      )}
      {question !== null && (
        <ConfirmDialog
          title={`Keep another copy of ${question}?`}
          body={`${question} is already in your library. Another copy uses more of your Cloud storage.`}
          confirmLabel="Keep another copy"
          cancelLabel="Skip this file"
          onConfirm={() => answered(true)}
          onClose={() => answered(false)}
        />
      )}
    </section>
  );
}

/** The tick an accepted file's line draws once (.feel-tick). Decoration: the words say "accepted". */
function UploadTick() {
  return <svg className="cloud-upload-tick" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path className="feel-tick" pathLength={1} d="M5 12.5l4.5 4.5L19 7.5" /></svg>;
}

/** The upload rights statement a business organisation asks for, from a refused plan. */
export function attestationAsked(problem: unknown): { statement: string; statement_version: string } | null {
  const value = (problem ?? {}) as { code?: string; payload?: unknown };
  const payload = (value.payload ?? {}) as { detail?: unknown };
  const detail = (payload.detail ?? payload) as { code?: string; statement?: unknown; statement_version?: unknown };
  const code = value.code ?? detail.code;
  if (code !== 'upload_attestation_required' || typeof detail.statement !== 'string' || typeof detail.statement_version !== 'string') return null;
  return { statement: detail.statement, statement_version: detail.statement_version };
}
