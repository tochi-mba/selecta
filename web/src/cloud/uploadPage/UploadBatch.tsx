import { ReactNode, useId } from 'react';
import { LinkIfThere } from '../../shell/PageLink';
import { Icon } from '../../ui/Icon';
import { Meter } from '../../ui/Meter';
import { MANAGE_STORAGE_PATH } from '../OverQuota';
import type { Storage } from './UploadAside';
import { UploadList } from './UploadList';
import { countWords, fitWords, headline, paceWords, restWords, sizeWords, songs } from './uploadPageWords';
import { answerDuplicates, clearList, clearSettled, retryFailed, startUploads, stopUploads, type RunSnapshot } from './uploadRun';

// The chosen songs as one piece of work (`cloud.upload_page`): what is ready and whether it fits,
// one bar for the whole batch while it goes, the one question about songs already in the library,
// then what happened and what happens next.

export function UploadBatch({ run, scope, storage, hold, links, next }: {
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
}) {
  const titleId = useId();
  const { tally } = run;
  const begun = tally.settled + tally.failed + tally.stopped > 0;
  const phase = run.running ? 'running' : !begun ? 'ready' : tally.toGo + tally.stopped > 0 ? 'stopped' : 'done';
  const rest = restWords(tally);
  const fit = storage && !storage.over && (phase === 'ready' || phase === 'stopped') && tally.waitingBytes > 0 ? fitWords(tally.waitingBytes, storage.left) : null;
  const retryable = tally.failed;

  let lead: string;
  if (phase === 'ready') lead = `${sizeWords(tally.bytes)} in all.${fit?.fits ? ` ${fit.words}` : ''}`;
  else if (phase === 'running') lead = 'You can open other pages. Uploads carry on while SelectaDJ stays open in this tab.';
  else if (phase === 'stopped') lead = [rest, 'What was sent is kept, so carrying on does not start again.'].filter(Boolean).join(' ');
  else lead = rest;

  const start = (
    <button type="button" className="primary" disabled={Boolean(hold) || tally.waiting + tally.stopped === 0} onClick={() => startUploads(scope)}>
      {phase === 'ready' ? `Upload ${songs(tally.waiting)}` : 'Carry on'}
    </button>
  );
  const clear = <button type="button" className="quiet" onClick={() => clearList(scope)}>Clear list</button>;
  let actions: ReactNode;
  if (phase === 'running') actions = <button type="button" onClick={() => stopUploads(scope)}><Icon name="stop" size="toolbar" />Stop</button>;
  else if (phase === 'ready' || phase === 'stopped') actions = <>{start}{clear}</>;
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
          <h2 className="up-title" id={titleId}>{headline(run)}</h2>
          {lead && <p className="up-lead">{lead}</p>}
        </div>
        <div className="up-batch-actions">{actions}</div>
      </div>

      {phase === 'running' && (
        <Meter label="Uploaded" value={tally.doneBytes} max={Math.max(tally.bytes, 1)} valueText={countWords(tally)} detail={paceWords(tally, run.offline ? null : run.rate)} />
      )}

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
      {!run.running && run.problem && (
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
          <p>{tally.noRoom === 1 ? '1 song did not fit in your Cloud storage.' : `${tally.noRoom} songs did not fit in your Cloud storage.`} Make room or get more storage, then try {tally.noRoom === 1 ? 'it' : 'them'} again.</p>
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
