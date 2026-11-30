import { ChangeEvent, CSSProperties, useEffect, useId, useRef, useState } from 'react';
import { Icon } from '../../ui/Icon';
import { GateActions, GateButton } from '../Gate';
import type { BlendWords, TryPlan } from './blendWords';
import { ACCEPT, LEAD_SECONDS, TAIL_SECONDS } from './limits';
import type { PlayProgress, PrepareStep, TryBlend as BlendEngine } from './blendEngine';

/** "Blend two of your songs", on the landing page, for a visitor with no account (cloud.try_blend,
 * T-20261126-e5dd).
 *
 * The visitor chooses two audio files. They are read on this device by the engine a member's mix
 * plays through (try/blendEngine.ts): nothing is uploaded, nothing is stored and nobody signs in.
 * SelectaDJ measures both songs, picks the move, and says what it picked and why. Sound starts only
 * when Play is pressed, and stops by itself a few seconds after the blend.
 *
 * Every line of progress is a step that is really running, in the order the engine runs them; none
 * is timed or padded. The engine and its words are fetched when the visitor first reaches for the
 * picker, so a visitor who never tries it downloads none of it.
 */

/** What the page needs from the two lazily fetched modules; a test hands in doubles. */
export type TryBlendModules = {
  createTryBlend: () => BlendEngine;
  blendWords: (plan: TryPlan) => BlendWords;
};

const fetchModules = (): Promise<TryBlendModules> => Promise.all([import('./blendEngine'), import('./blendWords')])
  .then(([engine, words]) => ({ createTryBlend: () => engine.createTryBlend(), blendWords: words.blendWords }));

/** The five steps the engine reports, as the page says them, in order. */
export const STEP_WORDS: Record<PrepareStep, string> = {
  opening: 'Opening the sound on this device',
  reading: 'Reading your two songs',
  levels: 'Measuring how loud each song is',
  planning: 'Measuring tempo and beat, and choosing the blend',
  keys: 'Measuring each song’s key',
};
const STEPS = Object.keys(STEP_WORDS) as PrepareStep[];

const clock = (seconds: number) => {
  const whole = Math.max(0, Math.round(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
};

type Stage = 'choosing' | 'working' | 'ready' | 'playing' | 'played';

export function TryBlend({ onSignUp, load = fetchModules, onPlayback }: {
  onSignUp: () => unknown;
  /** Fetches the engine and its words; the real ones by default. */
  load?: () => Promise<TryBlendModules>;
  /** Told the blend's progress on the music's own clock while it plays, and null once it stops
   * (the landing page's dot matrix follows it: cloud/welcome/DotMatrixStage.tsx). */
  onPlayback?: (progress: PlayProgress | null) => void;
}) {
  const title = useId();
  const [files, setFiles] = useState<File[]>([]);
  const [stage, setStage] = useState<Stage>('choosing');
  const [step, setStep] = useState<PrepareStep | null>(null);
  const [said, setSaid] = useState<BlendWords | null>(null);
  const [progress, setProgress] = useState<PlayProgress | null>(null);
  const [problem, setProblem] = useState('');
  const [note, setNote] = useState('');
  const [status, setStatus] = useState('');
  // whether the engine is on its way, here, or not asked for yet (or it failed to arrive)
  const [fetchState, setFetching] = useState<'idle' | 'loading' | 'here'>('idle');
  const picker = useRef<HTMLInputElement>(null);
  const modules = useRef<TryBlendModules | null>(null);
  const fetching = useRef<Promise<TryBlendModules> | null>(null);
  const engine = useRef<BlendEngine | null>(null);
  const here = useRef(true);
  // each blend asked for gets a number, so a slow one that was replaced says nothing when it lands
  const asked = useRef(0);
  const result = useRef<HTMLDivElement>(null);

  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      engine.current?.dispose();
      engine.current = null;
    };
  }, []);
  // the result takes focus when it arrives, so a keyboard or screen reader user lands on it
  useEffect(() => { if (stage === 'ready') result.current?.focus(); }, [stage]);

  /** Start fetching the engine the moment the visitor reaches for the picker. Blend waits for it,
   * so the sound can be opened inside the Blend press itself: a browser only lets sound be opened
   * from a press, and an engine that arrived after the press would have missed it. */
  const warm = () => {
    if (!fetching.current) {
      setFetching('loading');
      fetching.current = load().then(
        (got) => { modules.current = got; if (here.current) setFetching('here'); return got; },
        (error) => { fetching.current = null; if (here.current) setFetching('idle'); throw error; },
      );
      // whoever awaits it hears the failure; nobody else has to
      fetching.current.catch(() => undefined);
    }
    return fetching.current;
  };

  const forget = () => {
    asked.current += 1;
    engine.current?.stop();
    setSaid(null);
    setProgress(null);
    setStep(null);
    setProblem('');
  };

  const warmUp = () => void warm();

  /** The hidden picker opens from the button; the engine starts arriving as the picker opens. */
  const choose = () => picker.current?.click();

  const chosen = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? []);
    // the same two files can be chosen again later
    event.target.value = '';
    if (!picked.length) return;
    void warm();
    forget();
    // one file adds to the one already chosen; two or more replace the choice
    const next = picked.length === 1 && files.length === 1 ? [files[0], picked[0]] : picked.slice(0, 2);
    setNote(picked.length > 2 ? 'SelectaDJ blends two songs here, so it took the first two you chose.' : '');
    setFiles(next);
    setStage('choosing');
    setStatus(next.length === 2 ? `Two songs chosen: ${next[0].name}, then ${next[1].name}.` : `One song chosen: ${next[0].name}. Choose one more.`);
  };

  const swap = () => {
    forget();
    setFiles(([first, second]) => [second, first]);
    setStage('choosing');
    setStatus('Order swapped.');
  };

  const blend = async () => {
    if (files.length < 2 || stage === 'working') return;
    const mine = asked.current + 1;
    asked.current = mine;
    setProblem('');
    setSaid(null);
    setProgress(null);
    setStage('working');
    setStep('opening');
    setStatus(`${STEP_WORDS.opening}.`);
    // with the engine already here, the sound is opened inside this press (autoplay rules)
    if (modules.current) {
      engine.current ??= modules.current.createTryBlend();
      void engine.current.open();
    }
    let got: TryBlendModules;
    try {
      got = modules.current ?? await warm();
    } catch {
      if (!here.current || asked.current !== mine) return;
      setStep(null);
      setStage('choosing');
      setProblem('SelectaDJ could not load the blend on this connection. Check it, then press Blend them again.');
      setStatus('');
      return;
    }
    try {
      if (!here.current || asked.current !== mine) return;
      engine.current ??= got.createTryBlend();
      const plan = await engine.current.prepare(files[0], files[1], (next) => {
        if (!here.current || asked.current !== mine) return;
        setStep(next);
        setStatus(`${STEP_WORDS[next]}.`);
      });
      if (!here.current || asked.current !== mine) return;
      const words = got.blendWords(plan);
      setSaid(words);
      setStep(null);
      setStage('ready');
      setStatus(`The blend is ready. SelectaDJ chose: ${words.move}. Press Play the blend to hear it.`);
    } catch (error) {
      if (!here.current || asked.current !== mine) return;
      setStep(null);
      setStage('choosing');
      setProblem((error as Error)?.message || 'SelectaDJ could not blend these two songs. Try two others.');
      setStatus('');
    }
  };

  const play = async () => {
    const player = engine.current;
    if (!player || !said) return;
    const mine = asked.current;
    setProblem('');
    setStage('playing');
    setStatus('Playing the blend.');
    const end = await player.play((next) => {
      if (!here.current || asked.current !== mine) return;
      setProgress(next);
      onPlayback?.(next);
    });
    onPlayback?.(null);
    if (!here.current || asked.current !== mine) return;
    setProgress(null);
    setStage(end.finished ? 'played' : 'ready');
    if (end.problem) setProblem(end.problem);
    setStatus(end.finished ? 'The blend has finished.' : end.problem ? '' : 'Stopped.');
  };

  const pause = () => {
    const now = engine.current?.togglePause();
    setStatus(now ? 'Playing the blend.' : 'Paused.');
  };

  const two = files.length === 2;
  const working = stage === 'working';
  const stepAt = step ? STEPS.indexOf(step) : -1;
  const share = (seconds: number) => (progress && progress.total > 0 ? `${Math.min(100, Math.max(0, (seconds / progress.total) * 100))}%` : '0%');
  const paused = progress?.phase === 'paused';

  return (
    <section className="welcome-try" aria-labelledby={title} data-stage={stage}>
      <div className="welcome-try-head">
        <p className="welcome-eyebrow">Hear it first</p>
        <h2 id={title}>Blend two of your songs</h2>
        <p className="welcome-try-lead">Choose two songs from this device. SelectaDJ measures them here and blends one into the other, with no account.</p>
        <p className="welcome-try-private"><Icon name="lock" size="compact" />Your songs stay on this device. Nothing is uploaded and nothing is kept.</p>
      </div>
      <div className="welcome-try-body">
        <input ref={picker} type="file" accept={ACCEPT} multiple hidden aria-label="Choose two songs from this device" onClick={warmUp} onChange={chosen} />
        {files.length > 0 && (
          <ol className="welcome-try-songs" aria-label="The songs you chose, in the order they play">
            {files.map((file, index) => (
              <li key={`${file.name}-${file.size}-${index}`}>
                <span className="welcome-try-number" aria-hidden="true">{index + 1}</span>
                <span className="welcome-try-name">{file.name}</span>
                <span className="visually-hidden">{index === 0 ? ' plays first' : ' comes in second'}</span>
              </li>
            ))}
          </ol>
        )}
        {note && <p className="welcome-try-note">{note}</p>}
        <div className="welcome-try-actions">
          {two && (stage === 'choosing' || working) && (
            <button type="button" className="gate-button primary" disabled={!working && fetchState === 'loading'} aria-busy={working || undefined} aria-disabled={working || undefined} data-working={working || undefined} onClick={() => void blend()}>
              {working ? 'Blending…' : fetchState === 'loading' ? 'Getting ready…' : 'Blend them'}
            </button>
          )}
          {two && !working && stage !== 'playing' && <button type="button" className="gate-button" onClick={swap}>Swap the order</button>}
          {stage !== 'playing' && (
            <button type="button" className={files.length === 0 ? 'gate-button primary' : 'gate-button quiet'} disabled={working} onClick={choose} onFocus={warmUp} onPointerEnter={warmUp}>
              {files.length === 0 ? <><Icon name="music" size="toolbar" /> Choose two songs</> : files.length === 1 ? 'Choose one more song' : 'Choose different songs'}
            </button>
          )}
        </div>
        {working && (
          <ol className="welcome-try-steps" aria-label="What SelectaDJ is doing">
            {STEPS.map((name, index) => (
              <li key={name} data-state={index < stepAt ? 'done' : index === stepAt ? 'now' : 'next'} aria-current={index === stepAt ? 'step' : undefined}>
                <span className="welcome-try-step-mark" aria-hidden="true">{index < stepAt && <Icon name="check" size="compact" />}</span>
                {STEP_WORDS[name]}
                {index < stepAt && <span className="visually-hidden"> (done)</span>}
              </li>
            ))}
          </ol>
        )}
        {said && stage !== 'choosing' && !working && (
          <div className="welcome-try-result" ref={result} tabIndex={-1} data-arrive="" data-fell-back={said.fellBack || undefined}>
            <h3>SelectaDJ chose: {said.move}</h3>
            {said.why && <p className="welcome-try-why">{said.why}</p>}
            <dl className="welcome-try-facts">
              {said.facts.map((fact) => (
                <div key={fact.label}><dt>{fact.label}</dt><dd>{fact.text}</dd></div>
              ))}
            </dl>
            <p className="welcome-try-basis">The move is picked from the two songs’ tempo and beat. The key is shown as it was measured.</p>
            {progress && (
              <div className="welcome-try-progress">
                <div className="welcome-try-track" role="progressbar" aria-label="The blend, playing" aria-valuemin={0} aria-valuemax={Math.round(progress.total)} aria-valuenow={Math.round(Math.min(progress.elapsed, progress.total))} aria-valuetext={`${clock(progress.elapsed)} of ${clock(progress.total)}, ${progress.elapsed < progress.mark ? 'the first song' : progress.elapsed < progress.mark + progress.window ? 'the blend' : 'the second song'}`}>
                  <span className="welcome-try-zone" style={{ '--from': share(progress.mark), '--span': share(progress.window) } as CSSProperties} />
                  <span className="welcome-try-fill" style={{ '--span': share(progress.elapsed) } as CSSProperties} />
                </div>
                <p className="welcome-try-legend" aria-hidden="true"><span>First song</span><span>Blend</span><span>Second song</span></p>
              </div>
            )}
            <div className="welcome-try-actions">
              {stage === 'playing' ? (
                <>
                  <button type="button" className="gate-button primary" onClick={pause}><Icon name={paused ? 'play' : 'pause'} size="toolbar" /> {paused ? 'Carry on' : 'Pause'}</button>
                  <button type="button" className="gate-button" onClick={() => engine.current?.stop()}><Icon name="stop" size="toolbar" /> Stop</button>
                </>
              ) : (
                <button type="button" className="gate-button primary" onClick={() => void play()}><Icon name="play" size="toolbar" /> {stage === 'played' ? 'Play it again' : 'Play the blend'}</button>
              )}
            </div>
            {stage !== 'played' && <p className="welcome-try-basis">Plays the {LEAD_SECONDS} seconds before the blend, the blend itself, and {TAIL_SECONDS} seconds after. Sound starts only when you press Play.</p>}
            {stage === 'played' && (
              <div className="welcome-try-next">
                <p>That was one blend of two songs. With a free account SelectaDJ lines up your whole library and blends every song into the next.</p>
                <GateActions><GateButton working="Opening sign-up…" hold run={onSignUp}>Create account</GateButton></GateActions>
              </div>
            )}
          </div>
        )}
        {problem && <p className="welcome-try-problem" role="alert"><Icon name="warning" size="compact" />{problem}</p>}
        <p className="visually-hidden" role="status" aria-live="polite">{status}</p>
      </div>
    </section>
  );
}
