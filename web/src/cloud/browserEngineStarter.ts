import * as provider from '../dsp/seamProvider';
import { stemEvidenceHere } from '../dsp/stems';
import { createEngine, type BrowserSpeaker, type Engine } from '../engine';
import { createLevels, type Levels } from '../engine/level';
import { backgroundPlayOn } from '../devices/backgroundPlay';
import { flagOn } from '../flags';
import type { EngineStarter } from './deviceMusicPlayer';

// The shell player's engine starter, kept out of deviceMusicPlayer.ts so that file stays under the
// file-length cap (T-20261125-b2cd).

// ADR-0479 phase 1 (cloud.seam_lead, deviceMusicPlayer.ts SEAM_LEAD_FLAG)
const seamLeadOn = () => flagOn('cloud.seam_lead');
// one measuring worker for the page, made the first time a song needs its level
let levels: Levels | null = null;
export const songLevels = (): Levels => (levels ??= createLevels());

/** The real starter: AudioContext from the press, the measured probe, worker calibration, the
 * capability roster, then the speaker with its worker-backed seam provider. */
export const startBrowserEngine: EngineStarter = async (resolve, queueLength, seams, decoded) => {
  const engine: Engine = createEngine();
  try {
    const opened = engine.openContext({ fromUserGesture: true });
    if ('state' in opened) {
      engine.dispose();
      return { speaker: null, refusal: opened.reason };
    }
    const probe = await engine.probe(opened.context);
    let budgetEvidence = seams?.workerCalibration && seams.deviceId
      ? { calibration: seams.workerCalibration, deviceId: seams.deviceId, atFloor: false, deadlineMisses: 0 }
      : null;
    let stretch: Awaited<ReturnType<Engine['stretchEvidence']>> | null = null;
    // the limiter that really went in, once the speaker has installed it: without it the roster
    // named the compressor fallback even when the worklet limiter was running
    let limiter: Awaited<ReturnType<BrowserSpeaker['limiter']>> | null = null;
    // stems (cloud.browser_stems): this device's own evidence, read each time, since a benchmark
    // or a download may land while the mix plays (dsp/stems/deviceGate.ts)
    const rosterNow = () => engine.roster({ probe, limiter, workerBudget: budgetEvidence, stretch, stems: stemEvidenceHere({ budgetAtFloor: budgetEvidence?.atFloor }) });
    let roster = rosterNow();
    // Resolve time-stretch self-test lazily in the background; it is only needed at transitions.
    void engine.stretchEvidence().then((found) => { stretch = found; roster = rosterNow(); }, () => undefined);
    const seam = seams ? provider.makeWorkerSeamProvider({
      ...seams,
      calibration: seams.workerCalibration,
      deviceId: seams.deviceId,
      patient: seamLeadOn,
      abilities: () => {
        roster = rosterNow();
        return provider.abilitiesFrom((feature) => roster.get(feature));
      },
      sourceSafe: (source) => provider.abilityOf((feature) => roster.get(feature), `seam_source_${source}`),
      onBudgetState: (state) => {
        if (budgetEvidence) {
          budgetEvidence = {
            ...budgetEvidence,
            atFloor: !state.supported,
            deadlineMisses: state.deadlineMisses,
          };
          roster = rosterNow();
        }
      },
    }) : undefined;
    // queueLength lets an unavailable track skip with a notice instead of ending the set (ADR-0458)
    // cloud.seam_lead (ADR-0479 phase 1): plan each transition as its song starts, and play every
    // song at one level; both read the flag as they run, so a change needs no new speaker
    const speaker = engine.createSpeaker({
      audio: opened, probe, resolve, queueLength, seam, decoded,
      planAhead: seamLeadOn,
      edits: seams?.edits,
      // devices.background_play: keep time on the audio clock too, read as it runs
      background: backgroundPlayOn,
      level: (buffer) => (seamLeadOn() ? songLevels().of(buffer) : Promise.resolve(1)),
    });
    void speaker.limiter().then((installed) => { limiter = installed; roster = rosterNow(); }, () => undefined);
    return { speaker, refusal: probe.ok ? null : probe.reason };
  } catch (problem) {
    engine.dispose();
    return { speaker: null, refusal: `SelectaDJ could not prepare browser audio: ${(problem as Error)?.message || 'unknown reason'}.` };
  }
};
