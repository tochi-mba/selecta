import type { Mood } from '../../lucy/face/moods';
import { camelotCompatible } from '../deviceMusicDiscoveries';

/** The three scripted examples in "Meet Lucy" on the landing page (welcome/LucySandbox.tsx,
 * cloud.welcome_lucy). They are written here, not asked of Lucy: no AI is called and nothing goes
 * over the network, and the card says "Interactive preview". The songs are made up and are never
 * named as real recordings.
 *
 * Every number the card shows is worked out below from the songs' tempos and keys with the
 * planner's own rules, so the words cannot say something the numbers do not:
 * - a tempo gap is the change from the song playing to the next, as a share of the first;
 * - two songs are beatmatched only within 4.5 percent (planner_core/fit.py CLOSE_TEMPO); past it
 *   the planner's answer is a fade;
 * - two keys sit together when they are the same, a step either way round the Camelot wheel, or
 *   the relative major or minor (cloud/deviceMusicDiscoveries.ts camelotCompatible). */

/** The widest tempo gap the planner beatmatches (planner_core/fit.py CLOSE_TEMPO). */
export const BEATMATCH_GAP = 0.045;

export type ScenarioId = 'bridge' | 'arc' | 'requests';

export type SandboxSong = { name: string; bpm: number; key: string };

/** The change in tempo from one song to the next, as a share of the first. */
export const tempoGap = (from: Pick<SandboxSong, 'bpm'>, to: Pick<SandboxSong, 'bpm'>) => Math.abs(to.bpm - from.bpm) / from.bpm;

/** A gap as the card writes it: one decimal place, "26.7%". */
export const percent = (gap: number) => `${(Math.round(gap * 1000) / 10).toFixed(1)}%`;

export const beatmatched = (from: SandboxSong, to: SandboxSong) => tempoGap(from, to) <= BEATMATCH_GAP;

export const keysSit = (from: SandboxSong, to: SandboxSong) => camelotCompatible(from.key, to.key);

/** How one song goes into the next, in words: the move, the tempo gap and the keys. */
export function seamWords(from: SandboxSong, to: SandboxSong): string {
  const move = beatmatched(from, to) ? 'beatmatched blend' : 'fade';
  const keys = from.key === to.key ? 'same key' : keysSit(from, to) ? 'keys sit together' : 'keys far apart';
  return `${percent(tempoGap(from, to))} apart in tempo, ${keys}: a ${move}`;
}

// ---------- Fix a tempo jump with a bridge ----------

export const JUMP_FROM: SandboxSong = { name: 'Slow-burn soul', bpm: 90, key: '8A' };
export const JUMP_TO: SandboxSong = { name: 'Disco edit', bpm: 114, key: '9A' };
export const BRIDGE: SandboxSong = { name: 'Boogie groove', bpm: 93.7, key: '8A' };
/** Where the disco edit goes instead: after the set has climbed to meet it. */
export const CLIMBED: SandboxSong = { name: 'Funk workout', bpm: 110, key: '9A' };

// ---------- A two-hour party arc ----------

export type ArcBlock = { at: string; energy: number; key: string; bpm: number; part: string };

/** Eight quarter hours: warm up, build, peak, land. Energy is 0 to 1. */
export const ARC: readonly ArcBlock[] = [
  { at: '0:00', energy: 0.32, key: '8A', bpm: 100, part: 'Warm up' },
  { at: '0:15', energy: 0.42, key: '9A', bpm: 104, part: 'Warm up' },
  { at: '0:30', energy: 0.52, key: '9B', bpm: 108, part: 'Build' },
  { at: '0:45', energy: 0.64, key: '10B', bpm: 112, part: 'Build' },
  { at: '1:00', energy: 0.76, key: '10A', bpm: 116, part: 'Build' },
  { at: '1:15', energy: 0.92, key: '11A', bpm: 121, part: 'Peak' },
  { at: '1:30', energy: 0.86, key: '11B', bpm: 124, part: 'Peak' },
  { at: '1:45', energy: 0.58, key: '12B', bpm: 119, part: 'Land' },
];

/** The quarter hour with the most energy. */
export const PEAK: ArcBlock = ARC.reduce((best, block) => (block.energy > best.energy ? block : best));

// ---------- Weave four guest requests into the queue ----------

export const QUEUE: readonly SandboxSong[] = [
  { name: 'Funk opener (playing)', bpm: 112, key: '9B' },
  { name: 'House groove', bpm: 118, key: '10B' },
  { name: 'Garage cut', bpm: 124, key: '11B' },
  { name: 'Peak anthem', bpm: 126, key: '11A' },
];

export type GuestRequest = SandboxSong & { after: number | null };

/** Four requests in the order guests sent them, each with the queue song it goes after, or null
 * when nothing in the queue is close enough and it waits for the wind-down. */
export const REQUESTS: readonly GuestRequest[] = [
  { name: 'Soul classic', bpm: 114, key: '9B', after: 0 },
  { name: 'Afrobeats hit', bpm: 120, key: '10B', after: 1 },
  { name: 'Pop remix', bpm: 125, key: '11A', after: 2 },
  { name: 'Hip-hop throwback', bpm: 96, key: '4A', after: null },
];

/** The queue once the first `count` requests are woven in, with which entries are requests. */
export function wovenQueue(count: number): { song: SandboxSong; request: boolean; waiting?: boolean }[] {
  const rows: { song: SandboxSong; request: boolean; waiting?: boolean }[][] = QUEUE.map((song) => [{ song, request: false }]);
  const waiting: { song: SandboxSong; request: boolean; waiting: boolean }[] = [];
  for (const request of REQUESTS.slice(0, count)) {
    if (request.after === null) waiting.push({ song: request, request: true, waiting: true });
    else rows[request.after].push({ song: request, request: true });
  }
  return [...rows.flat(), ...waiting];
}

/** Why a request goes where it goes, from the two songs' numbers. */
export function placeWords(request: GuestRequest): string {
  if (request.after === null) {
    const nearest = QUEUE.reduce((best, song) => (tempoGap(song, request) < tempoGap(best, request) ? song : best));
    return `${request.name} is ${percent(tempoGap(nearest, request))} from the closest song in the queue, too far to blend now. Lucy holds it for the wind-down, when the tempo comes down to meet it.`;
  }
  const before = QUEUE[request.after];
  return `${request.name} goes after ${before.name.replace(' (playing)', '')}: ${seamWords(before, request)}.`;
}

// ---------- The scenarios ----------

/** What the drawing beside the steps shows after a step. */
export type SandboxView =
  | { kind: 'bridge'; fixed: boolean; moved: boolean }
  | { kind: 'arc'; shown: number }
  | { kind: 'requests'; woven: number };

export type SandboxStep = { mood: Mood; says: string; view: SandboxView };

export type Scenario = { id: ScenarioId; label: string; ask: string; steps: readonly SandboxStep[] };

export const SCENARIOS: readonly Scenario[] = [
  {
    id: 'bridge',
    label: 'Fix a tempo jump',
    ask: 'Two songs in my set are miles apart in tempo. Can you fix it?',
    steps: [
      { mood: 'thinking', view: { kind: 'bridge', fixed: false, moved: false }, says: `${JUMP_FROM.name} (${JUMP_FROM.bpm} BPM) into ${JUMP_TO.name} (${JUMP_TO.bpm} BPM) is ${percent(tempoGap(JUMP_FROM, JUMP_TO))} apart in tempo. That is too far to beatmatch, so it would be a fade.` },
      { mood: 'working', view: { kind: 'bridge', fixed: true, moved: false }, says: `I would put a bridge after it: ${BRIDGE.name}, ${BRIDGE.bpm} BPM in the same key. ${JUMP_FROM.name} into it is ${seamWords(JUMP_FROM, BRIDGE)}. The bridge into ${JUMP_TO.name} is still ${percent(tempoGap(BRIDGE, JUMP_TO))} apart, so one more change.` },
      { mood: 'done', view: { kind: 'bridge', fixed: true, moved: true }, says: `${JUMP_TO.name} moves later, after ${CLIMBED.name} (${CLIMBED.bpm} BPM), once the set has climbed to meet it: ${seamWords(CLIMBED, JUMP_TO)}.` },
    ],
  },
  {
    id: 'arc',
    label: 'Plan a 2-hour party',
    ask: 'Plan two hours for a house party: start easy, peak late, land gently.',
    steps: [
      { mood: 'thinking', view: { kind: 'arc', shown: 2 }, says: `The first half hour warms up from ${ARC[0].bpm} to ${ARC[1].bpm} BPM, starting in ${ARC[0].key} and stepping to ${ARC[1].key}.` },
      { mood: 'working', view: { kind: 'arc', shown: 5 }, says: `Then it builds for 45 minutes up to ${ARC[4].bpm} BPM, one step round the key wheel at a time: ${ARC.slice(2, 5).map((block) => block.key).join(', ')}.` },
      { mood: 'working', view: { kind: 'arc', shown: 7 }, says: `The peak runs from ${ARC[5].at} to ${ARC[7].at}, at its highest at ${PEAK.at}, around ${PEAK.bpm} BPM.` },
      { mood: 'done', view: { kind: 'arc', shown: 8 }, says: `The last quarter hour lands at ${ARC[7].bpm} BPM. Every key change in the two hours is to a key that sits with the one before.` },
    ],
  },
  {
    id: 'requests',
    label: 'Fit in 4 requests',
    ask: 'Guests sent four requests. Where do they go?',
    steps: REQUESTS.map((request, index) => ({
      mood: (index === REQUESTS.length - 1 ? 'done' : 'working') as Mood,
      view: { kind: 'requests' as const, woven: index + 1 },
      says: placeWords(request),
    })),
  },
];

export const scenarioOf = (id: ScenarioId): Scenario => SCENARIOS.find((scenario) => scenario.id === id) ?? SCENARIOS[0];
