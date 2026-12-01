import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { STEMS_LICENCE_RECORD } from '../capability';
import type { StemSeparator } from '../workers/stemsSpawn';
import {
  measureStemsHere,
  resetStemDeviceGateForTests,
  stemDeviceId,
  stemDeviceReason,
  stemEvidenceHere,
  stemsRunHere,
  stemSpeedHere,
  STEMS_FAILED_REASON,
} from './deviceGate';
import { rememberStemCalibration, STEM_CALIBRATION_IMPLEMENTATION, type KeyValueStore } from './gate';
import { STEM_MODEL, STEM_MODEL_ARTEFACT } from './model';

function memoryStore(): KeyValueStore {
  const map = new Map<string, string>();
  return { getItem: (key) => map.get(key) ?? null, setItem: (key, value) => { map.set(key, value); }, removeItem: (key) => { map.delete(key); } };
}

const artefact = STEM_MODEL_ARTEFACT!;

/** What the model manager writes once the published file has matched its SHA-256 here. */
function verifyHere(): void {
  localStorage.setItem('selecta.dsp.stems.model', JSON.stringify({ implementation: artefact.implementation, sha256: artefact.sha256, bytes: artefact.bytes, verifiedAt: 1 }));
}

const quickSeparator = (delayMs = 5): StemSeparator => async (channels) => {
  await new Promise((resolve) => setTimeout(resolve, delayMs));
  return { backend: 'wasm', implementation: STEM_MODEL.implementation, stems: Array.from({ length: 8 }, (_, plane) => channels[plane % 2]) };
};

describe("this device's own stem evidence (deviceGate.ts)", () => {
  beforeEach(() => {
    localStorage.clear();
    resetStemDeviceGateForTests();
  });
  afterEach(() => localStorage.clear());

  it('keeps one id per browser', () => {
    const store = memoryStore();
    const first = stemDeviceId(store);
    expect(first).toMatch(/^stems-/);
    expect(stemDeviceId(store)).toBe(first);
  });

  it('without the verified file, stems may not run and nothing measured says why', async () => {
    const store = memoryStore();
    expect(stemEvidenceHere({ store })).toMatchObject({ licenceRecord: STEMS_LICENCE_RECORD, modelSha256: null, benchmark: null, crashGuard: { clear: true } });
    expect(stemsRunHere({ store })).toMatchObject({ supported: false, reason: expect.stringMatching(/missing or not the published one/) });
    expect(stemDeviceReason(store)).toBeNull();
    await expect(measureStemsHere(quickSeparator(), store)).resolves.toMatchObject({ supported: false, reason: expect.stringMatching(/not on this device/) });
  });

  it('measures once through the separator when the file is verified, then stems run here', async () => {
    verifyHere();
    const store = memoryStore();
    let calls = 0;
    const counting: StemSeparator = async (channels, options) => { calls += 1; return quickSeparator()(channels, options); };
    expect(stemsRunHere({ store })).toMatchObject({ supported: false, reason: expect.stringMatching(/not been measured/) });
    await expect(measureStemsHere(counting, store)).resolves.toEqual({ supported: true });
    await expect(measureStemsHere(counting, store)).resolves.toEqual({ supported: true });
    expect(calls).toBe(1);
    expect(stemsRunHere({ store })).toEqual({ supported: true });
    expect(stemEvidenceHere({ store }).modelSha256).toBe(artefact.sha256);
    expect(stemSpeedHere(store)).toBeGreaterThan(0);
    expect(stemDeviceReason(store)).toBeNull();
    expect(stemsRunHere({ store, budgetAtFloor: true })).toMatchObject({ supported: false, reason: expect.stringMatching(/headroom/) });
  });

  it('a device measured too slow, or whose splitter failed, says so and does not run', async () => {
    verifyHere();
    const store = memoryStore();
    rememberStemCalibration({
      implementation: STEM_CALIBRATION_IMPLEMENTATION,
      deviceId: stemDeviceId(store),
      modelImplementation: STEM_MODEL.implementation,
      modelSha256: artefact.sha256,
      backend: 'wasm',
      calibratedAt: Date.now() - 1000,
      audioSeconds: 11.8,
      secondsPerAudioSecond: 0.62,
    }, store);
    expect(stemDeviceReason(store)).toMatch(/too slowly/);
    expect(stemsRunHere({ store })).toMatchObject({ supported: false, reason: expect.stringMatching(/too slowly/) });

    const fresh = memoryStore();
    const failing: StemSeparator = async () => { throw new Error('out of memory'); };
    await expect(measureStemsHere(failing, fresh)).resolves.toEqual({ supported: false, reason: STEMS_FAILED_REASON });
    expect(stemDeviceReason(fresh)).toBe(STEMS_FAILED_REASON);
    // the crash guard was disarmed again, so only a real crash would trip it
    expect(stemEvidenceHere({ store: fresh }).crashGuard).toEqual({ clear: true });
  });
});
