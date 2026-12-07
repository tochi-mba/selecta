import { useMemo, type CSSProperties } from 'react';
import { flagListed, useFlag } from '../../flags';
import { navigate, useLocationText } from '../../router';
import { Icon } from '../../ui/Icon';
import type { Api } from '../api';
import { resumes } from './uploadCopies';
import { carryOnCount, carryOnLabel, chipWords } from './uploadPageWords';
import { pipelineChipRest, stagesOf } from './uploadStages';
import { usePipeline } from './UploadPipeline';
import { useReadiness } from './uploadReadiness';
import { bindUploads, carryOn, markSeen, stopUploads, useUploadRun } from './uploadRun';
import { scopeOf } from './uploadRunState';
import './uploadPage.css';

/** Where Upload music lives (shell/manifest.ts). */
const UPLOAD_PATH = '/upload';

/** The line above every page while songs chosen on Upload music are on their way
 * (`cloud.upload_page`), drawn like the import chip: how far the run has got, Stop, and the way
 * back to the page. It is not drawn on Upload music itself, which shows the whole run. Once a run
 * ends out of sight it says how it went until the member looks or presses Done. The count is not
 * a live region: milestones are spoken once by the run (uploadRunEngine.ts).
 *
 * One line of one height whatever it says, so the page under it never moves as the count changes:
 * the words are cut short before they wrap, and how far the batch has got is a hairline along its
 * lower edge, not a bar that takes room.
 *
 * With `cloud.upload_pipeline` the words count songs sent and ready to mix (the same answers
 * Upload music has), and pressing them opens Upload music. */
export function PageUploadChip({ api, workspaceId, onAccepted }: { api: Api; workspaceId: string; onAccepted?: () => void }) {
  const scope = scopeOf(workspaceId);
  // the shell is always drawn, so a run that outlives its page still asks with the newest sign-in
  bindUploads(scope, { api, workspaceId, onAccepted });
  const run = useUploadRun(scope);
  const here = useLocationText().split('?')[0].replace(/\/+$/, '') === UPLOAD_PATH;
  const pipeline = usePipeline();
  const studio = useFlag('cloud.hosted_render') && flagListed('cloud.hosted_render');
  // the page asks for itself while it is open; here only while the line is shown elsewhere
  const book = useReadiness({ api, workspaceId, scope, items: run.items, on: pipeline && studio && !here && run.items.length > 0 });
  const stages = useMemo(() => (pipeline ? stagesOf(run.items, book) : []), [pipeline, run.items, book]);
  const { tally } = run;
  const stopped = !run.running && tally.total > 0 && tally.toGo + tally.stopped > 0 && (tally.settled + tally.failed + tally.stopped > 0 || Boolean(run.kept));
  if (here || tally.total === 0 || !(run.running || stopped || run.unseen)) return null;
  const said = chipWords(run);
  const ready = stages[2]?.count ?? 0;
  const words = !pipeline || run.ask || run.rights || run.offline ? said
    : run.running ? { lead: 'Uploading', rest: pipelineChipRest(stages) }
      : ready > 0 ? { lead: said.lead, rest: [said.rest, `${ready.toLocaleString()} ready to mix`].filter(Boolean).join(', ') } : said;
  // with the pipeline, songs the library had are skipped, not waiting on the member
  const needsLook = Boolean(run.ask || run.rights) || (!run.running && (stopped || tally.failed > 0 || (!pipeline && tally.held > 0)));
  const tone = run.running && !run.offline && !run.ask ? 'info' : needsLook || run.offline ? 'warn' : 'ok';
  const icon = tone === 'info' ? 'music' : tone === 'ok' ? 'check' : run.running ? 'warning' : 'pause';
  // a song waiting to be chosen again is chosen on the page, not from here
  const canCarryOn = stopped && !run.rights && run.halt !== 'room' && tally.waiting + tally.stopped - (tally.away - tally.awayAsk) > 0;
  // kept songs waiting for the browser's OK: the one press that asks for all of them, here on every
  // page, while the list is going too (cloud.upload_resume)
  const asks = resumes() && tally.awayAsk > 0 && !run.rights && run.halt !== 'room';
  const carryLabel = asks ? carryOnLabel(carryOnCount(run)) : 'Carry on';
  const share = tally.bytes ? Math.min(1, tally.doneBytes / tally.bytes) : 0;
  const label = [words.lead, words.rest].filter(Boolean).join(' ');
  return (
    <div className="cloud-import-chip up-chip banner" data-tone={tone} title={label}>
      <Icon name={icon} size="toolbar" />
      {pipeline
        ? <button type="button" className="up-chip-words up-chip-open" aria-label={`${label}. Open Upload music`} onClick={() => navigate(UPLOAD_PATH)}><b>{words.lead}</b>{words.rest && <> <span>{words.rest}</span></>}</button>
        : <p className="up-chip-words"><b>{words.lead}</b>{words.rest && <> <span>{words.rest}</span></>}</p>}
      {run.running && <button type="button" className="quiet small" onClick={() => stopUploads(scope)}>{pipeline ? 'Pause' : 'Stop'}</button>}
      {/* the line keeps one height on a phone: there the button says Carry on, and its name says
          the rest */}
      {(canCarryOn || asks) && (
        <button type="button" className={asks ? 'small primary' : 'small'} aria-label={asks ? carryLabel : undefined} disabled={run.asking} onClick={() => { void carryOn(scope); }}>
          {asks ? <><span className="up-chip-long">{carryLabel}</span><span className="up-chip-short">Carry on</span></> : carryLabel}
        </button>
      )}
      {!pipeline && <button type="button" className="quiet small" onClick={() => navigate(UPLOAD_PATH)}>View</button>}
      {!run.running && !stopped && <button type="button" className="quiet small" onClick={() => markSeen(scope)}>Done</button>}
      {/* decoration: the count is in the words */}
      {run.running && <i className="up-chip-bar" aria-hidden="true" style={{ '--share': String(share) } as CSSProperties} />}
    </div>
  );
}
