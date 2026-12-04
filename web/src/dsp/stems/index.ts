/** The in-browser stem splitter (ADR-0459 Tier 3): Spleeter 4 stems (Deezer, MIT), cleared by
 * its Tier 3 record; `stem_separation` is ready on a device only with that device's own evidence
 * (deviceGate.ts, dsp/capability.ts). */

export * from './cache';
export * from './deviceGate';
export * from './gate';
export * from './model';
export * from './named';
export * from './observable';
export * from './prefetch';
export * from './shared';
export * from './windows';
export { hasWebGpu, loadStemRuntime, type StemBackend, type StemRuntime } from './runtime';
export {
  separateInWorker,
  spawnStemsWorker,
  workerSeparator,
  type SeparateOptions,
  type SeparationResult,
  type StemSeparator,
} from '../workers/stemsSpawn';
