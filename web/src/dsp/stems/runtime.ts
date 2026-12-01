/** The inference runtime for the stem splitter: onnxruntime-web, loaded only when needed.
 *
 * WebGPU is tried first when the browser exposes `navigator.gpu`; otherwise, or when the WebGPU
 * session cannot be created, WASM runs single-threaded. Single-threaded WASM needs no
 * SharedArrayBuffer, so the site needs no cross-origin isolation (COOP/COEP) for stems. The
 * backend actually used is reported, because device evidence is per backend.
 *
 * The runtime hides which model runs: `separate` takes a stereo window and returns its stems as
 * planes in STEM_MODEL.stems order, through Spleeter's STFT masks (spleeter.ts, the published
 * model) or htdemucs's waveform chunks (adapter.ts and chunked.ts, kept for that model).
 */

import { htdemucsFeeds, htdemucsOutputs, type OrtLike, type OrtSessionLike, type OrtTensorLike } from './adapter';
import { separateChunked } from './chunked';
import { HTDEMUCS_MODEL, HTDEMUCS_SEGMENT_SAMPLES, STEM_MODEL, type StemModelSpec } from './model';
import { MODEL_BINS, SEGMENT_FRAMES, separateSpleeter, SPLEETER_STEMS } from './spleeter';

export type StemBackend = 'webgpu' | 'wasm';

export interface SeparateCallbacks {
  onProgress?: (done: number, total: number) => void;
  isCancelled?: () => boolean;
}

export interface StemRuntime {
  backend: StemBackend;
  implementation: string;
  /** Split one stereo 44.1 kHz window; returns stem-major planar channels in STEM_MODEL.stems order. */
  separate: (left: Float32Array, right: Float32Array, callbacks?: SeparateCallbacks) => Promise<Float32Array[]>;
  release: () => Promise<void>;
}

export interface StemRuntimeOptions {
  importOrt?: () => Promise<OrtLike>;
  /** Defaults to whether `navigator.gpu` exists in this context. */
  webgpu?: boolean;
  /** Defaults to the published model (STEM_MODEL). */
  spec?: StemModelSpec;
}

export function hasWebGpu(): boolean {
  return typeof navigator !== 'undefined' && !!(navigator as Navigator & { gpu?: unknown }).gpu;
}

/** onnxruntime-web's portable WASM build, the one every model here runs on. */
export async function importOrtWasm(): Promise<OrtLike> {
  // Cloudflare Pages rejects the WebGPU/JSEP and Asyncify binaries because each exceeds its
  // 25 MiB per-file limit. The portable WASM build is 14 MiB and keeps local stem splitting
  // available; callers can still inject a WebGPU-capable runtime when hosted elsewhere.
  return (await import('onnxruntime-web/wasm')) as unknown as OrtLike;
}

export const SPLEETER_INPUT_NAME = 'magnitude';
export const SPLEETER_OUTPUT_NAME = 'masks';

/** One Spleeter segment through the session: [1, 2, 512, 1536] in, [1, 4, 2, 512, 1536] out.
 * Anything else from the session is refused rather than reinterpreted. */
export async function spleeterMasks(ort: OrtLike, session: OrtSessionLike, magnitude: Float32Array): Promise<Float32Array> {
  const input: OrtTensorLike = new ort.Tensor('float32', magnitude, [1, 2, SEGMENT_FRAMES, MODEL_BINS]);
  const outputs = await session.run({ [SPLEETER_INPUT_NAME]: input });
  const tensor = outputs[SPLEETER_OUTPUT_NAME];
  const expected = [1, SPLEETER_STEMS.length, 2, SEGMENT_FRAMES, MODEL_BINS];
  if (!tensor || tensor.dims.length !== expected.length || tensor.dims.some((size, axis) => size !== expected[axis])) {
    throw new Error(`The stem model returned ${tensor ? `[${tensor.dims.join(', ')}]` : 'nothing'}, expected [${expected.join(', ')}].`);
  }
  if (!(tensor.data instanceof Float32Array)) throw new Error('The stem model did not return float32 masks.');
  return tensor.data;
}

export async function loadStemRuntime(model: Uint8Array, options: StemRuntimeOptions = {}): Promise<StemRuntime> {
  const ort = await (options.importOrt ?? importOrtWasm)();
  const spec = options.spec ?? STEM_MODEL;
  ort.env.wasm.numThreads = 1;
  ort.env.wasm.proxy = false;
  const tryWebGpu = options.webgpu ?? hasWebGpu();
  let session: OrtSessionLike | null = null;
  let backend: StemBackend = 'wasm';
  if (tryWebGpu) {
    try {
      session = await ort.InferenceSession.create(model, { executionProviders: ['webgpu'], graphOptimizationLevel: 'all' });
      backend = 'webgpu';
    } catch {
      session = null;
    }
  }
  if (!session) {
    session = await ort.InferenceSession.create(model, { executionProviders: ['wasm'], graphOptimizationLevel: 'all' });
    backend = 'wasm';
  }
  const live = session;
  const separate: StemRuntime['separate'] = spec.kind === 'spleeter'
    ? (left, right, callbacks = {}) => separateSpleeter(left, right, (magnitude) => spleeterMasks(ort, live, magnitude), {
      order: spec.stems,
      onProgress: callbacks.onProgress,
      isCancelled: callbacks.isCancelled,
    })
    : (left, right, callbacks = {}) => separateChunked(left, right, async (segLeft, segRight) => htdemucsOutputs(await live.run(htdemucsFeeds(ort, segLeft, segRight)), segLeft.length), {
      segmentSamples: HTDEMUCS_SEGMENT_SAMPLES,
      overlap: HTDEMUCS_MODEL.overlap,
      planes: HTDEMUCS_MODEL.stems.length * 2,
      onProgress: callbacks.onProgress,
      isCancelled: callbacks.isCancelled,
    });
  return {
    backend,
    implementation: spec.implementation,
    separate,
    release: async () => {
      await live.release?.();
    },
  };
}
