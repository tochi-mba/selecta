import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import './cloudMusic.css';
import '../styles/match-deck.css';
import { musicHome, type MusicHome } from '../copy';
import type { MediaResolver } from '../media';
import { releaseAudio, takeAudio } from '../audio/focus';
import { useLucyPageContext } from '../lucy/LucyHost';
import { useApi } from '../requestContext';
import { exploreTabs } from '../shell/manifest';
import { operationId } from '../state/async';
import { Icon } from '../ui/Icon';
import { Action, Problem, Skeleton } from '../ui/controls';
import { LinkTabs } from '../ui/primitives';
import { useVisiblePoll } from '../ui/useVisiblePoll';
import { answersShapeMixesOn, harmonicBackgroundOn, harmonicMatchesOn } from './accountDiscoveries';
import type { AccountProgress, BrowserAudition, BrowserDiscovery, ChordAudition, EdgeAudition, ProfileProgress } from './deviceMusicDiscoveries';
import { chordSteps, makeChordAudition } from './harmonicAudition';
import { accountWords, emptyWords, introWords } from './harmonicWords';
import { CoverArt } from '../views/CoverArt';
import { RestingPair, useFeelAlive } from '../views/Links';
import { LucyHookButton } from '../views/LucyHookButton';

const OWNER = 'browser-harmonic-matches';
/** While the account still has songs to compare, one more sweep call this often (the server allows 20 a minute). */
export const CATCH_UP_MS = 4000;

type Held =
  | { id: number; kind: 'browser_edges'; plan: EdgeAudition; urls: string[] }
  | { id: number; kind: 'chords'; plan: ChordAudition; urls: string[] };

/** Make a Mix > Harmonic matches in Cloud (cloud.browser_harmonic, cloud.harmonic_matches).
 *
 * With cloud.harmonic_matches on, the account's chord matches come first: the Desktop's
 * bar-by-bar chord search over every song the account has measured (the cloud studio's songs
 * from the cloud library and the songs a device measured), compared a few seconds at a time
 * while this page is open. Hearing one plays the chords SelectaDJ read and each song's matching
 * bars with them underneath, as the Desktop's audition does (harmonicAudition.ts), from wherever
 * each song plays. A Yes or No on one is kept with the account and, with
 * cloud.harmonic_answers_shape_mixes, shapes the mixes the account's planner makes (the intro says how).
 *
 * Songs only on this device that the account hasn't measured are still paired by their
 * whole-song key profiles, measured here (cloud.browser_harmonic); their audition plays the end
 * of one song and then the start of the other, as recorded, and answers stay in this browser.
 * The words on the page say which is which, for music in the cloud library, on this device or both.
 */
export function BrowserHarmonicMatches({ resolveTrack, hearTrack, home }: {
  /** This device's own files: a key-profile pair is heard from them. */
  resolveTrack: MediaResolver;
  /** Where any song plays from (this device, then the cloud library): a chord match is heard from it. */
  hearTrack?: MediaResolver;
  /** Where the account's music lives; read from the copy layer when left out. */
  home?: MusicHome;
}) {
  const { get, post } = useApi();
  const where = home ?? musicHome();
  const whole = harmonicMatchesOn();
  const [items, setItems] = useState<BrowserDiscovery[]>([]);
  const [progress, setProgress] = useState<ProfileProgress | null>(null);
  // with the feel on: the pair's covers, the two measured keys lit, and a resting drawing when empty
  const alive = useFeelAlive();
  const [loaded, setLoaded] = useState(false);
  const loadedRef = useRef(false);
  loadedRef.current = loaded;
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState('');
  const [skipped, setSkipped] = useState<number[]>([]);
  const [getting, setGetting] = useState(false);
  const [step, setStep] = useState<number | null>(null);
  const [bar, setBar] = useState(-1);
  const [saving, setSaving] = useState(false);
  const [held, setHeld] = useState<Held | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const audition = useRef<Held | null>(null);
  const asking = useRef(0);
  const reviewing = useRef(false);
  const here = useRef(true);
  const changes = useRef(0);

  const load = useCallback(() => {
    const seen = changes.current;
    return Promise.all([get<BrowserDiscovery[]>('/discoveries'), get<ProfileProgress>('/discoveries/progress')]).then(([rows, measured]) => {
      if (!here.current || seen !== changes.current) return;
      setItems(rows);
      setProgress(measured);
      setLoaded(true);
      setError('');
    }).catch(() => {
      if (!here.current || seen !== changes.current) return;
      // pairs already on screen stay put; a failed refresh says nothing and the next poll tries again
      setError(loadedRef.current ? '' : 'Couldn’t load these. Try again in a moment.');
    });
  }, [get]);
  useEffect(() => {
    here.current = true;
    void load();
    return () => { here.current = false; };
  }, [attempt, load]);
  // songs are measured in spare time, so new pairs turn up while the page is open
  useVisiblePoll(load, 15000);

  // cloud.harmonic_matches: while songs are left to compare, the account's sweep goes on a few
  // seconds at a time, and the list is read again whenever it compared more
  const account = progress?.account ?? null;
  const comparing = !!account && account.swept + account.unreadable < account.songs;
  const catchUp = useCallback(() => post<AccountProgress | null>('/discoveries/catch-up').then((next) => {
    if (!here.current || !next) return;
    setProgress((before) => (before ? { ...before, account: next } : before));
    if ((next.swept_now ?? 0) > 0) void load();
  }).catch(() => undefined), [post, load]);
  // cloud.harmonic_background: SelectaDJ compares them in the background; the 15 s read above
  // brings the progress, and the page never asks for a sweep
  const background = whole && harmonicBackgroundOn();
  useVisiblePoll(catchUp, CATCH_UP_MS, whole && comparing && !background);

  // the pair being looked at stays put until it is answered or skipped
  const showing = useRef<number | undefined>(undefined);
  const before = showing.current !== undefined && !skipped.includes(showing.current) ? showing.current : undefined;
  const waiting = items
    .filter((row) => row.status === 'new')
    .sort((a, b) => Number(skipped.includes(a.id)) - Number(skipped.includes(b.id)) || Number(b.id === before) - Number(a.id === before));
  const answered = items.filter((row) => row.status !== 'new');
  const item = waiting[0];
  showing.current = item?.id;
  const following = waiting[1];
  // an account pair is a chord match: with cloud.harmonic_matches it is heard as the Desktop's is
  const fromAccount = item?.payload.method === 'chord_sequence_account';
  const chordsHere = !!item && fromAccount && whole;

  const forget = () => {
    const kept = audition.current;
    audition.current = null;
    setHeld(null);
    if (kept) kept.urls.forEach((url) => URL.revokeObjectURL(url));
  };
  const quiet = () => {
    asking.current += 1;
    audio.current?.pause();
    setStep(null);
    setBar(-1);
    setGetting(false);
  };
  const stop = () => {
    quiet();
    releaseAudio(OWNER);
  };
  useEffect(() => () => {
    audio.current?.pause();
    releaseAudio(OWNER);
    forget();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // a new pair starts quiet, with the last pair's audio let go
  useLayoutEffect(() => {
    stop();
    forget();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item?.id]);

  const playPart = (part: number) => {
    const player = audio.current;
    const kept = audition.current;
    if (!player || !kept || part >= kept.urls.length) return;
    takeAudio({ id: OWNER, label: 'A harmonic match preview', stop: quiet });
    player.src = kept.urls[part];
    if (kept.kind === 'browser_edges') {
      const stretch = part === 0 ? kept.plan.a : kept.plan.b;
      // the start is set once the file's length is known, or the jump can be lost
      player.addEventListener('loadedmetadata', () => { player.currentTime = stretch.from; }, { once: true });
    }
    setStep(part);
    setBar(-1);
    const source = player.src;
    void player.play()?.catch(() => {
      if (player.src !== source) return;
      stop();
      setError('Couldn’t play this preview. Try again.');
    });
  };

  const hear = async (target: BrowserDiscovery, from = 0) => {
    const request = ++asking.current;
    setGetting(true);
    setError('');
    try {
      if (audition.current?.id !== target.id) {
        forget();
        const plan = await post<BrowserAudition>(`/discoveries/${target.id}/hear`);
        let made: Held;
        if (plan.kind === 'chords') {
          made = { id: target.id, kind: 'chords', plan, urls: await makeChordAudition(plan, hearTrack ?? resolveTrack) };
        } else {
          const [one, two] = await Promise.all([resolveTrack(plan.a.song), resolveTrack(plan.b.song)]);
          if (!one || !two) throw new Error('One of these songs can’t be read on this device right now. Connect your music again to hear it.');
          const [bytesA, bytesB] = await Promise.all([one.data(), two.data()]);
          made = { id: target.id, kind: 'browser_edges', plan, urls: [URL.createObjectURL(new Blob([bytesA])), URL.createObjectURL(new Blob([bytesB]))] };
        }
        if (request !== asking.current || showing.current !== target.id) {
          made.urls.forEach((url) => URL.revokeObjectURL(url));
          return;
        }
        audition.current = made;
        setHeld(made);
      }
      if (request !== asking.current || showing.current !== target.id) return;
      playPart(from);
    } catch (problem) {
      if (request === asking.current) setError((problem as Error).message);
    } finally {
      if (request === asking.current) setGetting(false);
    }
  };

  const review = async (target: BrowserDiscovery, verdict: 'approved' | 'rejected' | 'new') => {
    if (reviewing.current) return;
    reviewing.current = true;
    setSaving(true);
    try {
      changes.current += 1;
      await post(`/discoveries/${target.id}/review`, { verdict }, { 'x-operation-id': operationId('verdict') });
      setItems((rows) => rows.map((row) => (row.id === target.id ? { ...row, status: verdict } : row)));
      setError('');
    } catch {
      setError('Couldn’t save that. Try again.');
      return false; // said here, so the button draws no tick
    } finally {
      reviewing.current = false;
      setSaving(false);
    }
  };

  // the device's key-profile measuring, said only where this device has songs to measure
  const measuring = !progress || progress.songs === 0 ? ''
    : progress.measured + progress.unreadable < progress.songs
      ? `${progress.measured} of ${progress.songs} songs on this device measured so far. The rest are measured in spare time, and more pairs can turn up.`
      : `All ${progress.measured} songs on this device that can be measured have been.`;
  const sweepLines = whole && account ? accountWords(account, progress?.songs ?? 0, background) : [];
  const intro = (
    <>
      <p className="hint">{introWords({ whole, home: where, keyPairs: (progress?.songs ?? 0) > 0, shapes: whole && answersShapeMixesOn() })}</p>
      {sweepLines.map((line) => <p key={line} className="hint" role="status">{line}</p>)}
      {measuring && <p className="hint" role="status">{measuring}</p>}
    </>
  );
  const steps: string[] = !item ? []
    : chordsHere
      ? (held?.kind === 'chords' && held.id === item.id ? chordSteps(held.plan, { a: item.title_a, b: item.title_b }).slice(0, held.urls.length) : chordSteps(null, { a: item.title_a, b: item.title_b })).map((one) => one.label)
      : pairSteps(item);
  // the chords under the step that is playing: A's bars for the chords, A and both; B's for B
  const strip = held?.kind === 'chords' && held.id === item?.id
    ? (step === 2 ? { chords: held.plan.b_chords, starts: held.plan.b_bar_starts } : { chords: held.plan.chords, starts: held.plan.bar_starts })
    : null;
  const shift = item ? Math.abs(item.payload.transpose > 6 ? item.payload.transpose - 12 : item.payload.transpose) : 0;
  const pageContext = useMemo(
    () => (item ? {
      surface: 'harmonic' as const,
      label: `Harmonic: ${item.title_a} + ${item.title_b}`,
      selectedSongIds: [item.song_a, item.song_b],
    } : { surface: 'harmonic' as const, label: 'Harmonic matches' }),
    [item],
  );
  useLucyPageContext(pageContext);
  const shiftBadge = shift === 0
    ? `Exact key · ${item?.payload.bars ?? 8} bars`
    : shift <= 2
      ? `Move ${shift} semitone${shift === 1 ? '' : 's'} · ${item?.payload.bars ?? 8} bars`
      : `Move ${shift} semitones · best on instrumental`;

  let body;
  if (!loaded && !error) {
    body = <Skeleton variant="pairs" lines={1} label="Finding harmonic matches" retry={() => setAttempt((value) => value + 1)} />;
  } else if (!loaded && error) {
    body = <Problem retry={() => setAttempt((value) => value + 1)}>{error}</Problem>;
  } else if (!items.length && !error) {
    const words = <p className="lede">{emptyWords({ whole, account, deviceSongs: progress?.songs ?? 0, deviceDone: !!progress && progress.measured + progress.unreadable >= progress.songs })}</p>;
    body = alive ? <div className="links-empty" data-glow=""><RestingPair />{words}</div> : words;
  } else {
    body = (
      <>
        {error && <p role="alert" className="warn">{error}</p>}
        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
        <audio
          ref={audio}
          preload="none"
          data-testid="excerpt-player"
          onError={() => { if (step !== null) { stop(); setError('This preview couldn’t play. Try again.'); } }}
          onTimeUpdate={(event) => {
            const kept = audition.current;
            if (!kept || step === null) return;
            const at = event.currentTarget.currentTime;
            if (kept.kind === 'chords') {
              const starts = step === 2 ? kept.plan.b_bar_starts : kept.plan.bar_starts;
              setBar(starts.filter((start) => start <= at).length - 1);
              return;
            }
            const end = step === 0 ? kept.plan.a.to : kept.plan.b.to;
            if (at >= end - 0.05) {
              if (step === 0) playPart(1);
              else stop();
            }
          }}
          onEnded={() => {
            const kept = audition.current;
            if (step !== null && kept && step + 1 < kept.urls.length) playPart(step + 1);
            else stop();
          }}
        />
        {item && (
          <article className="discovery discovery-card" data-pair={`${item.song_a}>${item.song_b}`} data-glow={alive ? '' : undefined} data-arrive={alive ? '' : undefined}>
            <div className="discovery-eyebrow">
              <p className="link-kind">{fromAccount && whole ? 'Chord match, a suggestion to check by ear, not a verified match' : 'Key match, a suggestion to check by ear, not a verified match'}</p>
              <span className={`discovery-shift-badge ${shift === 0 ? 'natural' : shift <= 2 ? 'subtle' : 'extended'}`}>
                {shiftBadge}
              </span>
            </div>
            <div className="discovery-deck">
              <div className="discovery-deck-song">
                {alive && <CoverArt seed={item.song_a} songId={item.song_a} size="small" />}
                <div className="discovery-deck-meta">
                  <strong className="discovery-deck-title">{item.title_a}</strong>
                  <span className="hint">{item.artist_a}</span>
                  {item.payload.camelot_a && <span className="discovery-key">{item.payload.camelot_a}</span>}
                </div>
              </div>
              <div className="discovery-deck-bridge" aria-hidden="true">
                <span className="discovery-deck-dots" />
                <span className="discovery-deck-pill">{item.payload.bars} bars</span>
                <span className="discovery-deck-dots" />
              </div>
              <div className="discovery-deck-song">
                {alive && <CoverArt seed={item.song_b} songId={item.song_b} size="small" />}
                <div className="discovery-deck-meta">
                  <strong className="discovery-deck-title">{item.title_b}</strong>
                  <span className="hint">{item.artist_b}</span>
                  {item.payload.camelot_b && <span className="discovery-key">{item.payload.camelot_b}</span>}
                </div>
              </div>
            </div>
            <h3 className="visually-hidden">{item.title_a} <span className="soft">{chordsHere ? 'and' : 'into'}</span> {item.title_b}</h3>
            {chordsHere ? (
              <p className="hint">
                {item.payload.camelot_a && item.payload.camelot_b ? `Keys: ${item.payload.camelot_a} and ${item.payload.camelot_b}. ` : ''}Their chords line up for {item.payload.bars} bars{shift !== 0 ? ` once the second is moved ${shift} semitone${shift === 1 ? '' : 's'}` : ''}. If the chords fit both songs, you’ve got a connection.
              </p>
            ) : fromAccount ? (
              <p className="hint">
                {item.payload.camelot_a && item.payload.camelot_b ? `Keys: ${item.payload.camelot_a} and ${item.payload.camelot_b}. ` : ''}Their chords line up for {item.payload.bars} bars{item.payload.transpose !== 0 ? ` with one moved ${Math.abs(item.payload.transpose)} semitone${Math.abs(item.payload.transpose) === 1 ? '' : 's'}` : ''}, and the preview plays both as recorded.
              </p>
            ) : (
            <p className="hint">
              {alive
                ? <>Measured here: <b className="discovery-key">{item.payload.key_a} ({item.payload.camelot_a})</b> and <b className="discovery-key">{item.payload.key_b} ({item.payload.camelot_b})</b>.</>
                : <>Measured here: {item.payload.key_a} ({item.payload.camelot_a}) and {item.payload.key_b} ({item.payload.camelot_b}).</>}
              {item.payload.transpose !== 0 && ` Their profiles line up most closely with one moved ${Math.abs(item.payload.transpose)} semitone${Math.abs(item.payload.transpose) === 1 ? '' : 's'}, but the keys already sit together, and the preview plays both as recorded.`}
            </p>
            )}
            <div className="discovery-actions">
              <button className="primary" disabled={getting} onClick={() => (step !== null ? stop() : void hear(item))}>
                {getting ? 'Getting it ready…' : step !== null ? <><Icon name="stop" /> Stop</> : chordsHere ? <><Icon name="play" /> Hear what SelectaDJ heard</> : <><Icon name="play" /> Hear one into the other</>}
              </button>
              <LucyHookButton
                label="Build a mix around these two"
                prompt={`Build a smooth mix built around "${item.title_a}" by ${item.artist_a} and "${item.title_b}" by ${item.artist_b}, keeping their harmonic connection together.`}
              />
            </div>
            <p className="discovery-now" role="status">{step !== null && steps[step] ? `Now playing: ${steps[step]}` : 'Nothing is playing'}</p>
            <ol className="discovery-steps" aria-label={chordsHere ? `${steps.length === 4 ? 'Four' : 'Three'} stages to hear` : 'Two parts to hear'}>
              {steps.map((label, index) => (
                <li key={label}>
                  <button
                    aria-current={step === index ? 'step' : undefined}
                    disabled={getting}
                    onClick={() => { if (audition.current?.id === item.id) playPart(index); else void hear(item, index); }}
                  >
                    <span className="discovery-step-number" aria-hidden="true">{index + 1}</span> {label}
                  </button>
                </li>
              ))}
            </ol>
            {strip && (
              <>
                <div className="chord-strip" role="img" aria-label={`The chords SelectaDJ heard: ${strip.chords.join(', ')}`}>
                  {strip.chords.map((chord, index) => (
                    <span key={index} className={index === bar ? 'now' : ''} aria-current={index === bar ? 'step' : undefined}>
                      <span className="visually-hidden">Bar {index + 1}: </span>{chord}
                    </span>
                  ))}
                </div>
                <p className="hint chord-position" aria-live="off">
                  {step !== null && bar >= 0 && strip.chords[bar] ? `Bar ${bar + 1} of ${strip.chords.length}: ${strip.chords[bar]}` : `${strip.chords.length} chord bars in this comparison.`}
                </p>
              </>
            )}
            <div className="row wrap" role="group" aria-label={`Do ${item.title_a} and ${item.title_b} sound connected?`}>
              <span>Hear a connection?</span>
              <Action waiting={saving} run={() => review(item, 'approved')}>Yes</Action>
              <Action waiting={saving} run={() => review(item, 'rejected')}>No</Action>
              {following && <button aria-disabled={saving || undefined} onClick={() => { if (!saving) setSkipped((ids) => [...ids.filter((id) => id !== item.id), item.id]); }}>Skip for now</button>}
            </div>
          </article>
        )}
        {!item && items.length > 0 && <p className="hint">You’ve heard them all.</p>}
        {answered.length > 0 && (
          <details className="didnt">
            <summary>{answered.length} you’ve answered</summary>
            <ul className="answered">
              {answered.map((row) => (
                <li key={row.id}>
                  <span>{row.title_a} and {row.title_b}: {row.status === 'approved' ? 'connected' : 'not connected'}</span>
                  <Action waiting={saving} run={() => review(row, 'new')}>Change</Action>
                </li>
              ))}
            </ul>
          </details>
        )}
      </>
    );
  }

  return (
    <main className="page browse" id="main">
      <LinkTabs label="Make a Mix" items={exploreTabs()} current="/discover/harmonic" />
      <h1 className="display small">Harmonic matches</h1>
      <section className="next-up discoveries">
        <div className="row wrap discoveries-head">
          <h2>{whole ? 'Songs that might share chords' : 'Songs whose keys line up'}</h2>
          {loaded && waiting.length > 0 && <span className="hint">{waiting.length} to hear</span>}
        </div>
        {intro}
        {body}
      </section>
    </main>
  );
}

/** What the key-profile preview plays, in words: the end of one song into the start of the other;
 * the account's pairs (with cloud.harmonic_matches off) join the stretches where their chords line up. */
export function pairSteps(item: BrowserDiscovery): [string, string] {
  const a = Math.round(item.payload.a_end - item.payload.a_at);
  const b = Math.round(item.payload.b_end - item.payload.b_at);
  if (item.payload.method === 'chord_sequence_account') return [`${a} seconds of ${item.title_a}`, `${b} seconds of ${item.title_b}`];
  return [`The last ${a} seconds of ${item.title_a}`, `The first ${b} seconds of ${item.title_b}`];
}
