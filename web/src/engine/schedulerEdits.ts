import { FALLBACK_FADE_SECONDS } from '../dsp/crossfade';
import type { SeamSchedule } from '../dsp/seams';
import { EDIT_LEAD_SECONDS, equalPower, heardOf, heardSpans, joinsAt, rampSamples, snapForward, withoutLateJoins, type HeardSpan, type PlayMap } from './playMap';
import { stopSource } from './schedulerParts';

/** Song edits in the playback core (planner.song_edits; scheduler.ts, playMap.ts).
 *
 * When the scheduler plans the transition out of the playing song, it knows where the seam into
 * that song stopped touching it and where the seam out will begin. With an edits provider (the
 * account's planner, cloud/songEdits.ts) it asks for the song's edit between the two, before the
 * transition out is scheduled, so every time of that transition is read on the edited clock
 * (layerClock.ts). Only numbers are asked and answered: on this device the spans play from the
 * audio already decoded here, and nothing about the audio leaves it.
 *
 * Each span after the first is its own buffer source on the song's layer, through its own small
 * fader into the layer's move chain, so the transition's moves and fader shape every span alike.
 * The playing source is the first span: it gets a fader of its own (connected before its old
 * connection is let go, so it never drops out) and stops at its first join. A join is the 10 ms
 * equal-power crossfade of playMap.ts, centred on the downbeat. The layer is torn down when the
 * last span ends, as it was when the one source ended. */

/** How long the account may take to answer an edit; a slower one is not waited for. */
export const EDITS_WITHIN_MS = 4000;
/** How many songs before this one the planner hears about, to vary how long songs play. */
export const RECENT_SONGS = 10;
/** Shortest stretch between two seams worth asking about (the planner keeps at least 30 s). */
const SHORTEST_ASK_S = 30;

/** What the provider is asked: the song at a mix position, where the seam into it handed over and
 * where the seam out begins (its own seconds), its length, and how long the songs before it
 * played between their seams (oldest first). */
export type EditAsk = { index: number; songId?: number | string; entered: number; leave: number; duration: number; recent: readonly number[] };
/** The song's edit, or null when it plays straight. Never throws for a planner that said no. */
export type EditsProvider = (ask: EditAsk) => Promise<PlayMap | null>;

type SpanVoice = { source: AudioBufferSourceNode; gain: GainNode; until: number };
/** An edit playing on a layer: its map, the whole song's spans as heard, where its edited stretch
 * ends (the seam out may not start before it), the playing source's own fader and the time that
 * source stops, and each later span's source. */
export type Edited = { map: PlayMap; spans: HeardSpan[]; leave: number; lead: GainNode; firstUntil: number; voices: SpanVoice[] };

/** The parts of a song's layer an edit plays on. */
type EditLayer = {
  index: number;
  songId?: number | string;
  source: AudioBufferSourceNode;
  gain: GainNode;
  moves?: { input: AudioNode };
  clip?: { hand: GainNode };
  startedAt: number;
  offset: number;
  duration: number;
  /** When the transition into the song stopped touching it (its context second). */
  settles?: number;
  edits?: Edited;
};

/** When the transition into a song stops touching it: native B's own clock runs, the live
 * schedule's last event and stem layer have passed, and a fade has had its time. */
export function settledAt(entered: { at: number; startedAt: number; entering?: { until: number } }, base: number, live: SeamSchedule | null): number {
  let last = Math.max(entered.startedAt, entered.entering?.until ?? -Infinity, entered.at + FALLBACK_FADE_SECONDS);
  for (const event of live?.events ?? []) last = Math.max(last, base + event.at);
  for (const layer of live?.stems?.plan.layers ?? []) last = Math.max(last, base + layer.until);
  return last;
}

/** The earliest second of the playing song the transition out can start at, whichever of its
 * forms plays: a clip made ahead, the live plan kept for it, the live schedule, or the fallback
 * fade at the song's end. */
export function leaveOf(schedule: SeamSchedule | null, duration: number): number {
  let leave = duration - FALLBACK_FADE_SECONDS;
  for (const one of [schedule, schedule?.instead]) {
    if (!one) continue;
    if (one.rendered) leave = Math.min(leave, one.rendered.aStartSample / one.rendered.sampleRate);
    else for (const event of one.events) leave = Math.min(leave, event.at);
    for (const layer of one.stems?.plan.layers ?? []) leave = Math.min(leave, layer.from);
  }
  return leave;
}

/** How long the songs before played between their seams, newest last, by song. */
export function editMemory() {
  const bodies: { key: string; seconds: number }[] = [];
  const keyOf = (song: Pick<EditLayer, 'index' | 'songId'>) => String(song.songId ?? `#${song.index}`);
  return {
    recent(song: Pick<EditLayer, 'index' | 'songId'>): number[] {
      const key = keyOf(song);
      return bodies.filter((body) => body.key !== key).slice(-RECENT_SONGS).map((body) => body.seconds);
    },
    note(song: Pick<EditLayer, 'index' | 'songId'>, seconds: number) {
      const key = keyOf(song);
      if (bodies.length && bodies[bodies.length - 1].key === key) bodies.pop();
      bodies.push({ key, seconds });
      if (bodies.length > RECENT_SONGS * 2) bodies.splice(0, bodies.length - RECENT_SONGS * 2);
    },
  };
}
export type EditMemory = ReturnType<typeof editMemory>;

/** The playing song's edit for the transition out planned as `schedule`: asked of the provider
 * (bounded by EDITS_WITHIN_MS), or the one it already plays. `ok: false` with a reason when the
 * song already plays an edit that this transition would start inside. */
export async function askEdit(provider: EditsProvider, song: EditLayer, schedule: SeamSchedule | null, memory: EditMemory): Promise<{ map: PlayMap | null; leave: number } | { refused: string }> {
  const leave = leaveOf(schedule, song.duration);
  if (song.edits) {
    return leave < song.edits.leave - 1e-3
      ? { refused: 'the playing song’s edit ends later than this transition would start' }
      : { map: null, leave };
  }
  const entered = song.offset + Math.max(0, (song.settles ?? song.startedAt) - song.startedAt);
  if (!(leave - entered >= SHORTEST_ASK_S)) return { map: null, leave };
  // written out rather than through editBetween, so playback takes no extra turn before it plays
  let map: PlayMap | null = null;
  try {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<null>((resolve) => { timer = setTimeout(() => resolve(null), EDITS_WITHIN_MS); });
    map = await Promise.race([provider({ index: song.index, songId: song.songId, entered, leave, duration: song.duration, recent: memory.recent(song) }), late])
      .finally(() => { if (timer !== undefined) clearTimeout(timer); });
  } catch {
    map = null;
  }
  return { map: keptEdit(map, song, entered, leave, memory), leave };
}

/** The answer kept only when it starts where the song settled and ends by `leave`; the memory
 * notes how long the song played between its seams either way. */
function keptEdit(map: PlayMap | null, song: Pick<EditLayer, 'index' | 'songId'>, entered: number, leave: number, memory: EditMemory): PlayMap | null {
  const kept = map && map.spans.length >= 2 && Math.abs(map.spans[0].from - entered) < 0.05 && map.spans[map.spans.length - 1].to <= leave + 1e-3 ? map : null;
  memory.note(song, kept ? kept.spans.reduce((sum, span) => sum + span.to - span.from, 0) : leave - entered);
  return kept;
}

/** A song's edit between `entered` (where the transition into it stopped touching it) and `leave`
 * (where the transition out begins), its own seconds: asked of the provider within
 * EDITS_WITHIN_MS and kept by the rule playback keeps it by (`askEdit`, `keptEdit`). Null when the
 * stretch is too short to ask about, or the planner had no edit. The local export
 * (engine/render.ts) asks through here, so a file plays the edits playback plays. */
export async function editBetween(
  provider: EditsProvider,
  song: { index: number; songId?: number | string; duration: number },
  entered: number,
  leave: number,
  memory: EditMemory,
): Promise<PlayMap | null> {
  if (!(leave - entered >= SHORTEST_ASK_S)) return null;
  let map: PlayMap | null = null;
  try {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<null>((resolve) => { timer = setTimeout(() => resolve(null), EDITS_WITHIN_MS); });
    map = await Promise.race([provider({ index: song.index, songId: song.songId, entered, leave, duration: song.duration, recent: memory.recent(song) }), late])
      .finally(() => { if (timer !== undefined) clearTimeout(timer); });
  } catch {
    map = null;
  }
  return keptEdit(map, song, entered, leave, memory);
}

/** Write an equal-power ramp, on a param that may not take a curve (a test's fake), as points. */
function curve(param: AudioParam, values: Float32Array, at: number, seconds: number): void {
  if (typeof param.setValueCurveAtTime === 'function') {
    param.setValueCurveAtTime(values, at, seconds);
  } else {
    param.setValueAtTime(values[0], at);
    param.linearRampToValueAtTime(values[values.length - 1], at + seconds);
  }
}

/** Play `map` on the playing song's layer from now (module notes): joins closer than
 * EDIT_LEAD_SECONDS are not played. Returns what plays, or null when nothing changes. */
export function playEdits(context: BaseAudioContext, made: EditLayer, map: PlayMap, leave: number, now: number): Edited | null {
  const buffer = made.source.buffer;
  if (made.edits || !buffer) return null;
  const kept = withoutLateJoins(map, made.offset + Math.max(0, now - made.startedAt) + EDIT_LEAD_SECONDS);
  if (!kept || made.offset >= kept.spans[0].to) return null;
  const spans = heardSpans(kept, made.duration);
  const origin = made.startedAt - heardOf(spans, made.offset, 'first');
  const count = rampSamples(context.sampleRate);
  const seconds = count / context.sampleRate;
  const before = Math.floor(count / 2) / context.sampleRate;
  const { out: down, in: up } = equalPower(count);
  const into = made.moves?.input ?? made.gain;
  // the playing source gets its own fader, joined before its old connection is let go
  const first = made.clip?.hand ?? into;
  const lead = context.createGain();
  made.source.connect(lead);
  lead.connect(first);
  try {
    made.source.disconnect(first);
  } catch {
    // not wired as expected: leave the song as it plays rather than play it twice
    made.source.disconnect(lead);
    lead.disconnect();
    return null;
  }
  const teardown = made.source.onended;
  const voices: SpanVoice[] = [];
  let outgoing: { source: AudioBufferSourceNode; gain: GainNode } = { source: made.source, gain: lead };
  let firstUntil = Number.POSITIVE_INFINITY;
  joinsAt(spans).forEach((heard, index) => {
    const at = origin + heard - before;
    const until = at + seconds;
    curve(outgoing.gain.gain, down, at, seconds);
    stopSource(outgoing.source, until);
    if (outgoing.source === made.source) firstUntil = until;
    else voices[voices.length - 1].until = until;
    const source = context.createBufferSource();
    source.buffer = buffer;
    const gain = context.createGain();
    gain.gain.value = 0;
    curve(gain.gain, up, at, seconds);
    gain.gain.setValueAtTime(1, until + 1 / context.sampleRate);
    source.connect(gain);
    gain.connect(into);
    source.start(at, Math.max(0, spans[index + 1].from - before));
    voices.push({ source, gain, until: Number.POSITIVE_INFINITY });
    outgoing = { source, gain };
  });
  // the first span's end no longer ends the song: the last span's does
  made.source.onended = () => {
    made.source.disconnect();
    lead.disconnect();
  };
  const last = voices[voices.length - 1];
  last.source.onended = () => {
    for (const voice of voices) {
      voice.source.disconnect();
      voice.gain.disconnect();
    }
    lead.disconnect();
    if (teardown) teardown.call(made.source, new Event('ended'));
  };
  for (const voice of voices.slice(0, -1)) {
    voice.source.onended = () => {
      voice.source.disconnect();
      voice.gain.disconnect();
    };
  }
  return { map: kept, spans, leave, lead, firstUntil, voices };
}

/** Stop a song's sound at `when` (now when absent): an edited song's spans each stop at `when`
 * or at their own join, whichever comes first, so a later stop never lets a span play past its
 * join. */
export function stopSong(made: { source: AudioBufferSourceNode; edits?: Edited }, when?: number): void {
  const edits = made.edits;
  if (!edits) {
    stopSource(made.source, when);
    return;
  }
  const at = (until: number) => (when === undefined ? undefined : Math.min(when, until));
  stopSource(made.source, at(edits.firstUntil));
  for (const voice of edits.voices) stopSource(voice.source, at(voice.until));
}

/** Where a seek within the playing song plays from: a second its edit skips moves on to the
 * next span. Milliseconds in and out, as Scheduler.start takes them. */
export function seekMs(made: { duration: number; edits?: Edited } | null, offsetMs: number): number {
  if (!made?.edits) return offsetMs;
  return Math.round(snapForward(made.edits.map, made.duration, offsetMs / 1000) * 1000);
}
