import type { BeatEstimate } from '../dsp/analysis/beatSource';
import {
  BROWSER_BEATS_IMPLEMENTATION,
  DEVICE_ANALYSIS_IMPLEMENTATION,
  EARLIER_ANALYSIS_IMPLEMENTATIONS,
  factsVersion,
  NEURAL_BEATS_IMPLEMENTATION,
} from '../dsp/analysis/deviceAnalysisIds';
import type { SongFacts } from '../dsp/analysis/song';
import { derivedStore, type DerivedStore } from '../media/derived';

/** Song facts measured on this device (cloud.device_analysis, ADR-0479 phase 5).
 *
 * The background profiler (tonalProfiles.ts) measures each song once, in the analysis worker,
 * and keeps the result here: in this browser's device-wide derived store (media/derived.ts),
 * kind `analysis`, keyed by the file's content hash and by `factsVersion()` (the analysis
 * implementation and the beat source together), so a new implementation or a new beat source
 * measures every song again. Nothing here is sent anywhere; factsUploader.ts sends the numbers.
 *
 * A song measured with the interim beat source keeps that record until the neural tracker
 * (dsp/analysis/beatThis/) measures it again; reads prefer the neural record. A song measured by
 * an older port stays readable until the new port measures it (audit C11 on this device: a new
 * port used to leave every song without facts, and so every mix unplannable, until then), and
 * the new port measures it with the beats the older one found (`keptBeats`), so no tracker runs.
 *
 * Read only for hashes the caller's own song index holds and has proven, as every derived kind.
 */

export type FactsRecord =
  | { sha: string; version: string; facts: SongFacts }
  | { sha: string; version: string; unreadable: 'too_large' | 'too_long' | 'undecodable' };

export type FactsStore = {
  /** Whether these bytes have a record (facts or unreadable) at `version`, the version of the
   * beat source this device measures with now (the interim one when not given), or a record of
   * this port with a better source (the neural tracker's, when the interim one is asked for). */
  has(sha: string, version?: string): Promise<boolean>;
  put(record: FactsRecord): Promise<void>;
  /** Beats an older port found in these bytes, good enough for `beatSource` (its own or the neural
   * tracker's), for measuring them again without a tracker; null when there are none. */
  keptBeats?(sha: string, beatSource?: string): Promise<BeatEstimate | null>;
};

/** The beat sources whose beats stand for `beatSource`'s, best first: the neural tracker's stand
 * for the interim source's, never the other way round (that would keep a song off the tracker). */
function asGoodAs(beatSource: string): string[] {
  return beatSource === NEURAL_BEATS_IMPLEMENTATION ? [NEURAL_BEATS_IMPLEMENTATION] : [NEURAL_BEATS_IMPLEMENTATION, beatSource];
}

/** The store over the device-wide derived store. A browser that keeps nothing (private
 * browsing) keeps the record for this visit only, so a song is measured once a visit at most. */
export function deviceFactsStore(open: () => Promise<DerivedStore> = derivedStore): FactsStore {
  return {
    async has(sha, version = factsVersion()) {
      const store = await open();
      if ((await store.get<FactsRecord>('analysis', version, sha)) !== null) return true;
      const better = factsVersion(NEURAL_BEATS_IMPLEMENTATION);
      return version === factsVersion(BROWSER_BEATS_IMPLEMENTATION) && (await store.get<FactsRecord>('analysis', better, sha)) !== null;
    },
    async put(record) {
      await (await open()).put('analysis', record.version, record.sha, record);
    },
    async keptBeats(sha, beatSource = BROWSER_BEATS_IMPLEMENTATION) {
      const store = await open();
      for (const analysis of [...EARLIER_ANALYSIS_IMPLEMENTATIONS].reverse()) {
        for (const source of asGoodAs(beatSource)) {
          const record = await store.get<FactsRecord>('analysis', factsVersion(source, analysis), sha);
          const facts = record && 'facts' in record ? record.facts : null;
          const raw = facts?.arrays;
          if (!facts || !raw || raw.raw_beats.length < 2) continue;
          return {
            beats: Float64Array.from(raw.raw_beats),
            downbeats: Float64Array.from(raw.raw_downbeats),
            confidence: facts.beat_confidence,
            implementation: facts.beat_source,
          };
        }
      }
      return null;
    },
  };
}

/** The versions a song's facts are read at, best first: the neural tracker's before the interim
 * source's, and with each, this port's before an older one's (the account's `RANK`, reversed). */
export const FACTS_READ_ORDER: readonly string[] = [NEURAL_BEATS_IMPLEMENTATION, BROWSER_BEATS_IMPLEMENTATION].flatMap((beats) =>
  [DEVICE_ANALYSIS_IMPLEMENTATION, ...[...EARLIER_ANALYSIS_IMPLEMENTATIONS].reverse()].map((analysis) => factsVersion(beats, analysis)));

/** One song's best facts measured here (see `FACTS_READ_ORDER`), or null when it has none at
 * any of them (never measured, or unreadable). `sha` must come from the caller's own song index. */
export async function songFacts(sha: string, open: () => Promise<DerivedStore> = derivedStore): Promise<SongFacts | null> {
  const store = await open();
  for (const version of FACTS_READ_ORDER) {
    const record = await store.get<FactsRecord>('analysis', version, sha);
    if (record && 'facts' in record) return record.facts;
  }
  return null;
}
