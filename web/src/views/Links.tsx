import { errorText } from '../errors';
import { flagListed, flagOn } from '../flags';
import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { feelParts, onFeelChange } from '../feel/root';
import { SongMotif } from '../ui/MusicObjects';
import { CoverArt } from './CoverArt';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { answerWithin, ApiError, Link, LinkList, MixData, SeamState } from '../api';
import { useApi } from '../requestContext';
import { releaseAudio, takeAudio } from '../audio/focus';
import { cleanMoveName, etaWords } from '../lib';
import { setQuery as setAddressQuery, useQueryParam } from '../router';
import { exploreTabs } from '../shell/manifest';
import { LinkIfThere } from '../shell/PageLink';
import { operationId } from '../state/async';
import { getDraftNames } from '../state/draftNames';
import { keepIfSame, keepUnchangedItems } from '../state/keepUnchanged';
import { orderOf } from '../state/readiness';
import { AudioPreview } from '../ui/AudioPreview';
import { Icon } from '../ui/Icon';
import { Action, Menu, Problem, Status } from '../ui/controls';
import { Skeleton } from '../ui/Skeleton';
import { TermHint } from '../ui/Glossary';
import { LinkTabs, SearchField } from '../ui/primitives';
import { seamFacts } from '../ui/seam';
import { RelationshipMap } from './RelationshipMap';
import { sameApartFromClock } from './clockMemo';
import { LucyHookButton } from './LucyHookButton';
import { AnswerBar, ChordPills, MatchDeckHead } from './MatchDeck';
import { ViewProps } from './shared';

const HARMONIC_OWNER = 'harmonic-discoveries';

type HarmonicDiscovery = {
  id: number; song_a: number; song_b: number; title_a: string; title_b: string;
  artist_a: string; artist_b: string; status: string;
  payload: {
    a_at: number; b_at: number; a_end?: number; b_end?: number; bars: number; transpose: number;
    camelot_a?: string; camelot_b?: string; bpm_a?: number; bpm_b?: number;
  };
};

type Audition = { chords: string[]; bar_starts: number[]; seconds: number; semitones: number };

/** Songs that may share a chord pattern, one pair at a time. One press plays what Selecta detected:
 * the chords it read, each song with those chords underneath, then both at once. Answering moves on
 * to the next pair by itself, so there's nothing to line up and nothing to remember. */
export function HarmonicDiscoveries({ secondsToPrepare }: { onListen?: () => void; secondsToPrepare?: number }) {
  const { get, post } = useApi();
  const [items, setItems] = useState<HarmonicDiscovery[]>([]);
  const alive = useFeelAlive();
  const [loaded, setLoaded] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState('');
  const [skipped, setSkipped] = useState<number[]>([]);
  const [audition, setAudition] = useState<Audition | null>(null);
  const [getting, setGetting] = useState(false);
  const [step, setStep] = useState<number | null>(null);
  const [requestedStep, setRequestedStep] = useState<number | null>(null);
  const [bar, setBar] = useState(-1);
  const [saving, setSaving] = useState(false);
  const reviewing = useRef(false);
  const [unsaved, setUnsaved] = useState<{ target: HarmonicDiscovery; verdict: string } | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const keepGoing = useRef(false);
  const preparingRequest = useRef(0);
  const discoveryChanges = useRef(0);
  // the same answer sent again, because a reply got lost, keeps its name, so it can't count twice
  const verdictNames = useRef(new Map<string, string>());

  const here = useRef(true);
  const loadDiscoveries = useCallback(() => {
    const seen = discoveryChanges.current;
    return get<HarmonicDiscovery[]>('/discoveries').then((rows) => {
      if (!here.current || seen !== discoveryChanges.current) return;
      setItems(rows);
      setLoaded(true);
      setError('');
    }).catch(() => { if (here.current && seen === discoveryChanges.current) setError('Couldn’t load these. Try again in a moment.'); });
  }, []);
  useEffect(() => {
    here.current = true;
    void loadDiscoveries();
    return () => { here.current = false; };
  }, [attempt, loadDiscoveries]);
  // new pairs turn up in spare time; a hidden tab doesn't ask, and asks at once when it's back
  useVisiblePoll(loadDiscoveries, 15000);

  const { waiting, answered, item, following, showing: pairShowing } = usePairsInLine(items, skipped);

  const steps = item
    ? [
        { key: 'chords', label: 'The chords SelectaDJ heard' },
        { key: 'a', label: `${item.title_a}, with those chords` },
        { key: 'b', label: `${item.title_b}, moved to the same key and speed` },
        { key: 'both', label: 'Both at once' },
      ]
    : [];

  const stop = () => {
    audio.current?.pause();
    setStep(null);
    setRequestedStep(null);
    setBar(-1);
    releaseAudio(HARMONIC_OWNER);
  };
  const quietHere = () => {
    keepGoing.current = false;
    audio.current?.pause();
    setStep(null);
    setRequestedStep(null);
    setBar(-1);
  };
  // leaving the page lets the sound go
  useEffect(() => () => {
    audio.current?.pause();
    releaseAudio(HARMONIC_OWNER);
  }, []);
  const playStep = (id: number, index: number) => {
    const player = audio.current;
    if (!player) return;
    takeAudio({ id: HARMONIC_OWNER, label: 'A chord audition', stop: quietHere });
    // Pressing a stage does not prove playback started. Only the media
    // element's "playing" event can move the current-stage marker.
    setStep(null);
    setRequestedStep(index);
    setBar(-1);
    player.src = `/api/discoveries/${id}/hear/${['chords', 'a', 'b', 'both'][index]}`;
    const source = player.src;
    void player.play()?.catch(() => {
      if (player.src !== source) return;
      keepGoing.current = false;
      stop();
      setError('Couldn’t play this audition. Try the stage again.');
    });
  };
  const hear = async (target: HarmonicDiscovery, from = 0) => {
    const request = ++preparingRequest.current;
    setGetting(true);
    setError('');
    try {
      const info = await post<Audition>(`/discoveries/${target.id}/hear`);
      // A skip, a verdict or a newer press may have moved on while this was being prepared, and the
      // old pair must never play then. Which pair is showing is read now, not when this was pressed.
      if (request !== preparingRequest.current || pairShowing.current !== target.id) return;
      setAudition(info);
      keepGoing.current = true;
      playStep(target.id, from);
    } catch (problem) {
      if (request === preparingRequest.current) setError(errorText(problem));
    } finally {
      if (request === preparingRequest.current) setGetting(false);
    }
  };

  // the next pair is ready the moment it's needed
  useEffect(() => {
    if (audition && following) void post(`/discoveries/${following.id}/hear`).catch(() => { /* readying the next pair is a head start; pressing play asks again */ });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [audition, following?.id]);

  // Clear the previous pair before the new controls can be clicked.
  // A passive effect can run after the listener presses Hear on the newly
  // displayed pair and accidentally clear its pending request.
  useLayoutEffect(() => {
    setGetting(false);
    setAudition(null);
    stop();
    if (keepGoing.current && item) void hear(item);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item?.id]);

  const review = async (target: HarmonicDiscovery, verdict: string) => {
    // The state update does not protect against two taps in the same frame.
    // Never dispatch competing answers for the same comparison.
    if (reviewing.current) return;
    reviewing.current = true;
    const asking = `${target.id}:${verdict}`;
    const name = verdictNames.current.get(asking) ?? operationId('verdict');
    verdictNames.current.set(asking, name);
    setSaving(true);
    try {
      discoveryChanges.current += 1;
      await post(`/discoveries/${target.id}/review`, { verdict }, { 'x-operation-id': name });
      verdictNames.current.delete(asking);
      setItems((rows) => rows.map((row) => (row.id === target.id ? { ...row, status: verdict } : row)));
      setError('');
      setUnsaved(null);
    } catch {
      setError('Couldn’t save that. Try again.');
      setUnsaved({ target, verdict });
      return false; // said here, so the button draws no tick
    } finally {
      reviewing.current = false;
      setSaving(false);
    }
  };
  const skip = (target: HarmonicDiscovery) => setSkipped((ids) => [...ids.filter((id) => id !== target.id), target.id]);
  // discover.harmonic_answers_shape_mixes: this computer's planner follows the answers (engine_store.discovery.local_chord_answers)
  const shapes = flagListed('discover.harmonic_answers_shape_mixes');

  // P0036: the heading and what this is about are known before any pair arrives, so they stay real and
  // only the pair itself is a placeholder, in a pair card's place
  const harmonicIntro = (
    <p className="hint">
      SelectaDJ plays you the chords it heard, then each song with them underneath. If they fit both, you’ve got a connection. {shapes
        ? 'Your Yes or No shapes the mixes SelectaDJ makes: a Yes brings the two songs together when both are in a mix, and a No stops SelectaDJ pairing them for harmony.'
        : 'Your answer only teaches SelectaDJ what you hear. It never adds anything to a mix.'}<TermHint term="harmonic-match" />
    </p>
  );
  if (!loaded && !error) {
    return (
      <section className="next-up discoveries">
        <div className="row wrap discoveries-head">
          <h2>Songs that might share chords</h2>
          {/* Keep the mobile heading's second line reserved for the count shown once results arrive. */}
          <span className="hint" aria-hidden="true">Checking…</span>
        </div>
        {harmonicIntro}
        <Skeleton
          variant="pairs"
          lines={1}
          label="Finding harmonic discoveries"
          retry={() => setAttempt((value) => value + 1)}
        />
      </section>
    );
  }
  if (!loaded && error) return <Problem retry={() => setAttempt((value) => value + 1)}>{error}</Problem>;
  // UF-0384-06: nothing found yet points at what would find more, rather than a dead end
  if (!items.length && !error) {
    const words = <p className="lede">No chord matches to hear yet. They turn up as more of your library is analysed. <LinkIfThere to="/workshop">See analysis progress</LinkIfThere></p>;
    return alive ? <div className="links-empty" data-glow=""><RestingPair />{words}</div> : words;
  }
  const listening = step !== null || requestedStep !== null;
  return (
    <section className="next-up discoveries">
      <div className="row wrap discoveries-head">
        <h2>Songs that might share chords</h2>
        {waiting.length > 0 && <span className="hint">{waiting.length} to hear</span>}
      </div>
      {harmonicIntro}
      {error && <p role="alert" className="warn">{error}</p>}
      {unsaved && <Action working="Saving…" waiting={saving} run={() => review(unsaved.target, unsaved.verdict)}>Try saving that again</Action>}
      {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
      <audio
        ref={audio}
        preload="none"
        data-testid="excerpt-player"
        onError={() => { keepGoing.current = false; stop(); setError('This audition clip is unavailable. Prepare it again to retry.'); }}
        onPlaying={() => {
          if (requestedStep !== null) {
            setStep(requestedStep);
            setRequestedStep(null);
          }
        }}
        onTimeUpdate={(event) => {
          if (!audition || event.currentTarget.paused || event.currentTarget.readyState < 2) return;
          const at = event.currentTarget.currentTime;
          let low = 0, high = audition.bar_starts.length;
          while (low < high) {
            const middle = Math.floor((low + high) / 2);
            if (audition.bar_starts[middle] <= at) low = middle + 1;
            else high = middle;
          }
          setBar(low - 1);
        }}
        onEnded={() => {
          if (step !== null && item && step + 1 < steps.length) playStep(item.id, step + 1);
          else stop();
        }}
      />
      {item && (
        <article className="discovery discovery-card" data-pair={`${item.song_a}>${item.song_b}`} data-glow={alive ? '' : undefined} data-arrive={alive ? '' : undefined}>
          <MatchDeckHead
            kind="Chord match, a suggestion to check by ear, not a verified match"
            a={{ id: item.song_a, title: item.title_a, artist: item.artist_a, camelot: item.payload.camelot_a, bpm: item.payload.bpm_a }}
            b={{ id: item.song_b, title: item.title_b, artist: item.artist_b, camelot: item.payload.camelot_b, bpm: item.payload.bpm_b }}
            bars={item.payload.bars}
            transpose={item.payload.transpose}
            // this page speaks of keys and speed, never semitones: the audition's third step says it moves
            badge={false}
            alive={alive}
          />
          <h3 className="visually-hidden">
            {item.title_a}{item.title_a === item.title_b && <small className="link-id"> (song {item.song_a})</small>} <span className="soft">and</span> {item.title_b}{item.title_a === item.title_b && <small className="link-id"> (song {item.song_b})</small>}
          </h3>
          <div className="discovery-actions">
            <button className="primary discovery-hear" disabled={getting} onClick={() => (listening ? (keepGoing.current = false, stop()) : void hear(item))}>
              {getting ? `Getting it ready, ${etaWords(secondsToPrepare ?? 15)}` : listening ? <><Icon name="stop" /> Stop</> : <><Icon name="play" /> Hear blend</>}
            </button>
            <LucyHookButton
              label="Build a mix around these two"
              prompt={`Build a mix around "${item.title_a}" by ${item.artist_a} and "${item.title_b}" by ${item.artist_b}, keeping their harmonic connection together.`}
            />
          </div>
          <p className="discovery-now" role="status">{step !== null ? `Now playing: ${steps[step].label}` : requestedStep !== null ? `Loading stage ${requestedStep + 1}; no audio confirmed yet` : 'Nothing is playing'}</p>
          {audition && (
            <>
              <ol className="discovery-steps" aria-label="Four stages to hear">
                {steps.map((entry, index) => (
                  <li key={entry.key}>
                    <button aria-current={step === index ? 'step' : undefined} onClick={() => playStep(item.id, index)}>
                      <span className="discovery-step-number" aria-hidden="true">{index + 1}</span> {entry.label}
                    </button>
                  </li>
                ))}
              </ol>
              <ChordPills chords={audition.chords} bar={bar} playing={listening} />
            </>
          )}
          <AnswerBar
            a={item.title_a}
            b={item.title_b}
            saving={saving}
            shapes={shapes}
            answer={(verdict) => review(item, verdict)}
            skip={following ? () => skip(item) : undefined}
          />
        </article>
      )}
      {!item && items.length > 0 && <p className="hint">You’ve heard them all.</p>}
      {answered.length > 0 && (
        <details className="didnt">
          <summary>{answered.length} you’ve answered</summary>
          <ul className="answered">
            {answered.map((row) => (
              <li key={row.id}>
                <span>
                  {row.title_a} and {row.title_b}: {row.status === 'approved' ? 'connected' : 'not connected'}
                </span>
                <Action waiting={saving} run={() => review(row, 'new')}>Change</Action>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** Memoised (r8c): typing in the search or a poll that brings back the same link redraws no card. */
/** `live`: the browser runtime, where nothing is rendered ahead and each transition is worked out as the mix plays. */
const LinkCard = memo(function LinkCard({ link, onAdd, names, onRated, drafts, live = false }: { live?: boolean; link: Link; onAdd: (link: Link, move: string, draft: number | null) => Promise<void>; names: Record<string, string>; onRated: () => void; drafts: { id: number; name: string }[] }) {
  const { get, post } = useApi();
  const [move, setMove] = useState(link.move);
  const [cardError, setCardError] = useState('');
  const [rendering, setRendering] = useState(false);
  const renderRequest = useRef(0);
  const [override, setOverride] = useState<SeamState | null>(null);
  const [playing, setPlaying] = useState(false);
  const state = override ?? link.state;
  const busy = state.status === 'queued' || state.status === 'rendering';
  // what was asked for and what you'd really hear are kept apart, and neither says it sounds good
  const facts = seamFacts({ settings: { move }, state }, names);
  const sameName = link.title_a === link.title_b;
  const alive = useFeelAlive();
  const nameA = sameName ? `${link.title_a} (song ${link.a})` : link.title_a;
  const nameB = sameName ? `${link.title_b} (song ${link.b})` : link.title_b;
  const addId = `link-add-${link.a}-${link.b}-${link.phrase.replace(/\W+/g, '-')}`;

  // r8c: a render on its way is followed only while the tab is visible, and a failed check waits
  // longer each time instead of asking every 1.5 s
  const following = override && ['queued', 'rendering'].includes(override.status) ? override.key : null;
  const followFrom = useRef(0);
  useEffect(() => { followFrom.current = renderRequest.current; }, [following, override?.status]);
  useVisiblePoll(() => {
    const key = following;
    const currentRequest = followFrom.current;
    if (!key) return;
    return get<SeamState>(`/seams/${key}`).then((next) => {
      if (currentRequest !== renderRequest.current) return;
      // A response for an older render key cannot replace the new result.
      setOverride((current) => current?.key === key && ['queued', 'rendering'].includes(current.status) ? next : current);
    });
  }, 1500, following !== null, { backoff: true });

  const render = async (name: string) => {
    const request = ++renderRequest.current;
    setMove(name);
    setCardError('');
    setRendering(true);
    try {
      // no answer frees the move buttons after the limit; a late answer still lands if nothing newer was asked
      const result = await answerWithin(post<SeamState>('/seams', { a: link.a, b: link.b, move: name, phrase: link.phrase }), undefined, (late) => {
        if (request === renderRequest.current) setOverride(late);
      });
      if (request === renderRequest.current) { setOverride(result); setPlaying(true); }
    } catch (error) { if (request === renderRequest.current) setCardError(errorText(error)); return false; }
    finally { if (request === renderRequest.current) setRendering(false); }
  };
  const rate = async (rating: string) => {
    const request = renderRequest.current;
    const key = state.key;
    const result = await post<SeamState>(`/seams/${key}/rate`, { rating });
    // If a new style was chosen during the rating request, its render result
    // must not be displaced by the older rated audio key.
    if (request !== renderRequest.current) return;
    setOverride(result);
    onRated();
  };

  return (
    <article className={`link-card ${state.status}`} data-lift={alive ? '' : undefined} data-glow={alive ? '' : undefined}>
      {/* CI-0176-01: each shared phrase, title and lyric line sets its own direction, so a right-to-left
          or mixed-script line stays whole and readable beside a left-to-right one */}
      <p className="link-kind">Word connection, in playing order</p>
      <h2 className="phrase" dir="auto">“{link.phrase}”</h2>
      {/* MP-0292-01/06: which song ends the line and which opens the next is spelled out, and two songs
          with the same name are told apart by their exact recording IDs */}
      <p className="link-handoff" data-song={link.a}>
        {alive && <CoverArt seed={link.a} songId={link.a} size="small" />}
        <small className="link-order">From</small> <b dir="auto">{link.title_a}</b>{sameName && <small className="link-id"> (song {link.a})</small>} <span dir="auto">{link.artist_a}</span>
        <q dir="auto">{link.line_a}</q>
      </p>
      <p className="link-handoff" data-song={link.b}>
        {alive && <CoverArt seed={link.b} songId={link.b} size="small" />}
        <small className="link-order">Into</small> <b dir="auto">{link.title_b}</b>{sameName && <small className="link-id"> (song {link.b})</small>} <span dir="auto">{link.artist_b}</span>
        <q dir="auto">{link.line_b}</q>
      </p>
      <div className="chips" role="group" aria-label="Which move">
        {link.moves.map((name) => (
          <Action key={name} waiting={rendering} aria-pressed={move === name} run={() => render(name)}>
            {cleanMoveName(name, names)}
          </Action>
        ))}
      </div>
      {/* the browser renders nothing ahead, so there is no render state or render button to show */}
      {!live && <p className="link-status"><Status kind={facts.kind}>{facts.words}</Status></p>}
      {facts.asked && state.status === 'ready' && state.label && facts.asked !== state.label && <p className="hint">You asked for {facts.asked}. What you’d hear is {state.label}.</p>}
      {cardError && <p className="warn" role="alert">{cardError}</p>}
      {state.status === 'failed' && <p className="warn">{state.error}</p>}
      {state.status === 'ready' && !state.passed && <p className="warn">This one has a rough spot. Hear it and decide.</p>}
      <div className="row wrap">
        {live ? null : state.status === 'ready' ? (
          <button className="primary" onClick={() => setPlaying(!playing)}>{playing ? 'Hide' : 'Play it'}</button>
        ) : (
          <Action className="primary" disabled={busy} waiting={rendering} working="Starting…" run={() => render(move)}>
            {busy ? 'Rendering…' : state.status === 'failed' ? 'Try again' : 'Render it now'}
          </Action>
        )}
        {flagOn('drafts') && drafts.length ? (
          <Menu label="Add both to…">
            <Action role="menuitem" run={() => onAdd(link, move, null)}>Your current mix</Action>
            {drafts.map((draft) => (
              <Action role="menuitem" key={draft.id} run={() => onAdd(link, move, draft.id)}>{draft.name}</Action>
            ))}
          </Menu>
        ) : (
          <Action working="Adding…" aria-describedby={addId} run={() => onAdd(link, move, null)}>Add both to the mix</Action>
        )}
        {flagOn('ratings') && state.status === 'ready' && (
          <span className="pair" role="group" aria-label="Rate this link">
            <Action aria-pressed={state.rating === 'good'} run={() => rate('good')}>Good</Action>
            <Action aria-pressed={state.rating === 'bad'} run={() => rate('bad')}>Bad</Action>
          </span>
        )}
      </div>
      <p className="hint link-destination" id={addId}>
        Adds {nameA}, then {nameB}, joined by this transition, both at once or neither. They go at the end of {flagOn('drafts') && drafts.length ? 'the mix you choose: your current mix or one draft' : 'your current mix'}, or beside whichever of the two is already there.
        {/* GP-0260-07: a shared phrase is evidence for a pair, not a finished transition, so the add
            line says which of the two it is offering right now */}
        <span className="link-evidence" data-evidence={state.status === 'ready' ? 'rendered' : state.status === 'failed' ? 'failed' : 'candidate'}>
          {' '}{state.status === 'ready'
            ? state.passed === false ? 'The transition is rendered, with a rough spot.' : 'The transition is rendered and is what you’d hear.'
            : state.status === 'failed'
              ? 'This transition didn’t render, so for now the shared words are only a match to check.'
              : live
                ? 'Nothing is rendered ahead here: the shared words are a match to check, and SelectaDJ works the transition out in your browser as the mix plays.'
                : 'The transition isn’t rendered yet: the shared words are a match to check, and SelectaDJ renders it after they go in.'}
        </span>
      </p>
      {state.status === 'ready' && playing && (
        // keyed by what was rendered, so a clip from before a change can't be taken for this one
        <AudioPreview key={state.key} autoPlay src={`/api/seams/${state.key}/preview`} startAt={Math.max((state.preview_seam ?? 0) - 8, 0)} label={`${nameA} into ${nameB}`} />
      )}
    </article>
  );
});

function LinksView({ mix, setMixData, setView, notify, status, analysisAvailable = true, tab = 'words' }: ViewProps & { tab?: 'words' | 'harmonic' }) {
  const { get, post } = useApi();
  // it's in the address, so a search survives a reload, a shared link and coming Back
  const addressQuery = useQueryParam('q') ?? '';
  const [query, setQuery] = useState(addressQuery);
  // The URL is authoritative across reload, Back and Forward. A history
  // navigation must update the search input as well as the result set.
  // a new addressQuery resets this during render, without an effect's extra pass
  const [seenAddressQuery, setSeenAddressQuery] = useState(addressQuery);
  if (seenAddressQuery !== addressQuery) { setSeenAddressQuery(addressQuery); setQuery(addressQuery); }
  const [data, setData] = useState<LinkList | null>(null);
  const [failed, setFailed] = useState(false);
  const [drafts, setDrafts] = useState<{ id: number; name: string }[]>([]);
  const asked = useRef(0);
  // The same pair sent again after a lost response keeps its operation ID.
  // A confirmed success, or a definitive invalid request, clears the key.
  const pairOperations = useRef(new Map<string, string>());

  const load = () => {
    asked.current += 1;
    const mine = asked.current;
    return get<LinkList>(`/links?q=${encodeURIComponent(query)}&limit=60`)
      .then((next) => {
        if (mine !== asked.current) return;
        if (!Array.isArray(next?.links)) {
          setFailed(true);
          return;
        }
        // r8c: the same answer keeps what's shown, and unchanged links keep their objects
        setData((before) => (before ? keepIfSame(before, { ...next, links: keepUnchangedItems(before.links, next.links) }) : next));
        setFailed(false);
      })
      .catch(() => { if (mine === asked.current) setFailed(true); return false as const; });
  };

  useEffect(() => {
    if (tab !== 'words') return;
    const wait = window.setTimeout(() => {
      void load();
      setAddressQuery({ q: query || null });
    }, 200);
    return () => window.clearTimeout(wait);
  }, [query, tab]);

  // Selecta prepares links in spare time; refresh after returning to the
  // tab without burning requests while the listener is elsewhere.
  useVisiblePoll(load, 6000, tab === 'words');

  useEffect(() => {
    // The browser's pair cards only add to the current mix, so they need no draft names.
    if (analysisAvailable && flagOn('drafts')) getDraftNames().then((list) => setDrafts(list.drafts)).catch(() => {});
  }, []);

  // Both songs and their transition must insert atomically. The mix-order
  // guard prevents an old card acting on a newer current mix or draft.
  const add = async (link: Link, move: string, draft: number | null) => {
    const identity = JSON.stringify([link.a, link.b, move, link.phrase, draft]);
    let operation = pairOperations.current.get(identity);
    if (!operation) {
      operation = operationId('pair');
      pairOperations.current.set(identity, operation);
    }
    try {
      const order = draft === null
        ? orderOf(mix)
        : orderOf((await get<MixData>(`/mix?draft=${draft}`)).mix);
      const answer = await post<MixData>(
        `/mix/pair${draft === null ? '' : `?draft=${draft}`}`,
        { a: link.a, b: link.b, move, phrase: link.phrase },
        { 'x-mix-order': order, 'x-operation-id': operation },
      );
      pairOperations.current.delete(identity);
      if (draft === null) {
        setMixData(answer);
        notify(`Added “${link.phrase}” to your mix.`, true);
        if (flagOn('editor')) setView('Edit');
      } else {
        // Undo takes back this addition in that draft only, and only while the draft is as it was left.
        const left = orderOf(answer.mix);
        notify(`Added “${link.phrase}” to ${answer.name}. What’s playing hasn’t changed.`, async () => {
          await post<MixData>(`/mix/undo?draft=${draft}`, undefined, { 'x-mix-order': left });
        });
      }
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) pairOperations.current.delete(identity);
      throw error;
    }
  };

  // r8c: the cards are memoised, so they're handed callbacks that keep their identity
  const latest = useRef({ add, load });
  latest.current = { add, load };
  const onAdd = useCallback((link: Link, move: string, draft: number | null) => latest.current.add(link, move, draft), []);
  const onRated = useCallback(() => void latest.current.load(), []);

  const alive = useFeelAlive();
  const worked = data?.links.filter((link) => link.worked) ?? [];
  const didnt = data?.links.filter((link) => !link.worked) ?? [];
  const card = (link: Link) => (
    <LinkCard
      key={`${link.phrase}-${link.a}-${link.b}`}
      link={link}
      names={status.moves}
      drafts={drafts}
      live={!analysisAvailable}
      onAdd={onAdd}
      onRated={onRated}
    />
  );

  return (
    <main className="page browse" id="main">
      <LinkTabs label="Make a Mix" items={exploreTabs()} current={tab === 'harmonic' ? '/discover/harmonic' : '/discover'} />
      <h1 className="display small">{tab === 'harmonic' ? 'Harmonic matches' : 'Word connections'}</h1>
      {tab === 'harmonic' && <HarmonicDiscoveries secondsToPrepare={status.eta?.jobs.audition} />}
      {tab === 'words' && (
        <>
          <p className="lede">
            One song ends a line on these words, another opens a line with them, {analysisAvailable
              ? <>and the music fits too. SelectaDJ prepares the best ones in the background, so they’re ready to play.</>
              : <>found from your songs’ lyrics. Pair two songs and SelectaDJ works out the transition as the mix plays.</>}<TermHint term="word-link" />
          </p>
          {data && data.preparing > 0 && (
            <p className="hint" role="status">
              {data.prepared} of the best {data.preparing} are ready. Your mix always renders first.
              {data.prepared < data.preparing && data.eta ? ` The rest take ${etaWords(data.eta)} of spare time.` : ''}
            </p>
          )}
          <SearchField label="Search shared words" value={query} onChange={setQuery} placeholder="Look for a word, like night or love" />
          {failed && data === null && <Problem retry={load}>Couldn’t search your lyrics. Nothing’s lost.</Problem>}
          {failed && data !== null && (
            <div className="row wrap" role="status">
              <span className="warn">Can’t check for new ones right now, so what’s shown may be out of date.</span>
              <Action working="Checking…" run={load}>Try again</Action>
            </div>
          )}
          {data === null && !failed && (
            <Skeleton variant="pairs" lines={4} label="Searching your lyrics" retry={() => void load()} />
          )}
          {data?.links.length === 0 && (() => {
            const words = (
              <p className="lede">
                {query ? `No links on “${query}” yet. ` : analysisAvailable ? 'No links yet. Analysing more songs will find more. ' : 'No links yet. More appear as lyrics are found for more of your songs.'}
                {query ? <button type="button" onClick={() => setQuery('')}>Clear search</button> : analysisAvailable && <LinkIfThere to="/workshop">See analysis progress</LinkIfThere>}
              </p>
            );
            // with the feel on, the same words rest beside two song marks waiting to be joined
            return alive ? <div className="links-empty" data-glow=""><RestingPair />{words}</div> : words;
          })()}
          {flagOn('discover.relationship_map') && data && <RelationshipMap links={data.links} />}
          {/* the cards arrive one after another; feel-account.css numbers them (data-stagger='auto') */}
          <div className="link-grid" data-stagger={alive ? 'auto' : undefined}>{worked.map(card)}</div>
          {didnt.length > 0 && (
            <details className="didnt">
              <summary>{didnt.length} didn’t work so well</summary>
              <p className="hint">Still here to hear or try again. Each one says what actually happened.</p>
              <div className="link-grid" data-stagger={alive ? 'auto' : undefined}>{didnt.map(card)}</div>
            </details>
          )}
        </>
      )}
    </main>
  );
}

/** Whether any part of the feel is on; Discover's covers, lifts and resting drawing appear only
 * then, so with every app.feel_* flag off the page is exactly as it was. */
/** The pairs waiting for an answer, the one being looked at first. A background refresh can bring
 * new pairs in ahead of it; it stays put until it is answered or skipped, so nobody loses their
 * place (P0099), and skipped pairs go last. `showing` holds the id of the pair on show. Used here
 * and by the cloud's harmonic matches (cloud/BrowserHarmonicMatches.tsx). */
export function usePairsInLine<T extends { id: number; status: string }>(items: readonly T[], skipped: readonly number[]) {
  const showing = useRef<number | undefined>(undefined);
  const before = showing.current !== undefined && !skipped.includes(showing.current) ? showing.current : undefined;
  const waiting = items
    .filter((row) => row.status === 'new')
    .sort((a, b) => Number(skipped.includes(a.id)) - Number(skipped.includes(b.id)) || Number(b.id === before) - Number(a.id === before));
  const answered = items.filter((row) => row.status !== 'new');
  showing.current = waiting[0]?.id;
  return { waiting, answered, item: waiting[0], following: waiting[1], showing };
}

export function useFeelAlive(): boolean {
  return useSyncExternalStore(onFeelChange, () => feelParts().length > 0, () => false);
}

/** Two song marks side by side with nothing joining them yet: Discover's empty state, at rest.
 * Decoration only; the words beside it say what is going on. */
export function RestingPair() {
  return (
    <span className="links-empty-pair" aria-hidden="true">
      <SongMotif songId={7} large />
      <span className="links-empty-gap" />
      <SongMotif songId={12} large />
    </span>
  );
}

/** r8c: Discover never shows the music clock, so a tick of it doesn't redraw sixty cards. */
export const Links = memo(LinksView, sameApartFromClock<ViewProps & { tab?: 'words' | 'harmonic' }>());
