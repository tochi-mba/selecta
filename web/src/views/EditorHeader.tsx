import { ReactNode, useContext, useEffect, useRef, useState } from 'react';
import { MixEta, MixItem } from '../api';
import { flagOn, useFlag } from '../flags';
import { etaRangeWords, length, nth } from '../lib';
import { DraftNames, getDraftNames } from '../state/draftNames';
import { MixReadiness, orderOf } from '../state/readiness';
import { Status, StatusKind } from '../ui/controls';
import { CloudPreparedTransitions, PlayedTransitions, playedKey, TransitionsWorkedOutLive } from './liveTransitions';
import { DrawnTick, useFeelOn } from './feelPieces';
import { MixArt } from './MixArt';
import { feelOn } from '../feel/root';

/** The feel (ADR-0477): a number that goes up each time a move finishes saving with the order really
 * changed, so a drawn tick keyed by it draws once beside "saved as you edit". A refused move puts
 * the order back as it was, so it draws nothing. Zero while motion is off, which draws nothing. */
export function useSavedTicks(saving: boolean, order: string): number {
  const resting = useRef(order);
  const was = useRef(saving);
  const [saves, setSaves] = useState(0);
  useEffect(() => {
    if (was.current && !saving && order !== resting.current && feelOn('motion')) setSaves((count) => count + 1);
    was.current = saving;
    if (!saving) resting.current = order;
  }, [saving, order]);
  return saves;
}

/** A short name for this exact order of songs, so "the mix I was looking at" and "the mix now" can be
 * told apart at a glance. It's a label, not a security check: the x-mix-order header is what guards a
 * change. */
export function revisionOf(mix: Pick<MixItem, 'song_id'>[]): string {
  let hash = 0x811c9dc5;
  for (const character of orderOf(mix)) {
    hash ^= character.charCodeAt(0);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0').slice(0, 4);
}

function readinessWords(
  state: MixReadiness,
  live: boolean,
  liveCounts?: { ready: number; working: number },
): { kind: StatusKind; words: string } {
  if (!state.seams) return { kind: 'planned', words: 'Add another song to make a transition' };
  if (live) {
    const ready = liveCounts?.ready ?? 0;
    const working = liveCounts?.working ?? 0;
    if (working > 0) {
      return {
        kind: 'working',
        words: ready > 0
          ? `Rendering next… (${ready} of ${state.seams} ready)`
          : `Rendering ${working === 1 ? 'next transition' : `${working} transitions`}…`,
      };
    }
    if (ready > 0) {
      return {
        kind: 'ready',
        words: ready >= state.seams ? 'All transitions ready' : `${ready} of ${state.seams} transitions ready`,
      };
    }
    return { kind: 'planned', words: 'Transitions worked out as it plays' };
  }
  if (state.allReady) return { kind: 'ready', words: 'All transitions ready' };
  const done = `${state.ready} of ${state.seams} transitions made`;
  if (state.failed) return { kind: 'warning', words: `${done}, ${state.failed} couldn’t be made` };
  if (state.rendering) return { kind: 'working', words: `${done}, ${state.rendering} on the way` };
  return { kind: 'planned', words: done };
}

/** Which mix is being edited, for as soon as there's more than one. */
export function MixSwitcher({ draftId, openDraft, closeDraft }: { draftId: number | null; openDraft?: (id: number) => void; closeDraft: () => void }) {
  const [list, setList] = useState<DraftNames | null>(null);
  const drafts = useFlag('drafts');
  useEffect(() => {
    if (drafts) getDraftNames().then(setList).catch(() => { /* no names: the drafts menu shows without them */ });
  }, [draftId, drafts]);
  if (!drafts || !list || !list.drafts.length) return null;
  return (
    <label className="switcher">
      Editing
      <select
        value={draftId ?? 'current'}
        onChange={(event) => {
          if (event.target.value === 'current') closeDraft();
          else openDraft?.(Number(event.target.value));
        }}
      >
        <option value="current">Current mix: {list.current.name}</option>
        {list.drafts.map((draft) => (
          <option key={draft.id} value={draft.id}>Draft: {draft.name}</option>
        ))}
      </select>
    </label>
  );
}

/** The top of the editor. The bar stays on screen while the timeline scrolls, because whether a change
 * reaches what's playing is the one thing that must never be in doubt here. */
export function EditorHeader(props: {
  draftId: number | null;
  mix: MixItem[];
  mixName: string;
  mixEta?: MixEta;
  draftPlace?: number | null;
  currentMixName?: string;
  readiness: MixReadiness;
  totalSeconds: number;
  switcher: ReactNode;
  actions: ReactNode;
  /** Story, Arrange or Detail: how the same mix is shown below. */
  view?: ReactNode;
  /** MP-0287-07: the chosen view's name, kept in the pinned scope bar so it stays in sight while scrolling */
  viewName?: string;
  /** a moved song is on its way to the server */
  saving?: boolean;
  /** T-20261125-1935 (plan 3.7): the draft's name field while it is being renamed, shown in the
   * name's own place and type; Mix.tsx owns the form and its save */
  renaming?: ReactNode;
}) {
  const { draftId, mix, mixName, mixEta, draftPlace, currentMixName, readiness, totalSeconds, switcher, actions, view, viewName, saving = false, renaming = null } = props;
  const saves = useSavedTicks(saving, orderOf(mix));
  const inDraft = draftId !== null;
  const live = useContext(TransitionsWorkedOutLive);
  const cloudPrepared = useContext(CloudPreparedTransitions);
  const played = useContext(PlayedTransitions);
  const liveCounts = live ? (() => {
    let readyCount = 0;
    let workingCount = 0;
    for (let i = 1; i < mix.length; i += 1) {
      const pair = playedKey(mix[i - 1].song_id, mix[i].song_id);
      const status = cloudPrepared[pair];
      if (status === 'working') workingCount += 1;
      else if (status === 'ready' || played[pair]) readyCount += 1;
    }
    return { ready: readyCount, working: workingCount };
  })() : undefined;
  const facts = readinessWords(readiness, live, liveCounts);
  const { seams, ready } = readiness;
  // the feel (ADR-0477): the mix's face, the destination a saved mix's tile travels to on Edit.
  // With every feel part off nothing is drawn here.
  const feel = useFeelOn();
  return (
    <header className="editor-head">
      <div className={`editor-scope ${inDraft ? 'is-draft' : 'is-current'}`} role="group" aria-label="What you’re editing">
        <span className="scope-badge">{inDraft ? 'Editing a draft' : 'Editing the current mix'}</span>
        <span className="scope-words">
          {inDraft
            ? `Nothing here touches ${currentMixName ?? 'what’s playing'}.`
            : 'Changes here change what’s playing.'}
        </span>
        {viewName && <span className="scope-view">{viewName} view</span>}
        {/* the revision ties an export or a render to an exact song order; a browser mix has neither */}
        {!live && <span className="scope-revision" title="Changes whenever the order of songs changes">Revision {revisionOf(mix)}</span>}
        <Status kind={facts.kind}>{facts.words}</Status>
      </div>
      <div className="mix-head">
        <div>
          {switcher}
          {feel && <MixArt seed={mixName} songs={mix} travels />}
          <p className="eyebrow">{inDraft ? 'Draft · saved as you edit' : 'Current mix'}{inDraft && saves > 0 && !saving && <DrawnTick key={saves} size="compact" className="editor-save-tick" />}</p>
          {renaming ? <div className="editor-rename">{renaming}</div> : <h1 className="display small">{mixName}</h1>}
          <p className="lede">
            {mix.length} {mix.length === 1 ? 'song' : 'songs'}, about {length(totalSeconds)}.
            {seams > 0 && (live ? ' Each transition is worked out in your browser as the mix plays.' : ` ${ready} of ${seams} transitions are ready.`)}
            {!inDraft && mixEta && mixEta.seams > 0 && (mixEta.late ? ' The rest are taking longer than usual.' : ` The rest take ${etaRangeWords(mixEta)}.`)}
            {inDraft && flagOn('render_line') && mixEta && mixEta.seams > 0 && (draftPlace
              ? ` ${nth(draftPlace)} in line. All ready in ${etaRangeWords(mixEta)}.`
              : ` Prioritize it and all of it would be ready in ${etaRangeWords(mixEta)}.`)}
            {seams > 0 && flagOn('seam_inspector') && ' Select a transition to hear or change it.'}
          </p>
          {inDraft && <p className="hint">Saved as you go. What’s playing isn’t affected.</p>}
        </div>
        <div className="row wrap editor-actions">{actions}</div>
      </div>
      {view && <div className="editor-view">{view}</div>}
    </header>
  );
}
