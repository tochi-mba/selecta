/** Types for the vendored Signalsmith Stretch web release (SignalsmithStretch.mjs beside this).
 *
 * Source: the official npm release `signalsmith-stretch` 1.3.2 by Geraint Luff (Signalsmith
 * Audio), whose home is https://signalsmith-audio.co.uk/code/stretch/ and mirror
 * https://github.com/Signalsmith-Audio/signalsmith-stretch. MIT licence (LICENSE.txt beside this,
 * from the repository). The file is the release byte for byte except two lines marked
 * `SelectaDJ:`, which keep and export the WASM module's own factory so it runs offline in the
 * render worker (pitchShift.ts) instead of only inside an AudioWorklet. Without those two lines
 * its SHA-256 is 97530b11d5bc01015af4cde40d6aa55ff10c40aa1294ca4c8c5762027d517a46 (pitchShift.test.ts
 * checks it). The exported functions are those of the release's web/emscripten/main.cpp. */

export interface SignalsmithStretchWasm {
  /** The module's memory, as bytes; re-read after any call that may allocate. */
  HEAP8: Int8Array;
  /** Room for `length` samples of input and of output per channel; returns where it starts:
   * input channel c at `pointer + 4 * length * c`, output at `pointer + 4 * length * (c + channels)`. */
  _setBuffers(channels: number, length: number): number;
  _blockSamples(): number;
  _intervalSamples(): number;
  _inputLatency(): number;
  _outputLatency(): number;
  _reset(): void;
  _presetDefault(channels: number, sampleRate: number): void;
  _presetCheaper(channels: number, sampleRate: number): void;
  _configure(channels: number, blockSamples: number, intervalSamples: number, splitComputation: number): void;
  /** `tonalityLimit` as a share of the sample rate. */
  _setTransposeFactor(multiplier: number, tonalityLimit: number): void;
  _setTransposeSemitones(semitones: number, tonalityLimit: number): void;
  _setFormantFactor(multiplier: number, compensatePitch: number): void;
  _setFormantSemitones(semitones: number, compensatePitch: number): void;
  /** A rough fundamental as a share of the sample rate, or 0 to track it. */
  _setFormantBase(frequency: number): void;
  _seek(inputSamples: number, playbackRate: number): void;
  _process(inputSamples: number, outputSamples: number): void;
  _flush(outputSamples: number): void;
}

/** The WASM module, made fresh (each call instantiates its own). */
export declare function emscriptenFactory(moduleArg?: Record<string, unknown>): Promise<SignalsmithStretchWasm>;

/** The release's own export: an AudioWorklet node for live playback, unused here. */
declare function SignalsmithStretch(audioContext: BaseAudioContext, options?: AudioWorkletNodeOptions): Promise<AudioWorkletNode>;
export default SignalsmithStretch;
