/** The ids that say who measured a song's facts on this device, kept apart from the measuring
 * code so the page can name a version without loading the analysis (which runs in the worker).
 * docs/engineering/device-analysis.md lists them. */

/** The whole-song analysis port (song.ts). The account keeps an allowlist of these
 * (src/selecta/engine_store/facts.py); bump it when any measurement changes what it returns.
 * 2: the tone bars, and the key as Python's fallback finds it (EDMA, its own confidence). */
export const DEVICE_ANALYSIS_IMPLEMENTATION = 'web-dsp-2';

/** The ports before this one. Their facts stay readable (`songFacts.ts`) until a song is measured
 * again, so a new port never leaves a library unplannable while it measures. */
export const EARLIER_ANALYSIS_IMPLEMENTATIONS: readonly string[] = ['web-dsp-1'];

/** The Desktop recipe the port follows (the Desktop analysis version). */
export const PYTHON_ANALYSIS_VERSION = 3;

/** The interim beat source (beatSource.ts): whole-song autocorrelation tempo and a comb phase. */
export const BROWSER_BEATS_IMPLEMENTATION = 'web-onset-comb-beats-1';

/** The Desktop's neural tracker in the browser (beatThis/source.ts). */
export const NEURAL_BEATS_IMPLEMENTATION = 'web-beatthis-small0-1';

/** The version a stored measurement is keyed by, and the implementation the account is told:
 * the analysis and the beat source together, so a new beat source measures every song again
 * and the account can tell the sources apart. */
export function factsVersion(beatSource = BROWSER_BEATS_IMPLEMENTATION, analysis = DEVICE_ANALYSIS_IMPLEMENTATION): string {
  return `${analysis}+${beatSource}`;
}

/** Device implementations, lowest first, as the account ranks them (engine_store/facts.py
 * `RANK`). Plain `web-dsp-1` is what clients sent before the beat source was named. The beat
 * source ranks first (the neural tracker's beats over the interim source's, whatever the port),
 * then the port: a newer port with the same beats ranks above an older one, so the account takes
 * a song measured again. */
export const DEVICE_RANK: readonly string[] = [
  EARLIER_ANALYSIS_IMPLEMENTATIONS[0],
  ...[BROWSER_BEATS_IMPLEMENTATION, NEURAL_BEATS_IMPLEMENTATION].flatMap((beats) =>
    [...EARLIER_ANALYSIS_IMPLEMENTATIONS, DEVICE_ANALYSIS_IMPLEMENTATION].map((analysis) => factsVersion(beats, analysis))),
];

/** Where an implementation stands among this device's; -1 when it is none of them. */
export function deviceRank(implementation: string): number {
  return DEVICE_RANK.indexOf(implementation);
}
