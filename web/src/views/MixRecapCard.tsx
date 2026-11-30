import { useId, useMemo } from 'react';
import type { MixItem } from '../api';
import { flagOn } from '../flags';
import { DotMatrix } from '../ui/DotMatrix';
import type { DotLanes } from '../ui/dotMatrixEngine';
import { useFeelPart } from './feelBits';
import type { HeardBlend } from './firstListen';
import { mixRecapOf, type MixRecap } from './mixRecap';
import './mixRecap.css';

/** The recap after a set or a room (flag `listen.mix_recap`): the blends heard to their end, the
 * highest measured tempo, the blends whose two measured keys sit together, and for a room the loves
 * its guests gave. Only what was measured or counted (views/mixRecap.ts); a figure with nothing
 * behind it is left out, and with no blend heard the card is not drawn at all.
 *
 * It never takes focus and never starts or stops sound. The dots across the top draw the measured
 * tempos of the songs heard, in order, and stay still: decoration, with every figure in the words.
 * The pattern is the first-listen recap's (views/FirstListenRecap.tsx): a title and plain facts. */

export type MixRecapCardProps = {
  /** `set` after a mix has played; `room` when a room has ended. */
  kind: 'set' | 'room';
  /** The mix that played, with each song's measured `bpm` and `key`. */
  mix: readonly MixItem[];
  /** The blends heard to their end (views/firstListen.ts `blendsThisVisit()`). */
  heard: readonly HeardBlend[];
  /** A room's total loves from its guests, when the room says (rooms/pulse.py `loves`). */
  guestLoves?: number | null;
  onClose?: () => void;
};

export const RECAP_TITLE: Record<MixRecapCardProps['kind'], string> = { set: 'Your set, in numbers', room: 'The room, in numbers' };

/** The recap's facts in words, label then value, in the order the card shows them. */
export function recapFacts(recap: MixRecap): { label: string; value: string; detail?: string }[] {
  const facts: { label: string; value: string; detail?: string }[] = [
    { label: 'Blends heard', value: String(recap.blends), detail: `${recap.songs} songs` },
  ];
  if (recap.peak) facts.push({ label: 'Peak tempo', value: `${Math.round(recap.peak.bpm)} BPM`, detail: recap.peak.title });
  if (recap.keyed > 0) facts.push({ label: 'Harmonic blends', value: `${recap.harmonic} of ${recap.keyed}`, detail: 'keys that sit together' });
  if (recap.guestLoves !== null) facts.push({ label: 'Guest loves', value: String(recap.guestLoves) });
  return facts;
}

/** The measured tempos as a lane of heights, the slowest at the foot. */
function tempoLanes(tempos: readonly number[]): DotLanes | null {
  if (tempos.length < 2) return null;
  const low = Math.min(...tempos);
  const high = Math.max(...tempos);
  const span = Math.max(1, high - low);
  return { out: [], in: tempos.map((bpm) => 0.25 + ((bpm - low) / span) * 0.75) };
}

export function MixRecapCard({ kind, mix, heard, guestLoves = null, onClose }: MixRecapCardProps) {
  const title = useId();
  const moments = useFeelPart('moments');
  const recap = useMemo(() => mixRecapOf(mix, heard, { guestLoves }), [mix, heard, guestLoves]);
  const lanes = useMemo(() => (recap ? tempoLanes(recap.tempos) : null), [recap]);
  if (!flagOn('listen.mix_recap') || !recap) return null;
  return (
    <section className="mix-recap" aria-labelledby={title} data-kind={kind} data-arrive={moments ? '' : undefined}>
      {lanes && <div className="mix-recap-dots"><DotMatrix lanes={lanes} restShare={1} /></div>}
      <h2 id={title} className="eyebrow">{RECAP_TITLE[kind]}</h2>
      <dl className="mix-recap-facts">
        {recapFacts(recap).map((fact) => (
          <div key={fact.label}>
            <dt>{fact.label}</dt>
            <dd><b>{fact.value}</b>{fact.detail && <span dir="auto">{fact.detail}</span>}</dd>
          </div>
        ))}
      </dl>
      {onClose && <button type="button" className="quiet" onClick={onClose}>Close</button>}
    </section>
  );
}
