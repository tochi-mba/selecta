import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { LucyFace } from '../../lucy/face/LucyFace';
import { DotMatrix } from '../../ui/DotMatrix';
import { steadyLane, type DotLanes, type DotMatrixDriver } from '../../ui/dotMatrixEngine';
import {
  ARC, BRIDGE, CLIMBED, JUMP_FROM, JUMP_TO, REQUESTS, SCENARIOS, scenarioOf, seamWords, wovenQueue,
  type SandboxSong, type SandboxView, type ScenarioId,
} from './sandboxScenarios';
import './landing.css';

/** "Meet Lucy" on the landing page (cloud.welcome_lucy): Lucy's face and three jobs a visitor can
 * step through, one press at a time: fixing a tempo jump with a bridge, planning a two-hour party,
 * and fitting four guest requests into the queue.
 *
 * It is labelled "Interactive preview" and says the songs are made up. Every step is written in
 * welcome/sandboxScenarios.ts and worked out from the songs' numbers there: no AI is asked and
 * nothing is sent anywhere. Nothing moves until it is pressed (ADR-0477 rule 4): the dots answer
 * each press with one ring, and rest. The dots are decoration; the list beside them says it all. */

/** A lane of heights from tempos, so a faster song stands taller. */
const tempoLane = (songs: readonly Pick<SandboxSong, 'bpm'>[]) => songs.map((song) => Math.min(1, Math.max(0.12, (song.bpm - 84) / 46)));

/** What the dots draw for a view, and where along them the press lands. */
function picture(view: SandboxView | null): { lanes: DotLanes; share: number; at: number } {
  if (!view) return { lanes: { out: steadyLane(24, 0.9), in: steadyLane(24, 3.3) }, share: 0.5, at: 0.5 };
  if (view.kind === 'bridge') {
    return { lanes: { out: tempoLane([JUMP_FROM, JUMP_FROM]), in: tempoLane(bridgeOrder(view)) }, share: view.moved ? 1 : view.fixed ? 0.6 : 0.15, at: view.moved ? 0.85 : 0.45 };
  }
  if (view.kind === 'arc') {
    const energy = ARC.map((block, index) => (index < view.shown ? block.energy : 0));
    return { lanes: { out: [], in: energy }, share: 1, at: Math.max(0, (view.shown - 0.5) / ARC.length) };
  }
  const queue = wovenQueue(view.woven);
  const newest = REQUESTS[view.woven - 1];
  const place = queue.findIndex((row) => row.song === newest);
  return { lanes: { out: [], in: tempoLane(queue.map((row) => row.song)) }, share: 1, at: place < 0 ? 0.5 : (place + 0.5) / queue.length };
}

const bridgeOrder = (view: Extract<SandboxView, { kind: 'bridge' }>) => (view.moved ? [JUMP_FROM, BRIDGE, CLIMBED, JUMP_TO] : view.fixed ? [JUMP_FROM, BRIDGE, JUMP_TO] : [JUMP_FROM, JUMP_TO]);

/** One transition, in words; a fade is marked with a dashed edge as well as its word. */
function Seam({ from, to }: { from: SandboxSong; to: SandboxSong }) {
  const words = seamWords(from, to);
  return <span className="welcome-lucy-seam" data-fade={words.endsWith('fade') || undefined}>{words}</span>;
}

function Song({ song, tag }: { song: SandboxSong; tag?: string }) {
  return (
    <span className="welcome-lucy-song">
      <b>{song.name}</b>
      <span>{song.bpm} BPM, key {song.key}</span>
      {tag && <em>{tag}</em>}
    </span>
  );
}

/** The scenario's state in words: the part of the card that carries its meaning. */
function Picture({ view }: { view: SandboxView }) {
  if (view.kind === 'bridge') {
    // after the move, the set climbs through songs of its own between the bridge and the funk
    // workout; only neighbours are given a transition
    const runs = view.moved ? [[JUMP_FROM, BRIDGE], [CLIMBED, JUMP_TO]] : [bridgeOrder(view)];
    return (
      <ol className="welcome-lucy-chain" aria-label="The songs in order, with each transition">
        {runs.map((run, part) => run.map((song, index) => (
          <li key={song.name} data-after-climb={part > 0 && index === 0 ? '' : undefined}>
            {part > 0 && index === 0 && <span className="welcome-lucy-climb">The set climbs through a few songs of its own</span>}
            {index > 0 && <Seam from={run[index - 1]} to={song} />}
            <Song song={song} tag={song === BRIDGE ? 'Bridge' : song === JUMP_TO && view.moved ? 'Moved later' : undefined} />
          </li>
        )))}
      </ol>
    );
  }
  if (view.kind === 'arc') {
    return (
      <ol className="welcome-lucy-arc" aria-label="Two hours, a quarter hour at a time">
        {ARC.slice(0, view.shown).map((block) => (
          <li key={block.at}>
            <b>{block.at}</b>
            <span>{block.part}</span>
            <span>{block.bpm} BPM, key {block.key}<span className="visually-hidden">, energy {Math.round(block.energy * 10)} of 10</span></span>
            <span className="welcome-lucy-energy" aria-hidden="true"><i style={{ inlineSize: `${Math.round(block.energy * 100)}%` }} /></span>
          </li>
        ))}
      </ol>
    );
  }
  return (
    <ol className="welcome-lucy-queue" aria-label="The queue, in the order it plays">
      {wovenQueue(view.woven).map((row) => (
        <li key={row.song.name} data-request={row.request || undefined} data-waiting={row.waiting || undefined}>
          <Song song={row.song} tag={row.waiting ? 'Request, waiting for the wind-down' : row.request ? 'Request' : undefined} />
        </li>
      ))}
    </ol>
  );
}

export function LucySandbox() {
  const title = useId();
  const [id, setId] = useState<ScenarioId | null>(null);
  const [step, setStep] = useState(0);
  const driver = useRef<DotMatrixDriver>(null);
  const visual = useRef<HTMLDivElement>(null);
  const scenario = id ? scenarioOf(id) : null;
  const current = scenario ? scenario.steps[Math.min(step, scenario.steps.length - 1)] : null;
  const view = current?.view ?? null;
  const drawn = useMemo(() => picture(view), [view]);
  const last = scenario ? step >= scenario.steps.length - 1 : false;

  // each press is answered with the crossfade it asked for and one ring where it landed
  useEffect(() => {
    if (!view) return;
    driver.current?.crossfade(drawn.share);
    driver.current?.pulse({ x: drawn.at, y: 0.5, strength: 0.8 });
  }, [view, drawn]);

  const start = (next: ScenarioId) => {
    setId(next);
    setStep(0);
  };
  const advance = () => {
    if (!scenario) return;
    setStep(last ? 0 : step + 1);
  };

  return (
    <section className="welcome-lucy" aria-labelledby={title}>
      <div className="welcome-lucy-head">
        <p className="welcome-eyebrow">Interactive preview</p>
        <h2 id={title}>Meet Lucy</h2>
        <p className="welcome-section-lead">Lucy is the DJ who works with you inside SelectaDJ. Choose a job and step through how she would do it. These are written examples with made-up songs, so nothing you press here is sent anywhere.</p>
        <div className="welcome-lucy-face">
          <LucyFace size="peek" interactive mood={current?.mood ?? 'asleep'} label="Lucy. Press to say hello." />
        </div>
      </div>
      <div className="welcome-lucy-body">
        <div className="welcome-lucy-choices" role="group" aria-label="Choose a job for Lucy">
          {SCENARIOS.map((one) => (
            <button key={one.id} type="button" className="gate-button" aria-pressed={id === one.id} onClick={() => start(one.id)}>{one.label}</button>
          ))}
        </div>
        <div className="welcome-lucy-visual" ref={visual}>
          <div className="welcome-lucy-dots"><DotMatrix lanes={drawn.lanes} restShare={drawn.share} driver={driver} pointer={visual} /></div>
          {scenario && current ? (
            <>
              <p className="welcome-lucy-ask"><span className="visually-hidden">You asked: </span>{scenario.ask}</p>
              <Picture view={current.view} />
            </>
          ) : (
            <p className="welcome-lucy-ask">Choose a job above to see Lucy plan it.</p>
          )}
        </div>
        {scenario && (
          <>
            <ol className="welcome-lucy-steps" aria-label="What Lucy does">
              {scenario.steps.slice(0, step + 1).map((one, index) => (
                <li key={one.says} aria-current={index === step ? 'step' : undefined}>{one.says}</li>
              ))}
            </ol>
            <div className="welcome-lucy-actions">
              <button type="button" className="gate-button primary" onClick={advance}>{last ? 'Start again' : 'Next step'}</button>
              <span className="welcome-lucy-count">Step {step + 1} of {scenario.steps.length}</span>
            </div>
          </>
        )}
        <p className="visually-hidden" role="status" aria-live="polite">{current ? `Lucy: ${current.says}` : ''}</p>
      </div>
    </section>
  );
}
