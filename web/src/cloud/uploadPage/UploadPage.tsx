import type { Request as RightsRequest } from '../../api';
import { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { flagListed, useFlag } from '../../flags';
import { ConfirmDialog } from '../../ui/ConfirmDialog';
import { Meter } from '../../ui/Meter';
import type { Account, Api } from '../api';
import { RightsStatement } from '../RightsStatement';
import { agreeToRights, readUploadRights, type UploadRights } from '../uploadConsent';
import { Icon } from '../../ui/Icon';
import { storageOf, UploadFacts, UploadLeftovers, UploadNext, UploadStorage, useLeftovers } from './UploadAside';
import { carryOnShown, phaseOf, UploadBatch } from './UploadBatch';
import { resumes } from './uploadCopies';
import { AUDIO_KINDS, LIST_LIMIT } from './uploadFiles';
import { carryOnCount, carryOnLabel, carryOnWords, countWords, ELSEWHERE_ADD, elsewhereWords, foundWords, leftOutWords } from './uploadPageWords';
import { UploadPicker, usePageDrop, usePickers, type Pickers } from './UploadPicker';
import { runBytesOf } from './uploadStages';
import { UploadPipeline, usePipeline } from './UploadPipeline';
import { useReadiness } from './uploadReadiness';
import { addSongs, answerAttestation, bindUploads, carryOn, clearRights, markSeen, takeOver, useUploadRun } from './uploadRun';
import { scopeOf, type RunSnapshot } from './uploadRunState';
import { type Chosen } from './uploadHandles';
import type { Elsewhere } from './uploadRunState';
import './uploadPage.css';

// Upload music (`cloud.upload_page`). The page opens on the way to add songs; chosen songs add up
// into one list; the run itself lives outside the page (uploadRun.ts), so it keeps going on other
// pages of SelectaDJ and this page only draws it.
//
// The first-upload statement keeps the rules it had (`cloud.move_to_cloud`, ADR-0489): a personal
// workspace agrees to the current wording once, before anything is sent, and the server refuses a
// plan without it. An organisation confirms its own statement for each batch (ADR-0449).

type UploadPageProps = {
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

/** Another tab of this browser has the upload list (`cloud.upload_keeps_going`): how it is doing
 * there, and one press to move it here. */
function UploadElsewhere({ state, scope }: { state: Elsewhere; scope: string }) {
  const titleId = useId();
  const [moving, setMoving] = useState<'no' | 'asking' | 'failed'>('no');
  const said = elsewhereWords(state);
  const move = () => {
    setMoving('asking');
    void takeOver(scope).then((moved) => setMoving(moved ? 'no' : 'failed'));
  };
  return (
    <section className="up-card up-elsewhere" aria-labelledby={titleId}>
      <div className="up-batch-head">
        <div className="up-batch-words">
          <h2 className="up-title" id={titleId}>{said.title}</h2>
          <p className="up-lead">{said.lead}</p>
        </div>
        <div className="up-batch-actions">
          <button type="button" className="primary" disabled={moving === 'asking'} onClick={move}>{moving === 'asking' ? 'Moving it here' : 'Use this tab instead'}</button>
        </div>
      </div>
      {state.running && state.total > 0 && (
        <Meter label="Uploaded in the other tab" value={state.doneBytes} max={Math.max(state.bytes, 1)} valueText={countWords(state)} />
      )}
      {moving === 'failed' && <p className="up-note" data-tone="warn" role="status">The other tab did not let go. Close it, or stop the upload there, then try again.</p>}
    </section>
  );
}

/** Kept songs wait for the browser's OK to be read again (`cloud.upload_resume`): one press, at the
 * top of the page, asks once for every kept file and folder and carries on. A refusal leaves them
 * waiting for another press; choosing the same songs again is offered only then, second. */
function UploadCarryOn({ run, scope, hold, pickers }: { run: RunSnapshot; scope: string; hold: string | null; pickers: Pickers }) {
  const titleId = useId();
  const said = carryOnWords(Boolean(run.asking), Boolean(run.notAllowed));
  const count = carryOnCount(run);
  return (
    <section className="up-card up-carry" aria-labelledby={titleId} data-tone={run.notAllowed ? 'warn' : undefined}>
      <div className="up-batch-head">
        <div className="up-batch-words">
          <h2 className="up-title" id={titleId}>{said.title}</h2>
          <p className="up-lead" role="status">{said.lead}</p>
        </div>
        <div className="up-batch-actions">
          <button type="button" className="primary" disabled={Boolean(hold) || Boolean(run.asking) || count <= 0} onClick={() => { void carryOn(scope); }}>
            <Icon name="play" size="toolbar" />{carryOnLabel(count)}
          </button>
          {/* named apart from "Add more songs" below, which chooses new songs with the same pickers */}
          {run.notAllowed && !run.asking && <button type="button" onClick={pickers.openFiles}>Choose them again</button>}
          {run.notAllowed && !run.asking && pickers.folders && <button type="button" onClick={pickers.openFolder}>Choose their folder</button>}
        </div>
      </div>
      {hold && <p className="up-note" data-tone="warn" role="status"><Icon name="warning" size="toolbar" /><span>{hold}</span></p>}
    </section>
  );
}

export function UploadPage({ api, workspaceId, venueId, blocked, onAccepted, account }: UploadPageProps) {
  const scope = scopeOf(workspaceId, venueId);
  // on every draw, so a run that outlives this page keeps the newest way to ask
  bindUploads(scope, { api, workspaceId, venueId, onAccepted });
  const run = useUploadRun(scope);
  const personal = !venueId;
  // once a run has begun, it is drawn as songs on their way in (`cloud.upload_pipeline`), and with
  // the cloud studio the page follows each added song until it is ready to mix
  const pipeline = usePipeline();
  const studio = useFlag('cloud.hosted_render') && flagListed('cloud.hosted_render') && personal;
  const book = useReadiness({ api, workspaceId, scope, items: run.items, on: pipeline && studio });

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
  const [refused, setRefused] = useState(false);
  // what choosing songs again found in a kept list, said until the next choice (cloud.upload_resume)
  const [found, setFound] = useState('');
  const add = useCallback((chosen: Chosen[], skipped = 0) => {
    void addSongs(scope, chosen, skipped).then((added) => {
      setRefused(Boolean(added.elsewhere));
      setFound(resumes() && added.found ? foundWords(added.found, added.left ?? 0) : '');
    });
  }, [scope]);
  const elsewhere = run.elsewhere ?? null;
  const pickers = usePickers(add, Boolean(blocked) || Boolean(elsewhere));
  const dragging = usePageDrop(add, Boolean(blocked) || Boolean(elsewhere));
  // a list that comes back after a reload names its songs' uploads once it is read, which can be
  // after the page asked the server: they are never listed as uploads that did not finish
  const leftovers = useLeftovers(api, workspaceId, scope, run.running, resumes() ? run.kept : undefined);
  const storage = personal ? storageOf(account) : null;
  // songs waiting that match an upload the server holds open only carry on: their Cloud storage
  // is set aside already, so the will-it-fit sum leaves them out (T-20261129-fd56)
  const carrying = useMemo(() => {
    if (!leftovers.all.length) return { bytes: 0, count: 0 };
    const open = new Set(leftovers.all.map((session) => `${session.name}\0${session.size}`));
    let bytes = 0;
    let count = 0;
    for (const item of run.items) if (item.state === 'waiting' && open.has(`${item.name}\0${item.size}`)) { bytes += item.size; count += 1; }
    return { bytes, count };
  }, [leftovers.all, run.items]);

  const listed = run.items.length > 0;
  const hold = blocked ?? (statement ? 'Agree to the upload statement above to start.' : !rightsKnown ? 'Checking your account. One moment.' : null);
  // with the pipeline the list takes everything chosen, so nothing is ever left out for room
  const note = refused && elsewhere ? ELSEWHERE_ADD : [found, leftOutWords(run.ignored, pipeline ? 0 : run.overflow, AUDIO_KINDS, LIST_LIMIT)].filter(Boolean).join(' ');
  const phase = phaseOf(run);
  const piped = pipeline && listed && phase !== 'ready' && phase !== 'kept' ? phase : null;
  const next = <UploadNext api={api} workspaceId={workspaceId} added={run.tally.added} links={personal} librarySongs={account?.usage?.library?.songs ?? null} />;

  return (
    <div className="up-page" data-venue={personal ? undefined : ''}>
      <div className="up-main">
        {carryOnShown(run) && <UploadCarryOn run={run} scope={scope} hold={hold} pickers={pickers} />}
        {/* the list is another tab's: that tab is the place to add to it, until it moves here */}
        {elsewhere && !listed ? <UploadElsewhere state={elsewhere} scope={scope} />
          // the pipeline has its own Add more, so the way to add songs folds into it
          : !piped && <UploadPicker pickers={pickers} compact={listed} disabled={blocked} note={note} links={personal} />}
        {statement && <RightsStatement rights={statement} changed={changed} onAgree={agree} />}
        {piped && <UploadPipeline run={run} scope={scope} phase={piped} hold={hold} links={personal} pickers={pickers} book={book} note={note} addDisabled={Boolean(blocked) || Boolean(elsewhere)} />}
        {listed && !piped && <UploadBatch run={run} scope={scope} storage={storage} hold={hold} links={personal} next={next} pickers={pickers} carrying={carrying} />}
      </div>
      <div className="up-side">
        {storage && <UploadStorage storage={storage} run={pipeline && listed ? runBytesOf(run.items) : undefined} />}
        {/* the other tab's uploads on their way are not ones that did not finish */}
        {!elsewhere && <UploadLeftovers leftovers={leftovers} pickers={pickers} disabled={Boolean(blocked)} />}
        {/* an organisation's songs are shared, and its own pages say where they go */}
        {/* once songs are listed the pipeline says all of this about them, as it happens */}
        {personal && !(pipeline && listed) && <UploadFacts />}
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
