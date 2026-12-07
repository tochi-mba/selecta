import { ReactNode, useEffect, useId, useMemo, useRef, useState } from 'react';
import { flagListed, useFlag } from '../../flags';
import { useCatalogArt } from '../../media/catalogArt';
import { LinkIfThere } from '../../shell/PageLink';
import { announce } from '../../ui/controls';
import { Icon } from '../../ui/Icon';
import { Meter } from '../../ui/Meter';
import { browserPacing } from '../cloudUploadPacing';
import { MANAGE_STORAGE_PATH } from '../OverQuota';
import { carryOnShown, leavingWords, NotifyOffer, UploadReloadNote, WORTH_TELLING, type Phase } from './UploadBatch';
import { UploadEvery } from './UploadEvery';
import { keepsGoing } from './uploadKeep';
import { headline, memberWords, songs, stallWords } from './uploadPageWords';
import type { Pickers } from './UploadPicker';
import {
  albumsOf, duplicatesOf, duplicateWords, goingIn, initialsOf, nowSending, pipelineHeadline, problemsOf, readyCount, readyWords, stagesOf, stageWords, timeLeftWords,
  tintOf, type Album, type Problem, type ReadyBook,
} from './uploadStages';
import { answerDuplicates, carryOn, clearList, removeItems, retryFailed, stopUploads } from './uploadRun';
import { type RunSnapshot } from './uploadRunState';

// Upload music once a run has begun (`cloud.upload_pipeline`): one card that says what is being
// added, about how long sending has left and that it carries on away from the page, with Pause and
// Add more; a strip of where the songs have got; then what needs the member, the songs that can be
// mixed already, and every song one by one at the bottom, folded away.
//
// Problems come first, one card a reason with one way on, because a member scanning a long upload
// wants what needs them before what is going well. The per-song list is last and closed: with
// thousands of songs it is a place to look something up, not the page.

/** Whether the run is drawn as a pipeline, redrawn when the flag changes. */
export function usePipeline(): boolean {
  return useFlag('cloud.upload_pipeline') && flagListed('cloud.upload_pipeline');
}

/** Names listed in a problem card's disclosure, then "and N more". */
const NAMES_SHOWN = 100;
/** The page's tints for a tile with no cover: each a token, so light, dark and forced colours hold. */
const TINTS = 5;

function ProblemCard({ problem, scope, links, hold, running }: { problem: Problem; scope: string; links: boolean; hold: string | null; running: boolean }) {
  const titleId = useId();
  const count = problem.items.length;
  const one = count === 1;
  const showsWhy = problem.kind === 'retry' || problem.kind === 'other' || problem.kind === 'no_room' || problem.kind === 'plan_length';
  let action: ReactNode = null;
  if (problem.kind === 'retry') action = <button type="button" className="primary" disabled={Boolean(hold)} onClick={() => retryFailed(scope)}>{one ? 'Try it again' : 'Try them again'}</button>;
  else if (problem.kind === 'no_room') action = links ? <LinkIfThere to={MANAGE_STORAGE_PATH} className="button">Manage storage</LinkIfThere> : null;
  else if (problem.kind === 'plan_length') action = links ? <LinkIfThere to="/account/billing" className="button">See plans</LinkIfThere> : null;
  else if (problem.kind === 'not_analysed') action = links ? <LinkIfThere to="/library" className="button">Open your Library</LinkIfThere> : null;
  // Every card can be dismissed. It only takes the songs out of this list: one never sent lets go
  // of any storage held for it, and one already in the library stays there.
  const leftOut = problem.kind === 'retry' || problem.kind === 'no_room';
  const dismiss = () => {
    removeItems(scope, problem.items.map((item) => item.id));
    announce(leftOut
      ? `${one ? '1 song was' : `${count.toLocaleString()} songs were`} left out of this upload. Add ${one ? 'it' : 'them'} again whenever you like.`
      : 'Dismissed.');
  };
  const dismissButton = (
    <button type="button" className={action ? 'quiet' : undefined} aria-describedby={titleId}
      disabled={running && problem.kind === 'other'} onClick={dismiss}>Dismiss</button>
  );
  return (
    <section className="up-problem" data-tone={problem.kind === 'over_limit' ? 'info' : 'warn'} aria-labelledby={titleId}>
      <Icon name={problem.kind === 'over_limit' ? 'clock' : 'warning'} size="toolbar" />
      <div className="up-problem-words">
        <h3 className="up-problem-title" id={titleId}>{problem.title}</h3>
        <p className="up-problem-lead">{problem.lead}</p>
      </div>
      <div className="up-problem-act">{action}{dismissButton}</div>
      <details className="up-problem-names">
        <summary>{one ? 'See it' : 'See them'}</summary>
        <ul>
          {problem.items.slice(0, NAMES_SHOWN).map((item) => (
            <li key={item.id}><span className="up-problem-name">{item.name}</span>{showsWhy && item.detail && <span className="up-problem-why">{memberWords(item.detail)}</span>}</li>
          ))}
        </ul>
        {count > NAMES_SHOWN && <p>{`And ${(count - NAMES_SHOWN).toLocaleString()} more.`}</p>}
      </details>
    </section>
  );
}

/** A cover from SelectaDJ's catalogue where it has one for the album's song, else a tile in one of
 * the page's tints with the album's initials. Decoration: the title is beside it. */
function AlbumArt({ album }: { album: Album }) {
  const art = useCatalogArt(album.songId);
  const [broken, setBroken] = useState(false);
  if (art && !broken) {
    return <img className="up-album-art" src={art.url} alt="" loading="lazy" decoding="async" onError={() => { setBroken(true); art.failed(); }} />;
  }
  return <span className="up-album-art" data-tint={tintOf(album.key, TINTS)} aria-hidden="true">{initialsOf(album.title)}</span>;
}

function JustReady({ albums }: { albums: readonly Album[] }) {
  const titleId = useId();
  return (
    <section className="up-card up-albums" aria-labelledby={titleId}>
      <h2 className="up-title" id={titleId}>Just became ready</h2>
      <ul className="up-album-grid">
        {albums.map((album) => (
          <li key={album.key} className="up-album">
            <AlbumArt album={album} />
            <span className="up-album-words">
              <span className="up-album-title">{album.title}</span>
              {album.by && <span className="up-album-by">{album.by}</span>}
              <span className="up-album-count">{songs(album.count)}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Milestones said once each to a screen reader: the first songs ready, every song sent, every
 * song ready. Never a song at a time. */
function useMilestones(sent: number, ready: number, of: number, running: boolean, studio: boolean): void {
  const said = useRef({ firstReady: false, allSent: false, allReady: false });
  useEffect(() => {
    if (of === 0) { said.current = { firstReady: false, allSent: false, allReady: false }; return; }
    if (running && sent >= of && !said.current.allSent) {
      said.current.allSent = true;
      announce('Every song is sent. SelectaDJ is checking the last ones.');
    }
    if (!studio) return;
    if (ready > 0 && ready < of && !said.current.firstReady) {
      said.current.firstReady = true;
      announce(`${songs(ready)} ${ready === 1 ? 'is' : 'are'} ready to mix. No need to wait for the rest.`);
    }
    if (ready >= of && !said.current.allReady) {
      said.current = { firstReady: true, allSent: true, allReady: true };
      announce(`All ${songs(of)} are ready to mix.`);
    }
  }, [sent, ready, of, running, studio]);
}

export function UploadPipeline({ run, scope, phase, hold, links, pickers, book, note, addDisabled }: {
  run: RunSnapshot;
  scope: string;
  phase: Exclude<Phase, 'ready' | 'kept'>;
  /** Why the upload cannot carry on (over the limit, the statement not agreed), or null. */
  hold: string | null;
  /** False inside an organisation's venue: no links to the personal pages. */
  links: boolean;
  pickers: Pickers;
  /** What the server says about the added songs; null without the cloud studio. */
  book: ReadyBook | null;
  /** What the last choice left out, if anything. */
  note: string;
  /** Adding songs is not possible right now (another tab has the list, uploads are paused). */
  addDisabled: boolean;
}) {
  const titleId = useId();
  const { tally, items } = run;
  const stages = useMemo(() => stagesOf(items, book), [items, book]);
  const problems = useMemo(() => problemsOf(items, book), [items, book]);
  const doubles = useMemo(() => duplicatesOf(items), [items]);
  const albums = useMemo(() => albumsOf(items, book), [items, book]);
  const ready = useMemo(() => readyCount(items, book), [items, book]);
  const sending = useMemo(() => nowSending(items, book), [items, book]);
  const [sent, checked] = stages;
  const going = sent?.of ?? 0;
  useMilestones(sent?.count ?? 0, ready, going, run.running, Boolean(book));

  const keeping = keepsGoing();
  const phone = browserPacing.phone();
  let lead: string | null;
  if (phase === 'running' && run.stalled && !run.offline) lead = stallWords(items);
  else if (phase === 'running') {
    const away = keeping && !phone ? 'You can leave this page; it carries on.'
      : keeping ? leavingWords()
        : 'You can open other pages. Uploads carry on while SelectaDJ stays open in this tab.';
    lead = [run.offline ? null : timeLeftWords(tally, run.rate), away].filter(Boolean).join(' ');
  } else if (phase === 'stopped') {
    const choose = tally.away - tally.awayAsk;
    lead = ['What was sent is kept, so carrying on does not start again.', choose ? `Choose the same ${choose === 1 ? 'song' : `${choose.toLocaleString()} songs`} again to carry ${choose === 1 ? 'it' : 'them'} on.` : ''].filter(Boolean).join(' ');
  } else if (book && checked && checked.count > ready) {
    const working = checked.count - ready - problems.filter((one) => one.kind === 'over_limit' || one.kind === 'not_analysed').reduce((sum, one) => sum + one.items.length, 0);
    lead = working > 0 ? `SelectaDJ is analysing ${working === 1 ? '1 more song' : `${working.toLocaleString()} more songs`} so ${working === 1 ? 'it' : 'they'} can be mixed. You can leave this page.` : null;
  } else lead = tally.added > 0 && !book ? `${tally.added === 1 ? 'It is' : 'They are'} in your cloud library now.` : null;

  const startable = tally.waiting + tally.stopped - (tally.away - tally.awayAsk);
  // the card at the top has the one Carry on uploading button while kept songs wait for the browser
  const topCarry = carryOnShown(run);
  const add = <button type="button" disabled={addDisabled || pickers.reading} onClick={pickers.openFiles}><Icon name="plus" size="toolbar" />Add more</button>;
  let actions: ReactNode;
  if (phase === 'running') actions = <><button type="button" onClick={() => stopUploads(scope)}><Icon name="pause" size="toolbar" />Pause</button>{add}</>;
  else {
    actions = (
      <>
        {startable > 0 && !topCarry && <button type="button" className="primary" disabled={Boolean(hold) || run.asking} onClick={() => { void carryOn(scope); }}>Carry on</button>}
        {tally.away > tally.awayAsk && <button type="button" onClick={pickers.openFiles}>Choose files</button>}
        {add}
        {phase === 'done' && links && <LinkIfThere to="/library" className="button">Open your Library</LinkIfThere>}
        <button type="button" className="quiet" onClick={() => clearList(scope)}>Clear list</button>
      </>
    );
  }

  // songs that will never be ready (their own cards say why) are not waited for
  const never = problems.reduce((sum, one) => sum + one.items.filter(goingIn).length, 0);
  const readyCard = book && ready > 0 ? readyWords(ready, going, going - ready - never) : null;
  const [everyOpen, setEveryOpen] = useState(false);
  const title = pipelineHeadline(run, stages) ?? headline(run);

  return (
    <>
      <section className="up-card up-pipe" aria-labelledby={titleId} data-phase={phase}>
        <div className="up-batch-head">
          <div className="up-batch-words">
            <h2 className="up-title" id={titleId}>{title}</h2>
            {lead && <p className="up-lead">{lead}</p>}
          </div>
          <div className="up-batch-actions">{actions}</div>
        </div>
        <div className="up-stages" role="group" aria-label="Where the songs have got">
          {stages.map((stage) => (
            <Meter key={stage.key} className="up-stage" label={stage.label} value={stage.count} max={Math.max(stage.of, 1)} valueText={stageWords(stage)} />
          ))}
        </div>
        {sending && <p className="up-now"><Icon name="music" size="toolbar" /><span>{sending}</span></p>}
        {note && <p className="up-note" data-tone="info" role="status"><Icon name="music" size="toolbar" /><span>{note}</span></p>}
        {phase === 'running' && keeping && (tally.total >= WORTH_TELLING.songs || tally.bytes >= WORTH_TELLING.bytes) && <NotifyOffer />}
        {run.asking && !topCarry && <p className="up-note" data-tone="info" role="status"><Icon name="folder" size="toolbar" /><span>Your browser is asking whether SelectaDJ may read these songs again. Allow it to carry on.</span></p>}
        <UploadReloadNote run={run} />
        {run.running && run.offline && (
          <p className="up-note" data-tone="warn" role="status">
            <Icon name="warning" size="toolbar" />
            <span>{run.waitReason === 'unreachable' ? 'SelectaDJ is not answering right now. Uploads carry on by themselves.' : 'You’re offline. Uploads carry on by themselves when the connection is back.'}</span>
          </p>
        )}
        {/* storage running out is its own card below, with the way to more room */}
        {!run.running && run.problem && run.halt !== 'room' && run.halt !== 'member' && (
          <p className="up-note" data-tone="warn" role="alert"><Icon name="warning" size="toolbar" /><span>{run.problem}</span></p>
        )}
        {!run.running && run.halt === 'room' && run.problem && <p className="up-note" data-tone="warn" role="status"><Icon name="warning" size="toolbar" /><span>{run.problem}</span></p>}
        {hold && phase !== 'running' && startable + tally.failed > 0 && (
          <p className="up-note" data-tone="warn" role="status"><Icon name="warning" size="toolbar" /><span>{hold}</span></p>
        )}
      </section>

      {problems.length > 0 && (
        <div className="up-problems">
          {problems.map((problem) => <ProblemCard key={problem.kind} problem={problem} scope={scope} links={links} hold={hold} running={run.running} />)}
        </div>
      )}

      {doubles.library + doubles.twice > 0 && (
        <section className="up-problem" data-tone="info" aria-label="Songs already in your library">
          <Icon name="music" size="toolbar" />
          <div className="up-problem-words">
            <h3 className="up-problem-title">{duplicateWords(doubles)}</h3>
            <p className="up-problem-lead">Skipped, so they don’t use your storage twice.</p>
          </div>
          <div className="up-problem-act">
            {doubles.held > 0 && run.duplicates === 'undecided' && (
              <button type="button" className="quiet" onClick={() => answerDuplicates(scope, 'keep')}>{doubles.held === 1 ? 'Upload a copy anyway' : 'Upload copies anyway'}</button>
            )}
            <button type="button" className="quiet" onClick={() => {
              // dismissing is the same as skipping them: nothing is uploaded twice, nothing deleted
              if (run.duplicates === 'undecided' && doubles.held > 0) answerDuplicates(scope, 'skip');
              removeItems(scope, items.filter((item) => item.state === 'already').map((item) => item.id));
              announce('Dismissed. Those songs stay in your library as they are.');
            }}>Dismiss</button>
          </div>
        </section>
      )}

      {readyCard && (
        <section className="up-card up-ready" aria-label={readyCard.title}>
          <Icon name="check" size="toolbar" />
          <div className="up-ready-words">
            <h2 className="up-title">{readyCard.title}</h2>
            <p className="up-lead">{readyCard.lead}</p>
          </div>
          {links && <LinkIfThere to="/mixes" className="button primary">{ready === 1 ? 'Make a mix with it' : 'Make a mix with them'}</LinkIfThere>}
        </section>
      )}

      {albums.length > 0 && <JustReady albums={albums} />}

      <details className="up-card up-every" open={everyOpen} onToggle={(event) => setEveryOpen((event.currentTarget as HTMLDetailsElement).open)}>
        <summary className="up-every-summary">
          <span>Every song, one by one</span>
          <span className="up-every-count">{songs(tally.total)}</span>
        </summary>
        {/* drawn only while open: a closed list of thousands costs nothing */}
        {everyOpen && <UploadEvery items={items} book={book} scope={scope} />}
      </details>
    </>
  );
}
