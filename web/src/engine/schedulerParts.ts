import type { GainPoint } from '../dsp/crossfade';
import { applySends, canMakeEffects, makeReturns, type EffectReturn } from '../dsp/seamEffects';
import { applyMoves, canMakeMoves, makeMovesChain, makePhaseMatch, type MovesChain } from '../dsp/seamMoves';
import type { SeamEvent, SeamStems, StretchedClip } from '../dsp/seams';
import type { StemLayer } from '../dsp/stemMoves/types';

/** Parts of the playback core (scheduler.ts) that need none of its state: the gain point writer,
 * a stop that tolerates a source that never started, a stretched entry's clip, a rendered seam's
 * clip, and the stem move's sources. Each part's `until` is when its own stop was set, so a
 * transition taken back by a live merge (cloud.live_merge) can leave it where it was. */

/** One stem of a stem move: its source, move chain, fader and echo returns. */
export type StemVoice = { source: AudioBufferSourceNode; gain: GainNode; moves?: MovesChain; until?: number };
/** B's stretched entry clip, its fader, and `hand`, which brings native B in at the handover. */
export type Clip = { source: AudioBufferSourceNode; gain: GainNode; hand: GainNode; until?: number };
/** A rendered seam's clip (renderedSeam.ts): it carries its songs' levels already, so it goes
 * straight to the deck, past the layer's fader and level (through the move chain's all-pass when
 * the songs play through one, `makePhaseMatch`). */
export type Rendered = { source: AudioBufferSourceNode; gain: GainNode; until?: number };

/** The parts of a song's layer these work on. */
type Parts = { source: AudioBufferSourceNode; gain: GainNode; moves?: MovesChain; clip?: Clip; rendered?: Rendered };

/** Give B's layer its stretched entry: the clip and native B both feed the move chain. */
export function addClipTo(context: BaseAudioContext, made: Parts, clip: StretchedClip): Clip {
  const buffer = context.createBuffer(clip.channels.length, clip.channels[0].length, clip.sampleRate);
  clip.channels.forEach((channel, index) => buffer.copyToChannel(channel as Float32Array<ArrayBuffer>, index));
  const into = made.moves?.input ?? made.gain;
  const hand = context.createGain();
  made.source.disconnect();
  made.source.connect(hand);
  hand.connect(into);
  const source = context.createBufferSource();
  source.buffer = buffer;
  const gain = context.createGain();
  source.connect(gain);
  gain.connect(into);
  source.onended = () => {
    source.disconnect();
    gain.disconnect();
  };
  made.clip = { source, gain, hand };
  return made.clip;
}

export function dropClip(made: Parts): void {
  if (!made.clip) return;
  stopSource(made.clip.source);
  made.clip.source.disconnect();
  made.clip.gain.disconnect();
  made.clip.hand.disconnect();
  made.clip = undefined;
}

export function dropRendered(made: Parts): void {
  if (!made.rendered) return;
  stopSource(made.rendered.source);
  made.rendered.source.disconnect();
  made.rendered.gain.disconnect();
  made.rendered = undefined;
}

/** Write a gain point list onto a param: the first point is set, the rest ramp linearly. */
export function applyPoints(param: AudioParam, points: readonly GainPoint[], base = 0): void {
  points.forEach(([at, value], index) => {
    const time = Math.max(0, base + at);
    if (index === 0) param.setValueAtTime(value, time);
    else param.linearRampToValueAtTime(value, time);
  });
}

export function stopSource(source: AudioBufferSourceNode, when?: number): void {
  try {
    source.stop(when);
  } catch {
    // a source that has not started cannot be stopped, and that is fine
  }
}

/** Build every stem's audio up front, so a failure falls back before anything is scheduled. */
export function stemAudio(context: BaseAudioContext, stems: SeamStems): Map<StemLayer, AudioBuffer> {
  const made = new Map<StemLayer, AudioBuffer>();
  const buffers = stems.buffers!;
  for (const layer of stems.plan.layers) {
    const channels = (layer.side === 'a' ? buffers.a : buffers.b).stems[layer.stem]!;
    const audio = context.createBuffer(channels.length, channels[0].length, buffers.sampleRate);
    channels.forEach((channel, index) => audio.copyToChannel(channel as Float32Array<ArrayBuffer>, index));
    made.set(layer, audio);
  }
  return made;
}

/** Where a stem's echo tail is kept while it rings, and how it is let go when its source ends. */
export type Ringing = {
  tails: Map<AudioBufferSourceNode, EffectReturn[]>;
  letRing(source: AudioBufferSourceNode): void;
};

/** Start every stem of a stem move on its own chain, A's into A's deck, B's into B's. */
export function playStems(
  context: BaseAudioContext,
  made: { stems?: StemVoice[] },
  stems: SeamStems,
  audio: Map<StemLayer, AudioBuffer>,
  base: number,
  outs: { a: AudioNode; b: AudioNode },
  ring: Ringing,
): void {
  const { plan, buffers } = stems;
  const nyquist = context.sampleRate / 2;
  made.stems = plan.layers.map((layer) => {
    const source = context.createBufferSource();
    source.buffer = audio.get(layer) as AudioBuffer;
    const shaped = layer.eq?.length || layer.filter?.length || layer.sends?.length;
    const moves = shaped && canMakeMoves(context) ? makeMovesChain(context) : undefined;
    // a stem with no moves still takes the chain's all-pass, so the stems and the native songs
    // either side stay in phase with each other
    const phase = !moves && canMakeMoves(context) ? makePhaseMatch(context) : undefined;
    const gain = context.createGain();
    const through = moves ?? phase;
    if (through) {
      source.connect(through.input);
      through.output.connect(gain);
    } else {
      source.connect(gain);
    }
    const out = outs[layer.side];
    gain.connect(out);
    const deck = layer.side;
    if (moves) {
      const events: SeamEvent[] = [
        ...(layer.eq ?? []).flatMap((eq) => eq.points.map(([at, value]) => ({ deck, kind: 'eq' as const, band: eq.band, at, value }))),
        ...(layer.filter ?? []).flatMap((sweep) => sweep.points.map(([at, hz]) => ({ deck, kind: 'filter' as const, filter: sweep.filter, at, hz }))),
      ];
      applyMoves(moves, events, base, nyquist);
      if (layer.sends?.length && plan.echo && canMakeEffects(context)) {
        const returns = makeReturns(context, moves.output, out, { echo: plan.echo });
        ring.tails.set(source, returns);
        const sends = layer.sends.flatMap((send) => send.points.map(([at, value]) => ({ deck, kind: 'send' as const, effect: 'echo' as const, at, value })));
        for (const made of returns) applySends(made, sends, base);
      }
    }
    // silent until its first point, whatever lies between the source's start and that point
    gain.gain.setValueAtTime(layer.gain[0][1], Math.max(0, base + Math.min(layer.from, layer.gain[0][0])));
    applyPoints(gain.gain, layer.gain, base);
    const offset = layer.side === 'a' ? layer.sourceFrom - buffers!.a.origin : layer.from - buffers!.b.at;
    source.start(Math.max(0, base + layer.from), Math.max(0, offset));
    const until = base + layer.until;
    stopSource(source, until);
    source.onended = () => {
      ring.letRing(source);
      source.disconnect();
      moves?.dispose();
      phase?.dispose();
      gain.disconnect();
    };
    return { source, gain, moves, until };
  });
}
