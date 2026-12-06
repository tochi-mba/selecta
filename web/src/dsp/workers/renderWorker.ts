/** Module worker that renders and audits one transition script offline (device studio,
 * ADR-0479; docs/engineering/device-render.md).
 *
 * A sibling of the analysis worker rather than a task inside it: a render is abandoned by ending
 * its worker (a song skipped mid-render), which must not take a long whole-song measurement down
 * with it, and the two never hold each other's audio. The request carries only the windows of
 * source audio the script reads (`engine.neededWindows`), transferred, not copied; the clip comes
 * back transferred. While it works the worker holds those windows, the clip and the render's
 * working signals, and lets go of all of them when it answers.
 *
 * `renderSeam` is a pure function so tests run the exact code the worker runs. A script that moves a
 * song to another key also needs the pitch shifter (render/pitchShift.ts), which the worker loads
 * once, the first time one asks, and passes in; without it that script is refused, never played
 * in the recorded key. Warps stretch with WSOLA, or with Signalsmith Stretch when the page asks
 * for it (`render.device_stretch`, render/warpSignalsmith.ts), loaded the same way.
 */

import { audit, auditFacts, beatOffset, type AuditReport, type VocalSpans } from '../render/audit';
import { renderScript, type SourceAudio, type SourceProvider } from '../render/engine';
import { POCKET_REACH_WIDE, rendererId } from '../render/ids';
import { loadPitchShifter, type PitchShifter } from '../render/pitchShift';
import { BEAT_CHECK, type AuditFacts } from '../render/repair';
import { SAMPLE_RATE, type SourceRef } from '../render/script';
import { hasKeyMove } from '../render/scriptFx';
import { readSourceRef, scriptFromJson } from '../render/scriptJson';
import { loadWarpStretcher } from '../render/warpSignalsmith';
import { type Stretcher, wsolaStretcher } from '../render/warpStretch';

export interface RenderSeamSource {
  /** The source reference as the script's JSON writes it (`{"song": 12, "role": "mix"}`). */
  ref: unknown;
  /** Stereo at 44,100 Hz; transferred. */
  channels: Float32Array[];
  /** The source sample where `channels[0][0]` sits. */
  offset: number;
  /** The whole source's length in samples, when the window ends before it. */
  length?: number;
}

export interface RenderSeamRequest {
  id: number;
  task: 'renderSeam';
  /** The script as JSON text (schema 1). */
  script: string;
  sources: RenderSeamSource[];
  vocalSpans?: VocalSpans;
  /** Whether `cloud.device_render` is on; the page decides, the worker refuses when it is not. */
  enabled: boolean;
  /** 'signalsmith' with `render.device_stretch` on: warps stretch with Signalsmith Stretch
   * (warpSignalsmith.ts). Anything else, or a module that can't load here, stretches with WSOLA. */
  stretch?: 'signalsmith';
  /** Seconds each way the pocket nudge searches: engine.ts `POCKET_REACH_WIDE` with
   * `render.pocket_reach` named on, else the engine's own `POCKET_REACH`. */
  pocketReach?: number;
}

export type RenderSeamResponse =
  | {
      id: number;
      status: 'ready';
      implementation: string;
      sampleRate: number;
      clip: Float32Array[];
      report: AuditReport;
      facts: AuditFacts;
      driftMs: { a: number; b: number; nudge: number };
      /** Seconds to delay B by to line the beats up (`audit.beat_offset`), measured only when the
       * beat check failed, for the second take `seam_making.tighten_beats` renders; else null. */
      beatOffset: number | null;
    }
  | { id: number; status: 'unsupported_here'; implementation: string; reason: string }
  | { id: number; status: 'off' | 'error'; implementation: string; reason: string };

function key(ref: SourceRef): string {
  return JSON.stringify([ref.song, ref.role, ref.stem, ref.start, ref.duration]);
}

/** A provider over the windows the request carried; a reference it was not given is an error. */
export function windowProvider(sources: RenderSeamSource[]): SourceProvider {
  const byRef = new Map<string, SourceAudio>();
  for (const source of sources) {
    byRef.set(key(readSourceRef(source.ref)), { channels: source.channels, sampleRate: SAMPLE_RATE, offset: source.offset, length: source.length });
  }
  return {
    samples(ref) {
      const found = byRef.get(key(ref));
      if (!found) throw new Error(`no audio was sent for source ${JSON.stringify(ref)}`);
      return found;
    },
  };
}

/** Render and audit one script. Pure; never throws (a failure comes back as data). `pitch` moves a
 * key-moved part (`neededShifter`). */
export function renderSeam(request: RenderSeamRequest, stretcher: Stretcher = wsolaStretcher, pitch?: PitchShifter): { response: RenderSeamResponse; transfer: ArrayBuffer[] } {
  // only the two reaches the engines know: anything else searches the default
  const pocketReach = request.pocketReach === POCKET_REACH_WIDE ? POCKET_REACH_WIDE : undefined;
  const implementation = `${rendererId(pocketReach)}+${stretcher.id}`;
  const { id } = request;
  if (request.enabled !== true) {
    return { response: { id, status: 'off', implementation, reason: 'rendering transitions on this device is switched off' }, transfer: [] };
  }
  try {
    const script = scriptFromJson(request.script);
    const rendered = renderScript(script, windowProvider(request.sources), stretcher, { pitch, pocketReach });
    if (rendered.status !== 'ready') return { response: { id, status: 'unsupported_here', implementation, reason: rendered.reason }, transfer: [] };
    const report = audit(rendered, request.vocalSpans ?? {});
    const clip = rendered.audio;
    const facts = auditFacts(report);
    const offset = facts.failures.some((check) => check.name === BEAT_CHECK) ? beatOffset(rendered) : null;
    return {
      response: { id, status: 'ready', implementation: rendered.implementation, sampleRate: SAMPLE_RATE, clip, report, facts, driftMs: rendered.driftMs, beatOffset: offset },
      transfer: clip.map((channel) => channel.buffer as ArrayBuffer),
    };
  } catch (problem) {
    return { response: { id, status: 'error', implementation, reason: problem instanceof Error ? problem.message : String(problem) }, transfer: [] };
  }
}

/** The pitch shifter when the request's script moves a song to another key, loaded on first use;
 * undefined otherwise, or when it can't load here (the render then refuses the key move). */
export async function neededShifter(request: RenderSeamRequest, load: () => Promise<PitchShifter | null> = loadPitchShifter): Promise<PitchShifter | undefined> {
  try {
    if (!request.enabled || !hasKeyMove(scriptFromJson(request.script))) return undefined;
    return (await load()) ?? undefined;
  } catch {
    // a script that doesn't read comes back as an error from renderSeam itself
    return undefined;
  }
}

/** The warp stretcher the request asks for: Signalsmith Stretch when it says so and the module
 * loads here, else WSOLA. The render names whichever it used. */
export async function neededStretcher(request: RenderSeamRequest, load: () => Promise<Stretcher | null> = loadWarpStretcher): Promise<Stretcher> {
  if (request.stretch !== 'signalsmith' || !request.enabled) return wsolaStretcher;
  try {
    return (await load()) ?? wsolaStretcher;
  } catch {
    return wsolaStretcher;
  }
}

/** The message body as a RenderSeamRequest, or null when it is not a well-formed one. */
export function trustedRenderRequest(data: unknown): RenderSeamRequest | null {
  if (typeof data !== 'object' || data === null) return null;
  const request = data as Partial<RenderSeamRequest>;
  if (typeof request.id !== 'number' || request.task !== 'renderSeam' || typeof request.script !== 'string' || !Array.isArray(request.sources)) return null;
  for (const source of request.sources) {
    if (!source || !Array.isArray(source.channels) || !source.channels.every((channel) => channel instanceof Float32Array) || typeof source.offset !== 'number') return null;
  }
  return request as RenderSeamRequest;
}

type WorkerScope = {
  onmessage: ((event: MessageEvent<unknown>) => void) | null;
  postMessage: (message: RenderSeamResponse, transfer: ArrayBuffer[]) => void;
};

const scope = globalThis as unknown as Partial<WorkerScope> & { window?: unknown };

// Only wire the message loop when running as a worker; importing this module stays side-effect free.
if (typeof scope.postMessage === 'function' && scope.window === undefined) {
  (scope as WorkerScope).onmessage = (event) => {
    // a dedicated worker only hears the page that spawned it, whose messages carry no origin
    if (event.origin !== '') return;
    const request = trustedRenderRequest(event.data);
    if (!request) return;
    void Promise.all([neededShifter(request), neededStretcher(request)]).then(([pitch, stretcher]) => {
      const { response, transfer } = renderSeam(request, stretcher, pitch);
      (scope as WorkerScope).postMessage(response, transfer);
    });
  };
}
