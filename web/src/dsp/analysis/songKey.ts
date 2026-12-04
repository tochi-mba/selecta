/** The song's key from its averaged chroma: an exact port of `analysis/key.py::chroma_key_edma`
 * and `camelot`, the key the Python analysis gives a song when the neural key model is not there
 * (`pipeline.analyse_audio`'s fallback, and every SelectaDJ worker's key). The neural model
 * (S-KEY) is not available in Cloud (ADR-0479, "Not decided here"), so this is the key the device
 * reports, with the confidence Python gives it (audit D6: the device used to key by the plain
 * Krumhansl-Schmuckler match with a fixed 0.2, so the two disagreed).
 *
 * The EDMA profiles (Faraldo) weigh the tonic, fifth and flat seventh as club, hip-hop, afro and
 * pop music use them, blended 65 to 35 with Krumhansl-Schmuckler and matched by normalised
 * correlation. `chromaKey` (the plain match, `key.py::chroma_key`) stays for comparison.
 */

import { KS_MAJOR, KS_MINOR, PITCH_NAMES } from './key';
import { pyRound } from './numeric';

const f32 = Math.fround;

/** Camelot numbers by pitch class, from `_CAMELOT_MAJOR` and `_CAMELOT_MINOR`. */
const CAMELOT_MAJOR: Record<number, number> = { 0: 8, 7: 9, 2: 10, 9: 11, 4: 12, 11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7 };
const CAMELOT_MINOR: Record<number, number> = { 9: 8, 4: 9, 11: 10, 6: 11, 1: 12, 8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7 };

/** Faraldo EDMA profiles, matching `_EDMA_MAJOR` and `_EDMA_MINOR` in key.py. */
export const EDMA_MAJOR = [1.0, 0.29, 0.5, 0.4, 0.6, 0.56, 0.32, 0.8, 0.31, 0.48, 0.42, 0.39] as const;
export const EDMA_MINOR = [1.0, 0.31, 0.44, 0.58, 0.33, 0.49, 0.29, 0.78, 0.43, 0.34, 0.53, 0.32] as const;

/** The confidence `chroma_key_edma` gives a profile with nothing in it. */
export const FLAT_KEY_CONFIDENCE = 0.15;

/** numpy's sum of a short float64 array (its pairwise sum: eight running sums, then the rest in
 * turn), so a mean lands on the same last bit. */
function numpySum(values: ArrayLike<number>): number {
  const n = values.length;
  if (n < 8) {
    let total = 0;
    for (let k = 0; k < n; k += 1) total += values[k];
    return total;
  }
  const r = Array.from({ length: 8 }, (_, k) => values[k]);
  let k = 8;
  for (; k < n - (n % 8); k += 8) for (let j = 0; j < 8; j += 1) r[j] += values[k + j];
  let total = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
  for (; k < n; k += 1) total += values[k];
  return total;
}

function dot(a: ArrayLike<number>, b: ArrayLike<number>): number {
  let total = 0;
  for (let k = 0; k < a.length; k += 1) total += a[k] * b[k];
  return total;
}

function blended(edma: readonly number[], ks: readonly number[]): number[] {
  const edmaTop = Math.max(...edma);
  const ksTop = Math.max(...ks);
  return edma.map((value, k) => 0.65 * (value / edmaTop) + 0.35 * (ks[k] / ksTop));
}

/** `chroma_key_edma(chroma_profile)`: the key name and its confidence, from 0.15 to 0.82,
 * rounded to three places as Python rounds it. */
export function chromaKeyEdma(chromaProfile: ArrayLike<number>): { key: string; confidence: number } {
  const vector = Float64Array.from(chromaProfile);
  const centre = numpySum(vector) / vector.length;
  const profile = Float64Array.from(vector, (value) => value - centre);
  const norm = Math.sqrt(dot(profile, profile));
  if (norm < 1e-9) return { key: 'C major', confidence: FLAT_KEY_CONFIDENCE };
  for (let k = 0; k < 12; k += 1) profile[k] /= norm;
  const scores: Array<{ score: number; name: string }> = [];
  const templates: Array<[number[], string]> = [[blended(EDMA_MAJOR, KS_MAJOR), 'major'], [blended(EDMA_MINOR, KS_MINOR), 'minor']];
  for (let tonic = 0; tonic < 12; tonic += 1) {
    for (const [template, label] of templates) {
      const centreOfTemplate = numpySum(template) / 12;
      // np.roll(template - mean, tonic): element k comes from k - tonic
      const shifted = Array.from({ length: 12 }, (_, k) => template[(k - tonic + 12) % 12] - centreOfTemplate);
      const templateNorm = Math.sqrt(dot(shifted, shifted)) || 1;
      scores.push({ score: dot(profile, shifted.map((value) => value / templateNorm)), name: `${PITCH_NAMES[tonic]} ${label}` });
    }
  }
  // Python's sort is stable: equal scores keep the order they were made in
  scores.sort((a, b) => b.score - a.score);
  const best = scores[0];
  const margin = Math.max(best.score - scores[1].score, 0);
  const confidence = Math.min(Math.max(0.2 + 0.5 * Math.max(best.score, 0) + 1.2 * margin, 0.15), 0.82);
  return { key: best.name, confidence: pyRound(confidence, 3) };
}

function centredTemplate(template: readonly number[]): number[] {
  let total = 0;
  for (const value of template) total += value;
  const centre = total / template.length;
  return template.map((value) => value - centre);
}

/** `chroma_key(chroma_profile)` for a float32 profile: e.g. 'A minor'. */
export function chromaKey(profile: Float32Array): string {
  let total = 0;
  for (let k = 0; k < 12; k += 1) total += profile[k];
  const centre = f32(total / 12);
  const centred = Array.from(profile, (value) => f32(value - centre));
  let bestScore = -Infinity;
  let bestName = 'C major';
  const templates: Array<[number[], string]> = [[centredTemplate(KS_MAJOR), 'major'], [centredTemplate(KS_MINOR), 'minor']];
  for (let tonic = 0; tonic < 12; tonic += 1) {
    for (const [template, label] of templates) {
      let score = 0;
      // np.roll(template, tonic): element k comes from k - tonic
      for (let k = 0; k < 12; k += 1) score += centred[k] * template[(k - tonic + 12) % 12];
      if (score > bestScore) {
        bestScore = score;
        bestName = `${PITCH_NAMES[tonic]} ${label}`;
      }
    }
  }
  return bestName;
}

/** `camelot(name)`: '8B' for C major, '8A' for A minor. */
export function camelotOfKey(name: string): string {
  const [note, mode] = name.split(' ');
  const pitch = (PITCH_NAMES as readonly string[]).indexOf(note);
  return mode.toLowerCase() === 'major' ? `${CAMELOT_MAJOR[pitch]}B` : `${CAMELOT_MINOR[pitch]}A`;
}
