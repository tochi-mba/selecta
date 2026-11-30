import { useCallback, useEffect, useMemo, useState } from 'react';
import { flagListed, useFlag } from '../../flags';
import { ConfirmDialog } from '../../ui/ConfirmDialog';
import type { Account, Api } from '../api';
import { RightsStatement } from '../RightsStatement';
import { agreeToRights, readUploadRights, type Request as RightsRequest, type UploadRights } from '../uploadConsent';
import { storageOf, UploadFacts, UploadLeftovers, UploadNext, UploadStorage, useLeftovers } from './UploadAside';
import { UploadBatch } from './UploadBatch';
import { AUDIO_KINDS, LIST_LIMIT } from './uploadFiles';
import { leftOutWords } from './uploadPageWords';
import { UploadPicker, usePageDrop, usePickers } from './UploadPicker';
import { addFiles, answerAttestation, bindUploads, clearRights, markSeen, scopeOf, useUploadRun } from './uploadRun';
import './uploadPage.css';

// Upload music (`cloud.upload_page`). The page opens on the way to add songs; chosen songs add up
// into one list; the run itself lives outside the page (uploadRun.ts), so it keeps going on other
// pages of SelectaDJ and this page only draws it.
//
// The first-upload statement keeps the rules it had (`cloud.move_to_cloud`, ADR-0489): a personal
// workspace agrees to the current wording once, before anything is sent, and the server refuses a
// plan without it. An organisation confirms its own statement for each batch (ADR-0449).

export type UploadPageProps = {
  api: Api;
  workspaceId: string;
  /** A business venue the songs are for; none for the member's own library. */
  venueId?: string;
  /** Why uploading is paused for this account (over its Cloud storage, say), or null. */
  blocked: string | null;
  onAccepted?: () => void;
  /** The member's account, for Cloud storage used and left. None inside an organisation. */
  account?: Account;
};

export function UploadPage({ api, workspaceId, venueId, blocked, onAccepted, account }: UploadPageProps) {
  const scope = scopeOf(workspaceId, venueId);
  // on every draw, so a run that outlives this page keeps the newest way to ask
  bindUploads(scope, { api, workspaceId, venueId, onAccepted });
  const run = useUploadRun(scope);
  const personal = !venueId;

  // the member is looking at how the last run went
  useEffect(() => { if (run.unseen) markSeen(scope); }, [run.unseen, scope]);

  // --- the first-upload statement (a personal workspace) ---
  const asksRights = useFlag('cloud.move_to_cloud') && flagListed('cloud.move_to_cloud');
  const rightsRequest = useMemo(() => ((path: string, init?: RequestInit) => api(path.replace(/^\/api(?=\/)/, ''), init, workspaceId)) as RightsRequest, [api, workspaceId]);
  const [read, setRead] = useState<UploadRights | null>(null);
  const [rightsKnown, setRightsKnown] = useState(!asksRights);
  const [changed, setChanged] = useState(false);
  useEffect(() => {
    if (!asksRights) { setRightsKnown(true); return undefined; }
    let live = true;
    setRightsKnown(false);
    // a failed read lets the upload go: a refused plan then shows the statement (rights_needed)
    void readUploadRights(rightsRequest).then((found) => { if (live) setRead(found.applies && !found.accepted ? found : null); }, () => undefined)
      .finally(() => { if (live) setRightsKnown(true); });
    return () => { live = false; };
  }, [asksRights, rightsRequest]);
  // what a refused start carried is the newest wording
  const statement = run.rights ?? read;
  const agree = async () => {
    if (!statement) return;
    const answer = await agreeToRights(rightsRequest, statement);
    setChanged(answer.changed);
    setRead(answer.changed ? answer.rights : null);
    clearRights(scope);
  };

  // --- adding songs ---
  const add = useCallback((files: File[]) => { addFiles(scope, files); }, [scope]);
  const pickers = usePickers(add, Boolean(blocked));
  const dragging = usePageDrop(add, Boolean(blocked));
  const leftovers = useLeftovers(api, workspaceId, scope, run.running);
  const storage = personal ? storageOf(account) : null;

  const listed = run.items.length > 0;
  const hold = blocked ?? (statement ? 'Agree to the upload statement above to start.' : !rightsKnown ? 'Checking your account. One moment.' : null);
  const note = leftOutWords(run.ignored, run.overflow, AUDIO_KINDS, LIST_LIMIT);
  const next = <UploadNext api={api} workspaceId={workspaceId} added={run.tally.added} links={personal} librarySongs={account?.usage?.library?.songs ?? null} />;

  return (
    <div className="up-page" data-venue={personal ? undefined : ''}>
      <div className="up-main">
        <UploadPicker pickers={pickers} compact={listed} disabled={blocked} note={note} links={personal} />
        {statement && <RightsStatement rights={statement} changed={changed} onAgree={agree} />}
        {listed && <UploadBatch run={run} scope={scope} storage={storage} hold={hold} links={personal} next={next} />}
      </div>
      <div className="up-side">
        {storage && <UploadStorage storage={storage} />}
        <UploadLeftovers leftovers={leftovers} pickers={pickers} disabled={Boolean(blocked)} />
        {/* an organisation's songs are shared, and its own pages say where they go */}
        {personal && <UploadFacts />}
      </div>
      {pickers.inputs}
      {dragging && (
        <div className="up-veil" aria-hidden="true">
          <p>Drop your music to add it</p>
        </div>
      )}
      {run.ask && (
        <ConfirmDialog
          title="Confirm the upload rights"
          body={run.ask.statement}
          confirmLabel="I confirm"
          cancelLabel="Don't upload"
          onConfirm={() => answerAttestation(scope, true)}
          onClose={() => answerAttestation(scope, false)}
        />
      )}
    </div>
  );
}
