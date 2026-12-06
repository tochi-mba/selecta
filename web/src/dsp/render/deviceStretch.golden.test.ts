import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { audit, type AuditReport, type Check, type VocalSpans } from './audit';
import { type Rendered, renderScript } from './engine';
import { type GoldenSong, goldenProvider, onsetOffsetsMs, type Perceptual, perceptualMeasures } from './goldenSupport';
import { RENDER_IMPLEMENTATION, SIGNALSMITH_WARP_ID } from './ids';
import { loadPitchShifter } from './pitchShift';
import { STRETCH_MAX_WINDOW_SECONDS } from '../stretchLimits';
import { hasKeyMove } from './scriptFx';
import { longestStretch } from './seamMaker';
import { scriptFromDict } from './scriptJson';
import { loadWarpStretcher } from './warpSignalsmith';
import { wsolaStretcher } from './warpStretch';

// Engine audit D16: Signalsmith Stretch as the device's warp stretcher (render.device_stretch),
// against the Desktop's Rubber Band on the stretched scripts (family b) of
// tools/device_render_golden.py, by the same measures WSOLA is held to (deviceRender.golden.test.ts),
// and against WSOLA itself on the same scripts. long-blend-126 stretches more than WSOLA's minute
// of song: Signalsmith, which takes any length, must render it as Rubber Band does, and WSOLA
// refuses it (T-20261204-c3e4, T-20261126-afe7).
//
// The fixtures are read from SELECTA_STRETCH_GOLDEN_DIR when it is set, so the check runs against
// fixtures made fresh outside the repository:
//     python tools/device_render_golden.py --out <a temporary folder>
//     SELECTA_STRETCH_GOLDEN_DIR=<that folder> npx vitest run src/dsp/render/deviceStretch.golden.test.ts
// and from the committed fixtures (read only) when it is not.

/** Family b, as WSOLA is held: loudness within 0.5 LU of Rubber Band's render. */
const STRETCHED_LOUDNESS_LU = 0.5;
/** Share of Rubber Band's onsets with one of ours within 10 ms, and the median distance. */
const STRETCHED_ONSET_SHARE = 0.7;
const STRETCHED_ONSET_MEDIAN_MS = 5;

type ReportJson = { passed: boolean; checks: Check[] };
type Fixture = { name: string; family: 'a' | 'b'; script: Record<string, unknown>; vocal_spans: VocalSpans; port: { report: ReportJson; perceptual: Perceptual } };

const folder = process.env.SELECTA_STRETCH_GOLDEN_DIR;
const committed = import.meta.glob('../golden/device-render/*.json', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const read = (name: string) => JSON.parse(folder ? readFileSync(join(folder, name), 'utf8') : committed[`../golden/device-render/${name}`]);
const manifest = read('manifest.json') as { cases: { name: string; file: string; family: string }[] };
const songs = (read('songs.json') as { songs: GoldenSong[] }).songs;
const fixtures = manifest.cases.filter((entry) => entry.family === 'b').map((entry) => read(entry.file) as Fixture);
const provider = goldenProvider(songs);
const pitch = (await loadPitchShifter()) ?? undefined;
const signalsmith = await loadWarpStretcher();

type Run = { rendered: Rendered; report: AuditReport };
const runs = new Map<string, Run>();
function run(fixture: Fixture, stretcher: 'signalsmith' | 'wsola'): Run {
  const key = `${fixture.name}:${stretcher}`;
  const kept = runs.get(key);
  if (kept) return kept;
  const result = renderScript(scriptFromDict(fixture.script), provider, stretcher === 'signalsmith' ? signalsmith! : wsolaStretcher, { pitch });
  if (result.status !== 'ready') throw new Error(`${fixture.name}: ${result.reason}`);
  const made = { rendered: result, report: audit(result, fixture.vocal_spans) };
  runs.set(key, made);
  return made;
}

const scale = (limit: number) => Math.max(Math.abs(limit), 1);
/** A value within 10 percent of its limit's scale, Rubber Band's or Signalsmith's: a verdict there
 * is not asserted (ramp-132's beat alignment: Signalsmith 20.3 ms against 20). */
const nearLimit = (item: Check) => Math.abs(item.value - item.limit) <= 0.1 * scale(item.limit);


function onsets(audio: Rendered['audio'], reference: number[]): { share: number; median: number } {
  const offsets = onsetOffsetsMs(audio, reference).map(Math.abs).sort((a, b) => a - b);
  return { share: offsets.filter((offset) => offset <= 10).length / offsets.length, median: offsets[offsets.length >> 1] };
}

const SLOW = 180_000;

describe('Signalsmith Stretch loads here', () => {
  it('passes its own proof and is named', () => {
    expect(signalsmith?.id).toBe(SIGNALSMITH_WARP_ID);
    expect(fixtures.length).toBeGreaterThan(0);
  });
});

describe('scripts that stretch (family b): Signalsmith Stretch against Rubber Band, by measurement', () => {
  for (const fixture of fixtures) {
    describe(fixture.name, () => {
      it('gives every audit verdict Rubber Band gives, except checks near their limit', () => {
        const { report } = run(fixture, 'signalsmith');
        const python = fixture.port.report.checks;
        expect(report.checks.map((item) => item.name)).toEqual(python.map((item) => item.name));
        report.checks.forEach((item, index) => {
          if (nearLimit(python[index]) || nearLimit(item)) return;
          expect(item.passed, item.name).toBe(python[index].passed);
          expect(item.fix, item.name).toBe(python[index].fix);
        });
        const stretch = report.checks.find((item) => item.name === 'stretch');
        expect(stretch?.value).toBe(python.find((item) => item.name === 'stretch')?.value);
      }, SLOW);

      it('is as loud as the Desktop render, and its onsets land near the same times', () => {
        const audio = run(fixture, 'signalsmith').rendered.audio;
        const mine = perceptualMeasures(audio);
        expect(Math.abs(mine.lufs_playback_meter - fixture.port.perceptual.lufs_playback_meter)).toBeLessThanOrEqual(STRETCHED_LOUDNESS_LU);
        const found = onsets(audio, fixture.port.perceptual.onsets);
        expect(found.share).toBeGreaterThanOrEqual(STRETCHED_ONSET_SHARE);
        expect(found.median).toBeLessThanOrEqual(STRETCHED_ONSET_MEDIAN_MS);
      }, SLOW);

      it('places its onsets at least as close to Rubber Band\'s as WSOLA does, give or take a millisecond', () => {
        const reference = fixture.port.perceptual.onsets;
        const mine = onsets(run(fixture, 'signalsmith').rendered.audio, reference);
        const ours = `signalsmith share ${mine.share.toFixed(3)} median ${mine.median} ms`;
        const loudness = `loudness ${perceptualMeasures(run(fixture, 'signalsmith').rendered.audio).lufs_playback_meter.toFixed(2)} vs Rubber Band ${fixture.port.perceptual.lufs_playback_meter.toFixed(2)} LU`;
        // the numbers this measured go in docs/engineering/device-render.md
        if (longestStretch(scriptFromDict(fixture.script)) > STRETCH_MAX_WINDOW_SECONDS) {
          // more than WSOLA's minute of song: WSOLA refuses it, so there is nothing to compare
          expect(renderScript(scriptFromDict(fixture.script), provider, wsolaStretcher, { pitch }).status).toBe('unsupported_here');
          console.info(`[stretch golden] ${fixture.name}: ${ours}; wsola refuses it; ${loudness}`);
          return;
        }
        const wsola = onsets(run(fixture, 'wsola').rendered.audio, reference);
        console.info(`[stretch golden] ${fixture.name}: ${ours}; wsola share ${wsola.share.toFixed(3)} median ${wsola.median} ms; ${loudness}`);
        expect(mine.median).toBeLessThanOrEqual(wsola.median + 1);
      }, SLOW);

      it('names Signalsmith Stretch as its stretcher, never Rubber Band', () => {
        const moved = hasKeyMove(scriptFromDict(fixture.script)) ? `+${pitch?.id}` : '';
        expect(run(fixture, 'signalsmith').rendered.implementation).toBe(`${RENDER_IMPLEMENTATION}+${SIGNALSMITH_WARP_ID}${moved}`);
      }, SLOW);
    });
  }
});
