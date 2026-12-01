import { useState } from 'react';
import type { MixItem } from '../api';
import { camelotCompatible } from '../cloud/deviceMusicDiscoveries';
import { cleanMoveName } from '../lib';
import { Status } from '../ui/controls';
import { seamFamily } from '../ui/MusicObjects';

/** What makes this hand-over what it is, from what was measured and what the render reported, and
 * nothing that wasn't. GP-0249-05: whether it is planned or made, and what was asked for versus what
 * will play, is said once, by TransitionTruth under Up Next; this only adds the reasons.
 *
 * T-20261126-7a23 (flag `listen.why_first_blends`): for the first blends a device hears, Listen
 * shows this open under Up Next (`firstBlends`), led by one sentence a person who has never mixed
 * can follow; the measured detail stays one press away. After those blends it is the folded
 * details in DJ controls it always was. */

/** The planner's own line between tempos that sit together and tempos that don't
 * (`planner_core.fit.CLOSE_TEMPO`): overlaps inside it were liked 16 times in 19. */
export const CLOSE_TEMPO = 0.045;

/** Each kind of move in words for someone who has never mixed. */
const HOW: Record<ReturnType<typeof seamFamily>, string> = {
  cut: 'a clean cut on the beat',
  overlap: 'a blend, both playing together for a few bars',
  effect: 'an effect that lets the first song ring out',
  words: 'a hand-off on the words',
  stems: 'a blend of their separate parts, like voice and drums',
  unknown: 'the move it rated best for the pair',
};

/** The tempo gap as it feels, since songs are often counted at double or half speed. */
function tempoGap(a: number, b: number): number {
  return Math.min(...[0.5, 1, 2].map((ratio) => Math.abs((a * ratio) / b - 1)));
}

/** One short sentence on why these two songs are joined this way, in words for someone who has
 * never mixed. Built only from what was measured: the two tempos, the two keys, and the words a
 * finished word hand-off really shares. With nothing measured it says how the blend is made. */
export function whySentence(from: MixItem | undefined, into: MixItem): string {
  const seam = into.seam;
  const state = seam?.state;
  // as on Listen (SF-0213-05): only a finished word move that did not fall back shares words
  if (seam && state?.status === 'ready' && !state.fell_back && seamFamily(state.style) === 'words' && seam.settings.phrase) {
    return `Both songs sing “${seam.settings.phrase}”, so one hands over to the other on those words.`;
  }
  const tempos = from?.bpm && into.bpm ? tempoGap(from.bpm, into.bpm) <= CLOSE_TEMPO : null;
  const keys = from?.key && into.key ? camelotCompatible(from.key, into.key) : null;
  if (tempos && keys) return 'These two songs run at almost the same speed and are in keys that sound right together, so one can slide into the other.';
  if (tempos) return 'These two songs run at almost the same speed, so the beat carries straight through.';
  if (keys) return 'These two songs are in keys that sound right together, so the change is easy on the ear.';
  // measured, and they do not match: say what joins them instead, by the kind of move planned
  const how = HOW[seamFamily(state?.style ?? seam?.settings.move)];
  if (tempos === false && keys === false) return `These two songs differ in speed and in key, so SelectaDJ joins them with ${how}.`;
  if (tempos === false) return `These two songs run at different speeds, so SelectaDJ joins them with ${how}.`;
  if (keys === false) return `These two songs are in keys further apart, so SelectaDJ joins them with ${how}.`;
  // nothing measured for the pair (a mix worked out in the browser as it plays)
  if (state?.status === 'none') return 'SelectaDJ listens to both songs as they play and works this blend out from how they sound.';
  return 'SelectaDJ chose this move from what it measured in both songs.';
}

export function WhyThisTransition({ from, into, names, firstBlends = false }: {
  from?: MixItem;
  into: MixItem;
  names: Record<string, string>;
  /** Open under Up Next for a device's first blends, led by the plain sentence. */
  firstBlends?: boolean;
}) {
  // open to begin with for the first blends; the person can still fold it
  const [open, setOpen] = useState(firstBlends);
  const seam = into.seam;
  if (!seam) return null;
  const state = seam.state;
  const tempo = from?.bpm && into.bpm ? `${Math.round(from.bpm)} → ${Math.round(into.bpm)} BPM` : null;
  const keys = from?.key && into.key ? `${from.key} → ${into.key}` : null;
  const facts = [tempo, keys].filter(Boolean).join(' · ');
  const detail = (
    <>
      {!!state.tried?.length && (
        <>
          <p className="hint">Also tried:</p>
          <ul className="hint">{state.tried.map((attempt) => <li key={attempt.move}>{cleanMoveName(attempt.move, names)}: {attempt.why}</li>)}</ul>
        </>
      )}
      {!!state.checks?.length && (
        <>
          <p className="hint">What was measured on the finished audio. It can’t tell you how it sounds. Only you can:</p>
          <ul className="audit">
            {state.checks.map((check) => <li key={check.name}><Status kind={check.passed ? 'ready' : 'warning'}>{check.text}</Status></li>)}
          </ul>
        </>
      )}
    </>
  );
  if (!firstBlends) {
    return (
      <details className="why">
        <summary>Why this transition?</summary>
        {state.why && <p>{state.why}</p>}
        {facts && <p className="hint">{facts}</p>}
        {detail}
      </details>
    );
  }
  const more = !!state.tried?.length || !!state.checks?.length;
  return (
    <details className="why" data-first-blends="" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Why this transition?</summary>
      <p dir="auto">{whySentence(from, into)}</p>
      {facts && <p className="hint">{facts}</p>}
      {state.why && state.status !== 'none' && <p className="hint">{state.why}</p>}
      {more && (
        <details className="why-more">
          <summary>What else was tried and measured</summary>
          {detail}
        </details>
      )}
    </details>
  );
}
