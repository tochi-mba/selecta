/** Signalsmith Stretch as the render's warp stretcher, behind `render.device_stretch` (engine
 * audit D16).
 *
 * A device render speeds a song up or slows it down to line its beats up with the other's
 * (`dsp.stretch_to_warp`). The Desktop and the cloud studio use Rubber Band; the browser has used
 * its own WSOLA (../stretch.ts), which repeats and drops whole slices of the song and smears held
 * notes and voices. Signalsmith Stretch (MIT, vendored under ./vendor/signalsmith-stretch/, the
 * same module the key move uses, pitchShift.ts) is a phase vocoder, as Rubber Band is.
 *
 * The warp's pieces become the stretcher's playback rate, piece by piece: each block of input goes
 * in with the output its own piece's rate asks for, so the stretched song is as long as the warp
 * says to the sample. The stretcher hears its input `inputLatency` samples late, so the rate of a
 * block is read where the stretcher is hearing, not where the input is fed. The input starts with
 * `seek` over its first `inputLatency` samples and ends with `inputLatency` of silence and `flush`,
 * as the library's notes give for a fixed-length sound, and the first `outputLatency` samples of
 * output (its pre-roll) are dropped. What drift is left, `stretchToWarp` measures and removes, as it
 * does for every stretcher.
 *
 * Pitch is left where it was: transposition 1, formants untouched. Its output is not Rubber
 * Band's: a render made with it names it (`SIGNALSMITH_WARP_ID`), and its goldens compare it with
 * Rubber Band by the ear's measures (deviceStretch.golden.test.ts), never sample for sample.
 * Nothing it does leaves the device: it runs in the render worker on audio already there.
 */

import type { Channels } from './filters';
import { SIGNALSMITH_WARP_ID } from './ids';
import { f32 } from './npy';
import { SAMPLE_RATE } from './script';
import type { SignalsmithStretchWasm } from './vendor/signalsmith-stretch/SignalsmithStretch.mjs';
import type { Stretcher, StretchPieces } from './warpStretch';

export { SIGNALSMITH_WARP_ID };

/** As pitchShift.ts: above this, partials keep their spacing rather than moving as one. */
const TONALITY_HZ = 8000;
/** Samples per call into the module. */
const BLOCK = 8192;

/** The output the warp asks for: each piece's input samples over its rate. */
export function stretchedLength(pieces: StretchPieces, length: number): number {
  let total = 0;
  pieces.starts.forEach((start, k) => {
    const stop = k + 1 < pieces.starts.length ? Math.min(pieces.starts[k + 1], length) : length;
    if (stop > start) total += (stop - start) / pieces.ratios[k];
  });
  return Math.round(total);
}

/** A stretcher over one loaded module. The module holds one stretcher, so calls run one at a time,
 * as a worker's do; each call starts it afresh. */
export function signalsmithStretcher(wasm: SignalsmithStretchWasm): Stretcher {
  return {
    id: SIGNALSMITH_WARP_ID,
    stretch(channels: Channels, sampleRate: number, pieces: StretchPieces): Channels {
      const count = channels.length;
      const length = count ? channels[0].length : 0;
      if (count === 0 || length === 0) return channels.map(() => new Float32Array(0));
      if (!pieces.starts.length || pieces.starts.length !== pieces.ratios.length || !pieces.ratios.every((ratio) => Number.isFinite(ratio) && ratio > 0)) {
        throw new Error('the warp has no usable speeds');
      }
      const expected = stretchedLength(pieces, length);
      wasm._presetDefault(count, sampleRate);
      wasm._reset();
      wasm._setTransposeFactor(1, TONALITY_HZ / sampleRate);
      wasm._setFormantFactor(1, 0);
      wasm._setFormantBase(0);
      const inputLatency = wasm._inputLatency();
      const outputLatency = wasm._outputLatency();
      const block = Math.max(BLOCK, inputLatency + 2, outputLatency + 2);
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
      const out = channels.map(() => new Float32Array(outputLatency + expected + block));
      let written = 0;
      const take = (size: number) => {
        views();
        out.forEach((channel, c) => {
          const room = Math.min(size, channel.length - written);
          if (room > 0) channel.set(outputs[c].subarray(0, room), written);
        });
        written += size;
      };
      // the piece being heard, walking forwards with the input
      let piece = 0;
      const pieceAt = (heard: number): number => {
        while (piece + 1 < pieces.starts.length && pieces.starts[piece + 1] <= heard) piece += 1;
        return piece;
      };
      const pieceEnd = (k: number): number => (k + 1 < pieces.starts.length ? pieces.starts[k + 1] : Infinity);

      // the first inputLatency samples prime it, at the first piece's speed
      feed(0, inputLatency);
      wasm._seek(inputLatency, pieces.ratios[0]);
      const end = Math.max(length, inputLatency) + inputLatency;
      let target = 0;
      let produced = 0;
      for (let position = inputLatency; position < end;) {
        const heard = position - inputLatency;
        const k = pieceAt(heard);
        const ratio = pieces.ratios[k];
        const most = Math.max(1, Math.floor((block - 2) * Math.min(1, ratio)));
        const size = Math.min(most, end - position, Math.max(1, pieceEnd(k) - heard));
        target += size / ratio;
        const emit = Math.round(target) - produced;
        feed(position, size);
        wasm._process(size, emit);
        take(emit);
        produced += emit;
        position += size;
      }
      wasm._flush(outputLatency);
      take(outputLatency);
      // the first outputLatency samples are the stretcher's own pre-roll
      return out.map((channel) => channel.slice(outputLatency, outputLatency + expected));
    },
  };
}

type VendoredModule = typeof import('./vendor/signalsmith-stretch/SignalsmithStretch.mjs');

let loading: Promise<Stretcher | null> | null = null;

/** The stretcher, loaded once per worker and proven on a quarter second of tone (back at the warp's
 * length, finite, not silent), or null where the module can't load here: the render then
 * stretches with WSOLA, as with the flag off, and names it. */
export function loadWarpStretcher(load: () => Promise<VendoredModule> = () => import('./vendor/signalsmith-stretch/SignalsmithStretch.mjs')): Promise<Stretcher | null> {
  loading ??= (async () => {
    try {
      const { emscriptenFactory } = await load();
      const stretcher = signalsmithStretcher(await emscriptenFactory());
      const tone = new Float32Array(SAMPLE_RATE / 4);
      for (let index = 0; index < tone.length; index += 1) tone[index] = f32(0.5 * Math.sin((2 * Math.PI * 440 * index) / SAMPLE_RATE));
      const pieces = { starts: [0, tone.length / 2], ratios: [1.25, 0.8] };
      const result = stretcher.stretch([tone], SAMPLE_RATE, pieces);
      if (!Array.isArray(result)) return null;
      const [made] = result;
      if (made.length !== stretchedLength(pieces, tone.length) || !made.every(Number.isFinite) || !made.some((value) => Math.abs(value) > 0.05)) return null;
      return stretcher;
    } catch {
      return null;
    }
  })();
  return loading;
}

/** Forget a loaded stretcher (tests). */
export function forgetWarpStretcher(): void {
  loading = null;
}
