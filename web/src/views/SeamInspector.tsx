import { errorText } from '../errors';
import { useContext, useEffect, useId, useRef, useState } from 'react';
import { MixItem, SeamOptions, SeamSettings } from '../api';
import { useApi } from '../requestContext';
import { flagOn, useFlags } from '../flags';
import { cleanMoveName, clock, triedWords } from '../lib';
import { AudioPreview } from '../ui/AudioPreview';
import { Action, Problem, Status, Workspace } from '../ui/controls';
import { Skeleton } from '../ui/Skeleton';
import { Icon } from '../ui/Icon';
import { Meter } from '../ui/Meter';
import { Tabs } from '../ui/primitives';
import { seamFacts, seamLayers } from '../ui/seam';
import { SeamDiagram, SongMotif } from '../ui/MusicObjects';
import { CloudPreparedTransitions, playedKey, PlayedTransitions, StemSurfacesContext } from './liveTransitions';
import { MixScope, useMixPath } from './mixScope';
import { useStickyClearance } from '../ui/useStickyClearance';
import { Undo } from './shared';
import { pairKey, rememberRender, SeamCompare } from './SeamCompare';
import { Studio } from './Studio';

const cueRange = (cues: { time: number }[]) => {
  if (!cues.length) return null;
  const times = cues.map((cue) => cue.time);
  return `${clock(Math.min(...times))} to ${clock(Math.max(...times))}`;
};

/** Requested, on its way, made, and heard, kept apart, because they can all be different at once. */
function SeamLayersView({ seam, names }: { seam: MixItem['seam']; names: Record<string, string> }) {
  const layers = seamLayers(seam, names);
  return (
    <dl className="seam-layers">
      <div><dt>You chose</dt><dd>{layers.requested}</dd></div>
      <div><dt>In progress</dt><dd>{layers.inProgress ?? 'Nothing right now'}</dd></div>
      <div><dt>Made so far</dt><dd>{layers.rendered ?? 'Nothing yet'}</dd></div>
      <div className={layers.fellBack ? 'differs' : undefined}>
        <dt>You’d hear</dt>
        <dd>{layers.heard}{layers.fellBack ? ', which isn’t what you chose' : ''}</dd>
      </div>
    </dl>
  );
}

/** What a person actually chooses. The server keeps more than this beside it, such as whether the
 * choice was theirs and how long to hold a song back, so comparing everything would never match. */
const CHOSEN = ['bars', 'exit_bar', 'entry_bar', 'phrase'] as const;
function sameChoice(one: SeamSettings, other: SeamSettings): boolean {
  return (one.move ?? 'auto') === (other.move ?? 'auto')
    && CHOSEN.every((name) => (one[name] ?? null) === (other[name] ?? null));
}

function SeamEditor(props: {
  position: number;
  item: MixItem;
  previous: MixItem;
  refreshMix: () => void;
  notify: (message: string, undo?: Undo) => void;
  guard: Record<string, string>;
  names: Record<string, string>;
}) {
  const { get, post } = useApi();
  const { position, item, previous, refreshMix, notify, guard, names } = props;
  const [options, setOptions] = useState<SeamOptions | null>(null);
  const [problem, setProblem] = useState('');
  const [attempt, setAttempt] = useState(0);
  const at = useMixPath();
  const problemId = useId();
  // What was just chosen shows straight away and stays until the server has it, so a slow answer
  // can't make the choice look as if it didn't take. One change goes at a time, and the last one wins.
  const [intent, setIntent] = useState<SeamSettings | null>(null);
  const latestIntent = useRef<SeamSettings | null>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  // how many changes are still on their way to the server
  const sending = useRef(0);
  const onServer = JSON.stringify(item.seam?.settings ?? {});
  const serverNow = useRef<SeamSettings>({});
  serverNow.current = item.seam?.settings ?? {};
  useEffect(() => {
    // A check that started before a change landed can bring back the older choice, so while
    // something's on its way only the server agreeing lets go of it. Once nothing is on its way the
    // server is the truth, whatever it says: Undo, another tab or Selecta itself may have moved it on.
    if (latestIntent.current && sending.current > 0 && !sameChoice(latestIntent.current, serverNow.current)) return;
    latestIntent.current = null;
    setIntent(null);
  }, [onServer]);
  const settings: SeamSettings = intent ?? item.seam?.settings ?? {};
  // what the person chose is what's pressed, always. What actually got made is shown beside it
  const requested = settings.move ?? 'auto';
  const state = item.seam?.state;
  // with Selecta choosing, the settings worth offering are the ones for the move it went with
  const inPlay = requested === 'auto' && state?.status === 'ready' && state.style ? state.style : requested;

  useEffect(() => {
    let live = true;
    setOptions(null);
    setProblem('');
    get<SeamOptions>(at(`/mix/${position}/options`))
      .then((data) => live && setOptions(data))
      .catch((error: Error) => live && setProblem(error.message));
    return () => {
      live = false;
    };
  }, [position, item.song_id, previous.song_id, attempt]);

  const change = (changes: SeamSettings) => {
    const next = { ...(latestIntent.current ?? item.seam?.settings ?? {}), ...changes };
    latestIntent.current = next;
    setIntent(next);
    setProblem('');
    sending.current += 1;
    const work = queue.current.then(async () => {
      if (latestIntent.current !== next) return;
      try {
        // anything the person picks is their choice, so it stops being Selecta's to replace
        await post(at(`/mix/${position}/seam`), { ...next, soft: false }, guard);
        // If another setting was selected while this write was travelling, rendering the
        // obsolete one wastes work and could briefly substitute an unintended audio move.
        if (latestIntent.current !== next) return;
        await post(at(`/mix/${position}/render`), undefined, guard);
        if (latestIntent.current !== next) return;
        setProblem('');
        refreshMix();
        notify('Changed that transition. Rendering it now.', true);
      } catch (error) {
        // A failed older request must not delete the user's newer selection or prevent
        // the serialized queue from sending it.
        if (latestIntent.current === next) {
          latestIntent.current = null;
          setIntent(null);
          setProblem(errorText(error));
        }
        // the choice may have been saved even if rendering it wasn't, so ask what's really there
        refreshMix();
      }
    }).finally(() => {
      sending.current -= 1;
      // choosing what's already there changes nothing on the server, so nothing else would let go
      if (latestIntent.current === next && sameChoice(next, serverNow.current)) {
        latestIntent.current = null;
        setIntent(null);
      }
    });
    queue.current = work;
    return work;
  };

  if (problem && !options) return <Problem retry={() => setAttempt((value) => value + 1)}>{problem}</Problem>;
  if (!options) return <Skeleton variant="inspector" label="Working out what’s possible" retry={() => setAttempt((value) => value + 1)} />;

  const move = options.moves.find((option) => option.name === requested) ?? options.moves.find((option) => option.name === inPlay);
  const blends = ['bass_swap_blend', 'filter_sweep'].includes(inPlay);
  const rides = ['vocal_ride', 'word_blend', 'word_exchange'].includes(inPlay);
  const usesCues = ['bass_swap_blend', 'filter_sweep', 'tempo_ramp', 'cut_on_one', 'echo_out', 'delay_throw', 'reverb_wash'].includes(inPlay);
  const usesPhrase = ['word_blend', 'word_exchange', 'phrase_roll', 'word_cut'].includes(inPlay);
  const off = options.moves.filter((option) => !option.available);
  const fellBack = state?.status === 'ready' && !!state.style && requested !== 'auto' && state.style !== requested;
  const askedName = options.moves.find((option) => option.name === requested)?.label ?? cleanMoveName(requested, names);
  const exitRange = cueRange(options.exits);
  const entryRange = cueRange(options.entries);
  const cueProps = problem ? { 'aria-invalid': true as const, 'aria-describedby': problemId } : {};
  return (
    <div className="editor stack">
      {requested === 'stem_studio' && <p className="hint">You shaped this one in the studio.</p>}
      {requested === 'stem_arrange' && (
        <p className="hint">SelectaDJ built this from what’s in the stems, and learns from every one you rate. Open the grid to see or change it.</p>
      )}
      {fellBack && (
        <p className="warn">
          You asked for {askedName}. {state?.label ?? 'Another move'} will play instead, because {askedName} wouldn’t work here. Your choice stays as it is until you change it.
        </p>
      )}
      {item.seam?.too_soon && <p className="warn">Right now this would leave {previous.title} too early. Pick a later place to leave it, or an earlier place to bring in {item.title}.</p>}
      <fieldset>
        <legend>How should this land?</legend>
        <div className="chips moves">
          {options.moves.map((option) => (
            <Action
              key={option.name}
              aria-pressed={requested === option.name}
              disabled={!option.available}
              title={option.reason ?? option.description}
              run={() => change({ move: option.name, bars: undefined, phrase: undefined, exit_bar: undefined, entry_bar: undefined })}
            >
              {option.label}
            </Action>
          ))}
        </div>
        <p className="hint">{move?.description}</p>
        <p className="hint">{options.tempo_gap}% tempo gap, keys {options.keys.join(' and ')}.</p>
        <details className="music-context-help">
          <summary>What do these music terms mean for this transition?</summary>
          <dl>
            <div><dt>Tempo / BPM</dt><dd>Beats per minute measures speed, not energy. A {options.tempo_gap}% gap is the measured tempo difference between these two songs; a larger gap can make some moves harder. It does not prove the mix sounds good or bad.</dd></div>
            <div><dt>Key</dt><dd>{options.keys.length ? `The analysed keys are ${options.keys.join(' and ')}.` : 'Key information is unavailable.'} A key describes a tonal centre; a matching label is not proof of compatible melodies.</dd></div>
            <div><dt>Bars and phrase cues</dt><dd>Bars group beats. The leave and enter controls below use analysed musical boundaries where available; they do not guarantee a satisfying transition.</dd></div>
            <div><dt>Available moves</dt><dd>The choices above come from this exact pair's current analysis. A greyed-out move has a specific reason under “Why moves are greyed out”, rather than being a permanent rule for a genre.</dd></div>
          </dl>
        </details>
        {off.length > 0 && (
          <details className="why-not">
            <summary>Why {off.length === 1 ? 'one move is' : `${off.length} moves are`} greyed out</summary>
            <ul>
              {off.map((option) => (
                <li key={option.name}>
                  <b>{option.label}:</b> {option.reason}
                </li>
              ))}
            </ul>
          </details>
        )}
      </fieldset>

      {(blends || rides) && (
        <fieldset>
          <legend>{blends ? 'How long they overlap' : 'How long B’s band plays under A’s voice'}</legend>
          <div className="chips">
            <Action aria-pressed={settings.bars === undefined} run={() => change({ bars: undefined })}>
              Pick for me
            </Action>
            {(blends ? [4, 8, 16] : [4, 8, 12, 16]).map((bars) => (
              <Action key={bars} aria-pressed={settings.bars === bars} run={() => change({ bars })}>
                {bars} bars
              </Action>
            ))}
          </div>
        </fieldset>
      )}

      {usesPhrase && options.links.length > 1 && (
        <fieldset>
          <legend>Which phrase</legend>
          <div className="chips">
            {options.links.map((link) => (
              <Action
                key={link.phrase}
                aria-pressed={(settings.phrase ?? options.links[0].phrase) === link.phrase}
                title={`“${link.line_a}” into “${link.line_b}”`}
                run={() => change({ phrase: link.phrase })}
              >
                {link.phrase}
              </Action>
            ))}
          </div>
        </fieldset>
      )}

      {usesCues && flagOn('seam_inspector.exact_cues') && (
        <fieldset>
          <legend>Exact cues</legend>
          <div className="cue-row">
            <label>
              <span>Leave <b>{previous.title}</b> at</span>
              <select
                {...cueProps}
                disabled={!options.exits.length}
                value={settings.exit_bar ?? ''}
                onChange={(event) => void change({ exit_bar: event.target.value ? Number(event.target.value) : undefined })}
              >
                <option value="">Wherever’s best</option>
                {options.exits.map((cue) => (
                  <option key={cue.bar} value={cue.bar}>
                    {clock(cue.time)}, {cue.kind}
                  </option>
                ))}
              </select>
              <small className="hint">{exitRange ? `Possible from ${exitRange}.` : 'SelectaDJ hasn’t found another safe place to leave it.'}</small>
            </label>
            <label>
              <span>Bring in <b>{item.title}</b> at</span>
              <select
                {...cueProps}
                disabled={!options.entries.length}
                value={settings.entry_bar ?? ''}
                onChange={(event) => void change({ entry_bar: event.target.value ? Number(event.target.value) : undefined })}
              >
                <option value="">Wherever’s best</option>
                {options.entries.map((cue) => (
                  <option key={cue.bar} value={cue.bar}>
                    {clock(cue.time)}, {cue.kind}
                  </option>
                ))}
              </select>
              <small className="hint">{entryRange ? `Possible from ${entryRange}.` : 'SelectaDJ hasn’t found another safe place to bring it in.'}</small>
            </label>
          </div>
        </fieldset>
      )}
      {problem && <p className="warn" id={problemId} role="alert">{problem}</p>}
    </div>
  );
}

export type InspectorTab = 'listen' | 'change' | 'studio' | 'details';

const TABS: { id: InspectorTab; label: string }[] = [
  { id: 'listen', label: 'Listen' },
  { id: 'change', label: 'Change' },
  { id: 'studio', label: 'Studio' },
  { id: 'details', label: 'Details' },
];

/** Everything about one transition, in one place, for the two songs it's actually between. The pair it
 * belongs to stays on screen while this scrolls, and the editor keys this by that pair, so nothing here
 * can ever act on a different one. */
export function SeamInspector(props: {
  item: MixItem;
  previous: MixItem;
  names: Record<string, string>;
  refreshMix: () => void;
  notify: (message: string, undo?: Undo) => void;
  onListen?: () => void;
  guard: Record<string, string>;
  tab: InspectorTab;
  setTab: (tab: InspectorTab) => void;
  autoPlay: boolean;
  onClose: () => void;
}) {
  const { get, post } = useApi();
  const { item, previous, names, refreshMix, notify, onListen, guard, tab, setTab, autoPlay } = props;
  const seam = item.seam!;
  const state = seam.state;
  const facts = seamFacts(seam, names);
  const layers = seamLayers(seam, names);
  const scope = useContext(MixScope);
  const at = useMixPath();
  const [studio, setStudio] = useState(false);
  const identity = useRef<HTMLDivElement>(null);
  useStickyClearance(identity);
  const [canStudio, setCanStudio] = useState<SeamOptions['studio'] | null>(null);
  const position = item.position;
  const [capabilityError, setCapabilityError] = useState(false);
  const [capabilityAttempt, setCapabilityAttempt] = useState(0);
  const pair = pairKey(scope, previous.song_id, item.song_id, item.position);
  const cleanLabel = state.label ? cleanMoveName(state.label, names) : undefined;
  const stems = useContext(StemSurfacesContext);
  // SF-0221-06: every finished render seen here, so a later one can be compared with it
  useEffect(() => {
    if (state.status === 'ready' && state.key) rememberRender(pair, { key: state.key, label: cleanLabel ?? layers.heard });
  }, [pair, state.status, state.key, cleanLabel, layers.heard]);
  useEffect(() => {
    let live = true;
    setCanStudio(null);
    setCapabilityError(false);
    get<SeamOptions>(at(`/mix/${position}/options`)).then((data) => { if (live) setCanStudio(data.studio ?? { available: false, reason: 'This server does not support Stem Studio for this transition.' }); }).catch(() => { if (live) setCapabilityError(true); });
    return () => { live = false; };
  }, [position, item.song_id, previous.song_id, capabilityAttempt]);
  const rate = async (rating: string) => {
    await post(`/seams/${state.key}/rate`, { rating: state.rating === rating ? 'none' : rating });
    refreshMix();
  };
  const leaveAfter = (seam.settings as SeamSettings & { leave_after?: number }).leave_after;
  const tempo = previous.bpm && item.bpm ? `${Math.round(previous.bpm)} to ${Math.round(item.bpm)} BPM` : null;
  const keys = previous.key && item.key ? `${previous.key} to ${item.key}` : null;
  const on = useFlags();
  const cloudPrepared = useContext(CloudPreparedTransitions);
  const played = useContext(PlayedTransitions);
  const pairId = playedKey(previous.song_id, item.song_id);
  const cloudStatus = state.status === 'none' ? cloudPrepared[pairId] : undefined;
  const scheduledHere = played[pairId];
  const tabs = TABS.filter((item) => item.id !== 'studio' || on('stem_studio'));
  const shownTab = tabs.some((item) => item.id === tab) ? tab : 'listen';
  const statusKind = cloudStatus === 'ready' ? 'ready' : cloudStatus === 'working' ? 'working' : facts.kind;
  const statusWords = cloudStatus === 'ready'
    ? (scheduledHere ? `Ready · ${scheduledHere.label}` : 'Ready · Prepared in your cloud library')
    : cloudStatus === 'working'
      ? 'Rendering in your cloud library…'
      : facts.words;
  return (
    // the feel (ADR-0477): an opened transition arrives (page-title is the page's own travelling name)
    <div className="inspector" data-arrive="">
      <div className="inspector-identity" ref={identity}>
        <p className="inspector-pair"><SongMotif songId={previous.song_id} /><b>{previous.title}</b> <span aria-hidden="true">→</span><span className="visually-hidden"> into </span> <SongMotif songId={item.song_id} /><b>{item.title}</b></p>
        <p className="inspector-scope">
          <span className="inspector-number">Transition {position}</span>
          <span>{scope === null ? 'In the current mix' : 'In a draft'}</span>
          {layers.version && <span>Version {layers.version}</span>}
        </p>
        <p className="inspector-state"><Status kind={statusKind}>{statusWords}</Status></p>
      </div>
      <SeamDiagram seam={seam} from={previous.title} into={item.title} names={names} />
      <Tabs label="This transition" tabs={tabs} current={shownTab} onChange={setTab}>
        {shownTab === 'listen' && (
          <>
            <SeamLayersView seam={seam} names={names} />
            {state.status === 'ready' ? (
              <>
                {/* keyed by what was rendered, so a clip from before a change can't be mistaken for this one */}
                <AudioPreview key={state.key} src={state.preview_url ?? `/api/seams/${state.key}/preview`} startAt={Math.max((state.preview_seam ?? 0) - 8, 0)} autoPlay={autoPlay} label={`${previous.title} into ${item.title}`} />
                {on('ratings') && (
                  <div className="thumbs" role="group" aria-label="Rate this seam">
                    <span>How was it?</span>
                    <Action aria-pressed={state.rating === 'good'} run={() => rate('good')}>Good</Action>
                    <Action aria-pressed={state.rating === 'bad'} run={() => rate('bad')}>Bad</Action>
                  </div>
                )}
                {on('seam_inspector.compare') && <SeamCompare pair={pair} now={{ key: state.key, label: cleanLabel ?? layers.heard }} title={`${previous.title} into ${item.title}`} />}
              </>
            ) : cloudStatus === 'ready' ? (
              <div className="stack">
                <p className="hint">{scheduledHere ? `${scheduledHere.label}. ${scheduledHere.detail}` : 'Prepared in your cloud library and ready for seamless playback.'}</p>
                {on('ratings') && state.key && (
                  <div className="thumbs" role="group" aria-label="Rate this seam">
                    <span>How was it?</span>
                    <Action aria-pressed={state.rating === 'good'} run={() => rate('good')}>Good</Action>
                    <Action aria-pressed={state.rating === 'bad'} run={() => rate('bad')}>Bad</Action>
                  </div>
                )}
              </div>
            ) : cloudStatus === 'working' ? (
              <div className="stack">
                <p className="hint">Rendering this transition in your cloud library…</p>
                <Meter showLabel={false} label="Rendering transition" />
              </div>
            ) : state.status === 'failed' ? (
              <p className="hint">There’s nothing to hear yet, because this one couldn’t be made. Try another move under Change.</p>
            ) : (
              <>
                <p className="hint">{state.status === 'none' ? 'This hasn’t been rendered yet.' : 'You’ll be able to hear it here when it’s done.'}</p>
                {state.status === 'none' && (
                  <Action className="primary" working="Asking…" run={async () => { await post(at(`/mix/${position}/render`), undefined, guard); refreshMix(); }}>
                    Render it
                  </Action>
                )}
              </>
            )}
          </>
        )}
        {shownTab === 'change' && <SeamEditor position={position} item={item} previous={previous} refreshMix={refreshMix} notify={notify} guard={guard} names={names} />}
        {shownTab === 'studio' && (
          <>
            <p className="hint">Both songs’ voice, drums, bass and melody on a grid you can hear straight away. Choose exactly what plays when, or let SelectaDJ arrange it.</p>
            {capabilityError ? <Problem retry={() => setCapabilityAttempt((value) => value + 1)}>Couldn’t check Studio availability.</Problem> : !canStudio ? <Skeleton variant="inspector" label="Checking Studio availability" /> : !canStudio.available ? (
              <div className="stack">
                {stems?.stemMoves && stems.stemMoves.length > 0 && (
                  <div className="stack">
                    <p className="hint">Pick a browser stem transition right here:</p>
                    <div className="row wrap">
                      {stems.stemMoves.map((offered) => (
                        <Action
                          key={offered.move}
                          disabled={!!offered.disabledReason}
                          title={offered.disabledReason}
                          working="Saving…"
                          run={async () => {
                            await post(at(`/mix/${position}/seam`), { move: offered.move }, guard);
                            refreshMix();
                          }}
                        >
                          {offered.label}
                        </Action>
                      ))}
                    </div>
                  </div>
                )}
                <p className="hint">{canStudio.reason}</p>
              </div>
            ) : (
              <button className="primary" onClick={() => setStudio(true)}>Open the Studio</button>
            )}
          </>
        )}
        {shownTab === 'details' && (
          <div className="report">
            {state.status === 'ready' && <h3 className="report-head">What will play</h3>}
            {state.status === 'ready' && cleanLabel && <p>{cleanLabel}</p>}
            {state.why && <p>{state.why}.</p>}
            {facts.asked && cleanLabel && facts.asked !== cleanLabel && <p className="hint">You chose {facts.asked}. What will play is {cleanLabel}.</p>}
            {(leaveAfter !== undefined || state.a_source_start !== undefined || tempo || keys) && <h3 className="report-head">The music</h3>}
            {leaveAfter !== undefined && <p className="hint">Held back to leave {previous.title} after {clock(leaveAfter)}, so it gets played before moving on.</p>}
            {state.a_source_start !== undefined && <p className="hint">Leaves {previous.title} at {clock(state.a_source_start)}. {item.title} carries on from {clock(state.b_source_end ?? 0)}.</p>}
            {(tempo || keys) && <p className="hint">{[tempo, keys].filter(Boolean).join(', keys ')}.</p>}
            {!!state.tried?.length && <h3 className="report-head">What else was tried</h3>}
            {triedWords(state.tried ?? [], names).map((line) => <p className="hint" key={line}>{line}</p>)}
            {!!state.checks?.length && (
              <>
                <h3 className="report-head">Quality checks</h3>
                <p className="hint">Measured on the finished audio. These can’t tell you how it sounds. Only you can.</p>
                <ul>
                  {state.checks.map((check) => (
                    <li key={check.name} className={check.passed ? 'ok' : 'bad'}><Icon name={check.passed ? 'check' : 'warning'} size="compact" /> {check.text}</li>
                  ))}
                </ul>
              </>
            )}
            {!state.why && !state.checks?.length && <p className="hint">There’s nothing to report until this has been rendered.</p>}
          </div>
        )}
      </Tabs>
      {studio && (
        <Workspace title={`${previous.title} into ${item.title}`} onClose={() => setStudio(false)}>
          <Studio
            position={position}
            item={item}
            previous={previous}
            names={names}
            onClose={() => setStudio(false)}
            onUsed={() => refreshMix()}
            onConflict={refreshMix}
            onListen={onListen}
            notify={notify}
            guard={guard}
          />
        </Workspace>
      )}
    </div>
  );
}
