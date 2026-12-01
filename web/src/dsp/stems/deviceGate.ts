/** This device's own stem evidence, gathered in one place (ADR-0459 Tier 3, BF-0459-07).
 *
 * The signed licence record (capability.ts STEMS_LICENCE_RECORD) clears the model for every
 * device; each device still proves itself before it splits a song:
 * - the published file is on this device and matched its SHA-256 (model.ts's verified marker);
 * - the crash guard is clear (gate.ts): a page that died mid-split keeps stems off until the
 *   member asks to try again;
 * - its own benchmark: one synthetic segment (11.8 s of audio) through the real worker, at most
 *   0.5 s of work per second of audio, on this device with this model within 30 days (gate.ts);
 * - while splitting, low battery and a thermal slowdown pause it (prefetch.ts, `watchBattery`).
 *
 * The capability roster reads `stemEvidenceHere()`, so stem moves play only where all of it holds,
 * and the stems surfaces read `stemDeviceReason()` to say plainly why a device is not fast enough.
 */

import { STEMS_LICENCE_RECORD, stemSeparationEvidenceState, type StemEvidence, type Tier3EvidenceState } from '../capability';
import type { StemSeparator } from '../workers/stemsSpawn';
import {
  crashGuardState,
  measureStemCalibration,
  recallStemCalibration,
  rememberStemCalibration,
  stemCalibrationState,
  type KeyValueStore,
} from './gate';
import { stemModelVerifiedHere } from './model';
import { observable, type Observable } from './observable';

const DEVICE_KEY = 'selecta.dsp.stems.deviceId';
export const STEMS_FAILED_REASON = 'the stem splitter could not run on this device';

function defaultStore(): KeyValueStore | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

function freshId(): string {
  const random = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  return `stems-${random}`;
}

/** A stable id for this browser's stem measurements; made once and kept. */
export function stemDeviceId(store: KeyValueStore | null = defaultStore()): string {
  if (!store) return 'stems-this-page';
  try {
    const kept = store.getItem(DEVICE_KEY);
    if (kept) return kept;
    const made = freshId();
    store.setItem(DEVICE_KEY, made);
    return made;
  } catch {
    return 'stems-this-page';
  }
}

const changed = observable(0);
/** Ticks when this device's evidence changes (a benchmark finished), for anything showing it. */
export const stemEvidenceChanges: Observable<number> = changed;
let failedThisVisit = false;
let measuring: Promise<Tier3EvidenceState> | null = null;

/** What the capability roster needs to call stem separation ready on this device. */
export function stemEvidenceHere(options: { budgetAtFloor?: boolean; store?: KeyValueStore | null; now?: number } = {}): StemEvidence {
  const store = options.store === undefined ? defaultStore() : options.store;
  const modelSha256 = stemModelVerifiedHere();
  const deviceId = stemDeviceId(store);
  return {
    licenceRecord: STEMS_LICENCE_RECORD,
    modelSha256,
    deviceId,
    benchmark: recallStemCalibration(deviceId, modelSha256, store, options.now),
    crashGuard: crashGuardState(store),
    budgetAtFloor: options.budgetAtFloor,
  };
}

/** Whether this device may split stems now, with the plain reason when not. */
export function stemsRunHere(options: { budgetAtFloor?: boolean; store?: KeyValueStore | null; now?: number } = {}): Tier3EvidenceState {
  return stemSeparationEvidenceState(stemEvidenceHere(options), { now: options.now });
}

/** The reason a device that has the splitter can't use it: measured too slow, or it failed to run.
 * Null when nothing measured says no (not downloaded yet, or not measured yet). */
export function stemDeviceReason(store: KeyValueStore | null = defaultStore(), now = Date.now()): string | null {
  if (failedThisVisit) return STEMS_FAILED_REASON;
  const sha = stemModelVerifiedHere();
  if (!sha) return null;
  const deviceId = stemDeviceId(store);
  const kept = recallStemCalibration(deviceId, sha, store, now);
  if (!kept) return null;
  const state = stemCalibrationState(kept, deviceId, sha, now);
  return state.supported ? null : state.reason;
}

/** The benchmarked speed, for the prefetcher's thermal watch; null until measured. */
export function stemSpeedHere(store: KeyValueStore | null = defaultStore(), now = Date.now()): number | null {
  const sha = stemModelVerifiedHere();
  if (!sha) return null;
  const kept = recallStemCalibration(stemDeviceId(store), sha, store, now);
  return kept ? kept.secondsPerAudioSecond : null;
}

/** Measure this device once its model is verified and no measurement stands. One at a time; a
 * failure is not retried on this visit. Resolves with whether stems may run here. */
export function measureStemsHere(separate: StemSeparator, store: KeyValueStore | null = defaultStore()): Promise<Tier3EvidenceState> {
  const sha = stemModelVerifiedHere();
  if (!sha) return Promise.resolve({ supported: false, reason: 'the stem splitter is not on this device' });
  if (failedThisVisit) return Promise.resolve({ supported: false, reason: STEMS_FAILED_REASON });
  const deviceId = stemDeviceId(store);
  const kept = recallStemCalibration(deviceId, sha, store);
  if (kept) return Promise.resolve(stemCalibrationState(kept, deviceId, sha));
  const crash = crashGuardState(store);
  if (!crash.clear) return Promise.resolve({ supported: false, reason: crash.reason });
  measuring ??= (async () => {
    try {
      const calibration = await measureStemCalibration({
        separate: (channels) => separate(channels, { owned: true }),
        deviceId,
        modelSha256: sha,
      }, store);
      rememberStemCalibration(calibration, store);
      return stemCalibrationState(calibration, deviceId, sha);
    } catch {
      failedThisVisit = true;
      return { supported: false as const, reason: STEMS_FAILED_REASON };
    } finally {
      measuring = null;
      changed.set(changed.get() + 1);
    }
  })();
  return measuring;
}

export function resetStemDeviceGateForTests(): void {
  failedThisVisit = false;
  measuring = null;
}
