import type { SeamSchedule } from '../../dsp/seams';
import { camelotCompatible } from '../deviceMusicDiscoveries';
import { playedWords } from '../playedSeams';

/** What the landing page says about the blend it made from a visitor's two songs (cloud.try_blend).
 *
 * Every sentence is read off what the engine scheduled and what the analysis measured: the move and
 * its reason are the ones a member sees on Listen (cloud/playedSeams.ts playedWords, which reads
 * the schedule's own `why`), the tempos are the estimates the seam provider's analysis returned,
 * and the keys are the whole-song profile Harmonic matches measures. Nothing is rounded up into
 * praise: a pair SelectaDJ could only fade between is said to be a fade, with the reason.
 *
 * The keys are a measurement, not the reason: the browser picks its move from tempo and beat
 * (dsp/seamScript.ts chooseMove), so the key line only ever says what was measured.
 */

export type SongReading = {
  name: string;
  seconds: number;
  /** The tempo the seam provider's analysis estimated, or null when it gave none. */
  bpm: number | null;
  /** The whole song's key as measured here, or null when it could not be read. */
  key: { name: string; camelot: string } | null;
};

/** A prepared blend: the schedule as a record keeps it (no audio) and the two songs' readings. */
export type TryPlan = { schedule: SeamSchedule; from: SongReading; to: SongReading };

export type BlendWords = {
  /** What was scheduled: "Blend, 16 bars", "Echo out", "Faded". */
  move: string;
  /** Why, in one or two sentences, or null when the schedule gave no reason. */
  why: string | null;
  /** Tempo, key and where the two songs join, one short line each. */
  facts: { label: string; text: string }[];
  /** True when SelectaDJ could not blend the pair and faded between them. */
  fellBack: boolean;
};

/** Seconds as a clock: 192.4 is "3:12". */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

const wheel = (code: string) => {
  const match = /^(\d{1,2})([AB])$/.exec(code);
  return match ? { n: Number(match[1]), letter: match[2] } : null;
};

/** How two measured keys sit on the Camelot wheel, in plain words, or null when either is unknown.
 * "Together" is the rule Harmonic matches uses (cloud/deviceMusicDiscoveries.ts camelotCompatible). */
export function keyRelation(one: string, other: string): string | null {
  const a = wheel(one);
  const b = wheel(other);
  if (!a || !b) return null;
  if (a.n === b.n && a.letter === b.letter) return 'the same key';
  if (a.n === b.n) return 'relative keys, which share their notes';
  if (camelotCompatible(one, other)) return 'neighbours on the key wheel';
  return 'not neighbours on the key wheel';
}

const whole = (bpm: number) => String(Math.round(bpm));

/** Why a pair was faded, for a visitor: which song, and what could not be measured. */
export function fadeReason(schedule: SeamSchedule): string {
  const said = [schedule.reason ?? '', ...(schedule.degraded ?? []).map((degrade) => degrade.reason)].join(' ').toLowerCase();
  // the device's own limits come first: "beatmatching is not measured on this device" is about the
  // device, and must never be said as if a song had no beat
  if (/device|worker|budget|headroom|deadline|not measured|stopped/.test(said)) {
    return 'This device could not measure the two songs in time, so SelectaDJ faded from one to the other.';
  }
  if (/percent apart/.test(said)) return 'These two songs are too far apart in tempo to play in time together, so SelectaDJ faded from one to the other.';
  if (/too short|ends too soon/.test(said)) return 'One of these songs is too short for a longer blend, so SelectaDJ faded from one to the other.';
  if (/tempo|beat/.test(said)) {
    const song = /outgoing/.test(said) ? 'the first song' : /incoming/.test(said) ? 'the second song' : 'one of these songs';
    return `SelectaDJ could not find a steady beat in ${song}, so it faded from one to the other. Songs with a clear beat blend best.`;
  }
  return 'SelectaDJ could not line these two songs up, so it faded from one to the other.';
}

/** Where the second song starts in its own audio, from the schedule's own start event. */
function entrySeconds(schedule: SeamSchedule): number {
  return schedule.events.find((event) => event.deck === 'b' && event.kind === 'start')?.sourceAt ?? 0;
}

export function blendWords(plan: TryPlan): BlendWords {
  const { schedule, from, to } = plan;
  const said = playedWords(schedule);
  const facts: BlendWords['facts'] = [];
  if (from.bpm && to.bpm) facts.push({ label: 'Tempo', text: `${whole(from.bpm)} BPM into ${whole(to.bpm)} BPM.` });
  if (from.key && to.key) {
    const relation = keyRelation(from.key.camelot, to.key.camelot);
    facts.push({ label: 'Key', text: `${from.key.name} into ${to.key.name}${relation ? `: ${relation}` : ''}.` });
  }
  const at = clock(schedule.startSeconds);
  const entry = entrySeconds(schedule);
  const enters = entry < 1 ? 'from its start' : `from ${clock(entry)}`;
  const span = Math.round(schedule.windowSeconds);
  const join = schedule.kind === 'fade'
    ? `The fade begins ${at} into the first song and takes ${span} seconds. The second song comes in ${enters}.`
    : schedule.bars
      ? `The blend begins ${at} into the first song, on a beat, and both songs play together for ${schedule.bars} bars (${span} seconds). The second song comes in ${enters}.`
      // a cut or a wash can land off the beat when the first song's beat is unsure, so no beat is claimed
      : `The change lands ${at} into the first song. The second song comes in ${enters}.`;
  facts.push({ label: 'Where they join', text: join });
  return {
    move: said.label,
    why: said.fellBack ? fadeReason(schedule) : said.detail,
    facts,
    fellBack: said.fellBack,
  };
}
