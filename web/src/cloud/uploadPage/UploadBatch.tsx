import { sizeWords } from '../../ui/amounts';
import { ReactNode, useId, useState } from 'react';
import { LinkIfThere } from '../../shell/PageLink';
import { Icon } from '../../ui/Icon';
import { Meter } from '../../ui/Meter';
import { browserPacing } from '../cloudUploadPacing';
import { MANAGE_STORAGE_PATH } from '../OverQuota';
import type { Storage } from './UploadAside';
import { answerNotifications, mayOfferNotifications } from './uploadAway';
import { copiesHere, resumes } from './uploadCopies';
import { keepsHandles } from './uploadHandles';
import { keepsGoing } from './uploadKeep';
import { UploadList } from './UploadList';
import { awayWords, countWords, fitWords, headline, keptWords, paceWords, reloadWords, restWords, songs, stallWords } from './uploadPageWords';
import type { Pickers } from './UploadPicker';
import { answerDuplicates, carryOn, clearList, clearSettled, retryFailed, stopUploads } from './uploadRun';
import { type RunSnapshot } from './uploadRunState';
import { isUnkept } from './uploadRunState';

/** A batch this big takes long enough that being told when it ends is worth offering. */
export const WORTH_TELLING = { songs: 20, bytes: 500_000_000 };

export type Phase = 'running' | 'kept' | 'ready' | 'stopped' | 'done';

/** Where a run is: going, kept from an earlier visit, not started, stopped with songs to go, or done. */
export function phaseOf(run: RunSnapshot): Phase {
  const { tally } = run;
  const begun = tally.settled + tally.failed + tally.stopped > 0;
  const kept = !run.running && Boolean(run.kept) && tally.away > 0;
  return run.running ? 'running' : kept ? 'kept' : !begun ? 'ready' : tally.toGo + tally.stopped > 0 ? 'stopped' : 'done';
}

/** The one offer of a notification when a long upload ends or needs the member: from a press, and
 * only while the browser has not been answered (uploadAway.ts sends it). */
export function NotifyOffer() {
  const [shown, setShown] = useState(mayOfferNotifications);
  if (!shown) return null;
  const answer = (yes: boolean) => { setShown(false); void answerNotifications(yes); };
  return (
    <div className="up-note up-notify" data-tone="info" role="group" aria-label="Notification when uploads finish">
      <Icon name="bell" size="toolbar" />
      <p>This will take a while. Get a notification when it finishes or needs you, even with SelectaDJ out of sight?</p>
      <button type="button" onClick={() => answer(true)}>Notify me</button>
      <button type="button" className="quiet" onClick={() => answer(false)}>No thanks</button>
    </div>
  );
}

/** Kept songs wait for the browser's OK, so the one Carry on uploading button sits at the top of
 * Upload music and in the line above every page (`cloud.upload_resume`); the cards below do not
 * offer a second. */
export function carryOnShown(run: RunSnapshot): boolean {
  return resumes() && run.tally.awayAsk > 0 && !run.elsewhere;
}

/** How a running upload speaks of leaving the tab: a browser that keeps handles, or copies on the
 * device, carries on after a reload with nothing chosen again. */
export function leavingWords(): string {
  return awayWords({ phone: browserPacing.phone(), keepsFiles: keepsHandles() || copiesHere() });
}

/** Names listed behind the reload note's disclosure, then "and N more". */
const RELOAD_NAMES = 100;

/** The songs a reload would ask for again, named, where the device has no room to keep a copy of
 * each (`cloud.upload_resume`, uploadCopies.ts). Nothing while every song has one coming. */
export function UploadReloadNote({ run }: { run: RunSnapshot }) {
  const titleId = useId();
  if (!copiesHere() || run.copies !== 'short' || run.tally.unkept <= 0 || run.elsewhere) return null;
  const names = run.items.filter(isUnkept);
  const said = reloadWords(run.tally.unkept);
  const one = names.length === 1;
  return (
    <section className="up-problem up-reload" data-tone="info" aria-labelledby={titleId}>
      <Icon name="folder" size="toolbar" />
      <div className="up-problem-words">
        <h3 className="up-problem-title" id={titleId}>{said.title}</h3>
        <p className="up-problem-lead">{said.lead}</p>
      </div>
      <details className="up-problem-names">
        <summary>{one ? 'See it' : 'See them'}</summary>
        <ul>{names.slice(0, RELOAD_NAMES).map((item) => <li key={item.id}><span className="up-problem-name">{item.name}</span></li>)}</ul>
        {names.length > RELOAD_NAMES && <p>{`And ${(names.length - RELOAD_NAMES).toLocaleString()} more.`}</p>}
      </details>
    </section>
  );
}

// The chosen songs as one piece of work (`cloud.upload_page`): what is ready and whether it fits,
// one bar for the whole batch while it goes, the one question about songs already in the library,
// then what happened and what happens next.

export function UploadBatch({ run, scope, storage, hold, links, next, pickers, carrying = { bytes: 0, count: 0 } }: {
  run: RunSnapshot;
  scope: string;
  /** Cloud storage, where the account has some to show. */
  storage: Storage | null;
  /** Why the upload cannot start yet (over the limit, the statement not agreed), or null. */
  hold: string | null;
  /** False inside an organisation's venue: no links to the personal pages. */
  links: boolean;
  /** What happens next, drawn once songs were added. */
  next: ReactNode;
  /** The way to choose songs again, for a kept list whose files have to be chosen again. */
  pickers?: Pickers;
  /** Waiting songs that only carry on an upload the server holds open, and their bytes. */
  carrying?: { bytes: number; count: number };
}) {
  const titleId = useId();
  const { tally } = run;
  const phase = phaseOf(run);
  const keeping = keepsGoing();
  const rest = restWords(tally);
  const fit = storage && !storage.over && (phase === 'ready' || phase === 'stopped' || phase === 'kept') && tally.waitingBytes - carrying.bytes > 0 ? fitWords(tally.waitingBytes - carrying.bytes, storage.left) : null;
  const keptSaid = phase === 'kept' && run.kept ? keptWords(tally, run.kept.savedAt, Boolean(pickers?.folders)) : null;
  const retryable = tally.failed;

  let lead: string;
  const carryWords = carrying.count ? ` ${carrying.count === tally.waiting ? (carrying.count === 1 ? 'It carries' : 'They carry') : `${carrying.count.toLocaleString()} of these ${carrying.count === 1 ? 'carries' : 'carry'}`} on from where ${carrying.count === 1 ? 'it' : 'they'} stopped.` : '';
  if (phase === 'ready') lead = `${sizeWords(tally.bytes)} in all.${carryWords}${fit?.fits ? ` ${fit.words}` : ''}`;
  else if (phase === 'running' && run.stalled && !run.offline) lead = stallWords(run.items);
  else if (phase === 'running') lead = keeping ? leavingWords() : 'You can open other pages. Uploads carry on while SelectaDJ stays open in this tab.';
  else if (keptSaid) lead = keptSaid.lead;
  else if (phase === 'stopped') {
    const choose = tally.away - tally.awayAsk;
    const again = choose ? `Choose the same ${choose === 1 ? 'song' : `${choose.toLocaleString()} songs`} again to carry ${choose === 1 ? 'it' : 'them'} on.` : '';
    lead = [rest, 'What was sent is kept, so carrying on does not start again.', again].filter(Boolean).join(' ');
  }
  else lead = rest;

  // songs that have to be chosen again are not started from here: choosing them adds them back
  const startable = tally.waiting + tally.stopped - (tally.away - tally.awayAsk);
  const start = (
    <button type="button" className="primary" disabled={Boolean(hold) || startable <= 0 || run.asking} onClick={() => { void carryOn(scope); }}>
      {phase === 'ready' ? `Upload ${songs(tally.waiting)}` : 'Carry on'}
    </button>
  );
  const chooseAgain = pickers && tally.away > tally.awayAsk && (
    <>
      <button type="button" className={startable > 0 ? undefined : 'primary'} onClick={pickers.openFiles}>Choose files</button>
      {pickers.folders && <button type="button" onClick={pickers.openFolder}>Choose a folder</button>}
    </>
  );
  const clear = <button type="button" className="quiet" onClick={() => clearList(scope)}>Clear list</button>;
  // the card at the top has the one Carry on uploading button while kept songs wait for the browser
  const topCarry = carryOnShown(run);
  let actions: ReactNode;
  if (phase === 'running') actions = <button type="button" onClick={() => stopUploads(scope)}><Icon name="stop" size="toolbar" />Stop</button>;
  else if (phase === 'ready' || phase === 'stopped' || phase === 'kept') actions = <>{startable > 0 && !topCarry && start}{chooseAgain}{clear}</>;
  else {
    actions = (
      <>
        {retryable > 0 && <button type="button" className="primary" disabled={Boolean(hold)} onClick={() => retryFailed(scope)}>{retryable === 1 ? 'Try it again' : `Try ${retryable} again`}</button>}
        {tally.settled > 0 && tally.settled < tally.total && <button type="button" className="quiet" onClick={() => clearSettled(scope)}>Clear finished</button>}
        {clear}
      </>
    );
  }

  return (
    <section className="up-card up-batch" aria-labelledby={titleId} data-phase={phase}>
      <div className="up-batch-head">
        <div className="up-batch-words">
          <h2 className="up-title" id={titleId}>{keptSaid ? keptSaid.title : headline(run)}</h2>
          {lead && <p className="up-lead">{lead}</p>}
        </div>
        <div className="up-batch-actions">{actions}</div>
      </div>

      {phase === 'running' && (
        <Meter label="Uploaded" value={tally.doneBytes} max={Math.max(tally.bytes, 1)} valueText={countWords(tally)} detail={paceWords(tally, run.offline || run.stalled ? null : run.rate)} />
      )}
      {phase === 'running' && keeping && (tally.total >= WORTH_TELLING.songs || tally.bytes >= WORTH_TELLING.bytes) && <NotifyOffer />}
      {run.asking && !topCarry && <p className="up-note" data-tone="info" role="status"><Icon name="folder" size="toolbar" /><span>Your browser is asking whether SelectaDJ may read these songs again. Allow it to carry on.</span></p>}
      <UploadReloadNote run={run} />

      {run.running && run.offline && (
        <p className="up-note" data-tone="warn" role="status">
          <Icon name="warning" size="toolbar" />
          <span>
            {run.waitReason === 'unreachable'
              ? 'SelectaDJ is not answering right now. Uploads carry on by themselves.'
              : 'You’re offline. Uploads carry on by themselves when the connection is back.'}
          </span>
        </p>
      )}
      {/* storage running out says so once, below, with the ways to more room */}
      {!run.running && run.problem && run.halt !== 'room' && (
        <p className="up-note" data-tone="warn" role="alert"><Icon name="warning" size="toolbar" /><span>{run.problem}</span></p>
      )}
      {hold && phase !== 'running' && tally.waiting + tally.stopped + tally.failed > 0 && (
        <p className="up-note" data-tone="warn" role="status"><Icon name="warning" size="toolbar" /><span>{hold}</span></p>
      )}
      {fit && !fit.fits && (
        <div className="up-note" data-tone="warn" role="status">
          <Icon name="warning" size="toolbar" />
          <p>{fit.words}</p>
          {links && <LinkIfThere to="/account/billing" className="button">See plans</LinkIfThere>}
        </div>
      )}
      {tally.noRoom > 0 && !run.running && (
        <div className="up-note" data-tone="warn" role="status">
          <Icon name="warning" size="toolbar" />
          <p>{run.halt === 'room' && run.problem
            ? run.problem
            : `${tally.noRoom === 1 ? '1 song did not fit in your Cloud storage.' : `${tally.noRoom} songs did not fit in your Cloud storage.`} Make room or get more storage, then try ${tally.noRoom === 1 ? 'it' : 'them'} again.`}</p>
          {links && <LinkIfThere to={MANAGE_STORAGE_PATH} className="button">Manage storage</LinkIfThere>}
          {links && <LinkIfThere to="/account/billing" className="button">See plans</LinkIfThere>}
        </div>
      )}
      {tally.held > 0 && (
        <div className="up-note up-duplicates" data-tone="info" role="group" aria-label="Songs already in your library">
          <Icon name="music" size="toolbar" />
          <p>{tally.held === 1 ? '1 of these is already in your library.' : `${tally.held} of these are already in your library.`} A copy uses more of your Cloud storage.</p>
          <button type="button" onClick={() => answerDuplicates(scope, 'skip')}>{tally.held === 1 ? 'Skip it' : 'Skip them'}</button>
          <button type="button" onClick={() => answerDuplicates(scope, 'keep')}>{tally.held === 1 ? 'Keep a copy' : 'Keep copies'}</button>
        </div>
      )}

      {phase === 'done' && next}

      <UploadList items={run.items} scope={scope} idle={phase === 'ready'} />
    </section>
  );
}
