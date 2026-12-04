/** The browser's key move: a part played some semitones away from its own key with every beat
 * where it was, the twin of the Rubber Band pass `dsp.stretch_to_warp(..., semitones)` makes on
 * the Desktop and in the cloud studio (render.script.KeyMove, cloud.key_moved_blend; a mashup's
 * voice, move.mashup). In "on this device" mode no audio leaves the device, so the key move is made
 * here, in the render worker.
 *
 * The shifter is Signalsmith Stretch (MIT, Geraint Luff / Signalsmith Audio), vendored from its
 * official web release under ./vendor/signalsmith-stretch/ with its licence. It is a phase-vocoder
 * stretcher in WebAssembly that also moves pitch, with formant compensation so a voice keeps its
 * own timbre instead of turning into a chipmunk, as Rubber Band's `preserve_formants` does.
 *
 * Pitch only, never time: the whole input goes through at real speed, its latency taken off exactly
 * (`seek` with the first `inputLatency` samples, silence after the end, then `flush`, as the
 * library's notes give for a fixed-length sound), so every onset comes back on the sample it
 * left. Its output is not Rubber Band's: a render with a key move names this shifter in its
 * implementation, and the goldens compare the two by ear's measures (family b), not samples.
 */

import type { Channels } from './filters';
import { f32 } from './npy';
import { SAMPLE_RATE } from './script';
import type { SignalsmithStretchWasm } from './vendor/signalsmith-stretch/SignalsmithStretch.mjs';

export interface PitchShifter {
  /** Names the implementation; a render with a key move records it. */
  id: string;
  /** `channels` moved `semitones`, as long as they are, every onset where it was, formants kept. */
  shift(channels: Channels, semitones: number): Channels;
}

export const PITCH_IMPLEMENTATION = 'signalsmith-stretch-1.3.2';

/** Above this the shifter keeps harmonics' spacing instead of moving them, as the library's own
 * web release does by default: highs stay bright rather than turning metallic. */
const TONALITY_HZ = 8000;
/** Samples per call into the module. */
const BLOCK = 8192;

/** A shifter over one loaded module. The module holds one stretcher, so calls run one at a time,
 * as a worker's do; each call starts it afresh, so one shift never colours the next. */
export function signalsmithShifter(wasm: SignalsmithStretchWasm): PitchShifter {
  return {
    id: PITCH_IMPLEMENTATION,
    shift(channels, semitones) {
      const count = channels.length;
      const length = channels[0].length;
      if (count === 0 || length === 0 || semitones === 0) return channels.map((channel) => Float32Array.from(channel));
      wasm._presetDefault(count, SAMPLE_RATE);
      wasm._reset();
      wasm._setTransposeSemitones(semitones, TONALITY_HZ / SAMPLE_RATE);
      // formants kept where they were, the pitch moved under them
      wasm._setFormantSemitones(0, 1);
      wasm._setFormantBase(0);
      const inputLatency = wasm._inputLatency();
      const outputLatency = wasm._outputLatency();
      const block = Math.max(BLOCK, inputLatency, outputLatency);
      const pointer = wasm._setBuffers(count, block);
      let memory = wasm.HEAP8.buffer;
      let inputs: Float32Array[] = [];
      let outputs: Float32Array[] = [];
      const views = () => {
        if (inputs.length && memory === wasm.HEAP8.buffer) return;
        memory = wasm.HEAP8.buffer;
        inputs = channels.map((_, c) => new Float32Array(memory, pointer + 4 * block * c, block));
        outputs = channels.map((_, c) => new Float32Array(memory, pointer + 4 * block * (c + count), block));
      };
      const feed = (from: number, size: number) => {
        views();
        channels.forEach((channel, c) => {
          const input = inputs[c];
          input.fill(0, 0, size);
          if (from < length) input.set(channel.subarray(from, Math.min(length, from + size)));
        });
      };
      const out = channels.map(() => new Float32Array(length + outputLatency));
      let written = 0;
      const take = (size: number) => {
        views();
        out.forEach((channel, c) => {
          const room = Math.min(size, channel.length - written);
          if (room > 0) channel.set(outputs[c].subarray(0, room), written);
        });
        written += size;
      };
      // the first inputLatency samples prime it, so processing starts on the input's first sample
      feed(0, inputLatency);
      wasm._seek(inputLatency, 1);
      // the rest of the input, then inputLatency of silence to carry processing to its end
      const end = Math.max(length, inputLatency) + inputLatency;
      for (let position = inputLatency; position < end; position += block) {
        const size = Math.min(block, end - position);
        feed(position, size);
        wasm._process(size, size);
        take(size);
      }
      wasm._flush(outputLatency);
      take(outputLatency);
      // the first outputLatency samples are the shifter's own pre-roll
      return out.map((channel) => channel.slice(outputLatency, outputLatency + length));
    },
  };
}

type VendoredModule = typeof import('./vendor/signalsmith-stretch/SignalsmithStretch.mjs');

let loading: Promise<PitchShifter | null> | null = null;

/** The shifter, loaded once per worker and proven on a quarter second of tone (the same length
 * back, finite, moved), or null where the module can't load here: a key move is then refused
 * (`unsupported_here`), never played in the recorded key. */
export function loadPitchShifter(load: () => Promise<VendoredModule> = () => import('./vendor/signalsmith-stretch/SignalsmithStretch.mjs')): Promise<PitchShifter | null> {
  loading ??= (async () => {
    try {
      const { emscriptenFactory } = await load();
      const shifter = signalsmithShifter(await emscriptenFactory());
      const tone = new Float32Array(SAMPLE_RATE / 4);
      for (let index = 0; index < tone.length; index += 1) tone[index] = f32(0.5 * Math.sin((2 * Math.PI * 440 * index) / SAMPLE_RATE));
      const [moved] = shifter.shift([tone], 2);
      if (moved.length !== tone.length || !moved.every(Number.isFinite)) return null;
      return shifter;
    } catch {
      return null;
    }
  })();
  return loading;
}

/** Forget a loaded shifter (tests). */
export function forgetPitchShifter(): void {
  loading = null;
}
