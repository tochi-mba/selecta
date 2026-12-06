# Rendering and auditing a transition on the device

ADR-0479, phase 5. The browser renders a `TransitionScript` (docs/engineering/transition-script-json.md)
offline into a short clip, measures it with the Desktop's audit and follows the Desktop's repair
rule, instead of improvising the transition live with Web Audio. This page is the recipe both
sides follow and the record of how closely they agree. Playback uses it through the device studio
(docs/engineering/device-studio-playback.md).

- Python: `render/engine.py` (`render`, `in_context`), `render/dsp.py`, `render/script.py`,
  `audit/checks.py` (`audit`, `audit_facts`), `planner_core/repair.py`.
- Browser: `web/src/dsp/render/`, run by `web/src/dsp/workers/renderWorker.ts`, behind the
  Cloud flag `cloud.device_render` (off).
- Fixtures: `tools/device_render_golden.py` writes `web/src/dsp/golden/device-render/`.
- Libraries the recipe was read from: numpy 2.5.4, scipy 1.18.1, python-soxr 1.1.0, librosa
  1.0.0, pedalboard 0.9.26 (Rubber Band).

## Signal

44,100 Hz (`config.SAMPLE_RATE`), stereo. Python holds `(samples, 2)` float32; the port holds one
`Float32Array` per channel. A float32 operation in numpy rounds every step to float32 and the
port does the same with `Math.fround`, including numpy's weak scalars (a Python float meeting a
float32 array is first rounded to float32, also in comparisons). numpy's float32 sums are
pairwise (blocks of 128 with eight accumulators, halved recursively above that); a sum along
axis 0 is sequential. The port's `npy.ts` reproduces both.

## render(), stage by stage

| Stage | Python | Notes |
|---|---|---|
| Length | `count = int(round(duration * 44100))` | Python's round, half to even |
| Curve | `np.interp(arange(count) / 44100, times, values)` to float32 | Points sorted by time; numpy's interp rules (left value before the first point, right after the last, a point hit exactly returns its own value) |
| Heard warp | `warp.trimmed(render_from or first output, render_until or last output)` | Only when either is set |
| Identity read | `is_identity`: every slope within 2e-4 of 1 | Copy `round((source[0] - window_origin) * 44100)` onwards to `round(output[0] * 44100)`, for `min(count - start, available, round(span * 44100))` samples |
| Stretched read | `dsp.stretch_to_warp` | Below |
| Pocket nudge | `_pocket_lag` on placed A and B (before any moves) | Below |
| Low duck | `_low_ends` on placed A and nudged B, when A has a `low_duck` | Below |
| Moves | `_apply_moves` per part | Below |
| Sum | `dry_a + dry_b + tails_a + tails_b`, then each extra's `dry + tails` in order | float32, left to right |
| Sides for the audit | A's and B's dry signals; with `meta.stem_lanes`, each extra's dry joins B if `follows_b`, else A | |
| Limit | `limit_span.limit(script, mixed)`: `dsp.limit` with the script's span and a 1,323-sample edge | Below |

**Stretch (`stretch_to_warp`).** The segment is the source from `round((source[0] - 0.5 -
window_origin) * 44100)` (at least 0) to `round((source[-1] + 0.5 - window_origin) * 44100)`.
Each input sample's ratio is the slope of the warp piece its song time falls in
(`searchsorted(side="right") - 1`, clipped). pedalboard `time_stretch(high_quality=True,
transient_mode="crisp")` plays it with that ratio per sample (a ratio above 1 is faster). Then
`output_position = [0, cumsum(1 / ratio / 44100)]`; `head` is that at the warp's first source
time; the expected onset envelope is the segment's `transient_envelope` moved to where each frame
should land (`np.maximum.at`); `correct_drift` slides 2 s windows of the stretched envelope
against it every 0.5 s within 90 ms, a median of 3 or 5 smooths the lags, and `fine_warp` (16-tap
Kaiser 8.6 sinc, 256 phases, float32) removes the drift. The clip is `[head, head + count)`.

**Moves (`_apply_moves`).** `signal = placed * float32(10 ** (gain_db / 20))`. If any band curve
is not constantly 1: `split_bands` (low = zero-phase lowpass at 200 Hz; high = input minus the
zero-phase lowpass at 2,500 Hz; mid = input - low - high, float32) and `low*l + mid*m + high*h`.
Then `highpass` and `lowpass` sweeps, then the sends, and last the fader: `dry = signal * gain`.

**Zero-phase filters.** `butter(2, fc, fs=44100, output="sos")` run by `sosfiltfilt`: odd
extension of 9 samples (computed in float32 from the float32 input), steady-state initial
conditions `sosfilt_zi` scaled by the first sample, direct form II transposed in float64 forwards
and backwards, then float32. The port designs the section by the bilinear transform in closed
form (`tan(pi fc / fs)`), within 3e-16 relative of scipy's coefficients; on noise its filtered
float32 output matched scipy in every sample. The highpass is `input - lowpass`, so a band split
with neutral gains returns the input exactly.

**Sweeps (`sweep_filter`).** A bank of fixed filters at `geomspace(max(low, 10), min(high,
19845), n)`, `n = max(2, ceil(log2(high / max(low, 1)) * 3) + 1)` (log2 of at least 1.01); each
sample crossfades the two members around `interp(log(max(cutoff, 1)), log(centres),
arange(n))`, the log taken in float32. Python stacks every member in memory; the port runs one
member at a time and adds each where it is used, which gives the same float32 sums.

**Echo (`echo_tail`).** Repeats every `round(delay * 44100)` samples while the gain (starting at
`wet`, times `feedback` each time) is above 0.01; each repeat is the previous one through the
damping lowpass; the sum is high-passed at `return_highpass_hz`. No randomness.

**Wash (`reverb_tail`).** `room_response(decay, damping, seed=11)`: `int(decay * 1.5 * 44100)`
samples of `default_rng(11).standard_normal((n, 2))` as float32, split at 700 Hz, the low part
decaying to -60 dB at `decay`, the high part at `decay * max(1 - damping, 0.1)`, a 12 ms fade-in,
each channel normalised to unit energy, 15 ms of silence in front. `fftconvolve(send, response)`
(float32 FFTs), cut to the clip, times `wet`, high-passed. The port reproduces numpy's generator
exactly (SeedSequence, PCG64, the 256-layer ziggurat with numpy's own tables; checked equal for
the first two million draws) and convolves with a float64 FFT.

**Pocket nudge (`_pocket_lag`, `_slide`).** Only when `expects_beats_aligned`, the overlap lasts
4 s or more and 1 s or more follows it. Over the overlap of placed A and B (channel means),
`onset_offset`: the transient envelope (128-sample frames of the summed absolute first
difference, `log1p(200 x)`, positive rise) of the full band plus that of the 250 Hz zero-phase
lowpass, each over its maximum; correlation at lags within 20 ms (6 frames), or 45 ms (15 frames)
with `render.pocket_reach` on (engine.ts `pocketLag`'s reach; the page sends it to the worker and a
clip made with it is named `web-render-1+pocket-reach-45ms`; T-20261204-d98f); no answer at an edge,
a non-positive peak, or a peak under 1.25 times the median score; parabolic refinement. Lags under
1 ms are dropped. B (and every extra with `follows_b`) is then read at `n + lag * 44100 * taper`
by `fine_warp`, the taper falling from 1 at the overlap's end to 0 at the clip's last sample.

**Low duck (`render/duck.py`, `duck.ts`; flag `render.low_duck`).** Only A ducks, under B's
kicks; a duck on B or an extra is refused. First, over the duck's window (at least 4 s of it,
centred), `onset_offset` of placed A and nudged B with a 45 ms reach: within 2 ms the duck plays.
Otherwise, when the duck names a `swap` (seconds of song B, through B's warp, minus the nudge), A's
low gain is A's low curve at `start` until 8 ms before `swap - lead`, falling linearly to 0
there, and B's the mirror, rising to B's low curve at `end`, for the samples from `ceil(start *
44100)` to `floor(end * 44100)`; with no `swap` nothing changes. When it plays: each hit (seconds
of song B, through B's warp, minus the nudge) snaps to the sample within 662 of
`round(hit * 44100)` where the 200 Hz zero-phase lowpass of B's mono (`int(start * 44100) - 1102`
to `int(end * 44100) + 1102`) rises most, `(E[n+220] - E[n]) - (E[n] - E[n-220])` over the float64
running sum `E` of its squares (first maximum; none above 0 keeps the hit). A's low gain from
`int(start * 44100)` to `int(end * 44100)` inclusive is its curve times `10 ** (-depth * w * d /
20)` (float64, then float32), `depth` clipped to 0..6 dB, `w` the window
`clip(min((t - start) / ramp, (end - t) / ramp), 0, 1)` with `ramp` at most half the window, `d`
the largest over hits of 0 until `hit - lead - 0.003`, rising linearly to 1 at `hit - lead`, 1
until `hit + hold`, falling linearly to 0 at `hit + hold + release`. The low gains stand in for
the low curves in `_apply_moves`, which splits the bands whenever one is given.

**Limit (`dsp.limit`).** True peak per sample from `soxr.resample(x, 44100, 176400, "HQ")`, the
largest of each four, at least the sample peak; `needed = min(1, 10^(-1.1/20) / peak)`; nothing
changes if every value is 1. Else a minimum over 3,529 samples (80 ms, odd), a moving average of
the same width (scipy's running double sum, `mode="nearest"`), the smaller of that and `needed`.
The port's renderer keeps the envelope (`limitMeasured`): where the gain left every sample a
true-peak base reads untouched the clip's envelope is the input's, the rest is measured again, and
the clip's true peak goes to the audit with the render (`Rendered.truePeakDb`), so the clip is not
measured twice (engine audit D10).

A clip is limited only where it mixes (audit C12; `render/limit_span.py`, `limitSpan.ts`). Songs
play at a -1 dBFS sample peak, and their true peaks can sit over -1.1 dBTP, so limiting a whole
clip turned the native song down at each end and the level stepped at the joins. The span is read
from the script alone: the overlap; where two parts' heard warps meet; where a part is changed (a
gain, low, mid or high curve away from 1, a filter, a key move, a duck, any extra layer, the vinyl
brake); and from an echo or wash send's first point to where its tail dies (the echo's repeats
above 1% times its delay; 1.5 times the wash's decay plus 15 ms); widened by 50 ms each side and
rounded half to even into samples. Measured on the rendered tails (T-20261204-2b28), an echo's span
ends 47 to 49 ms past the last sample within 100 dB of its peak, so the count is the tail itself
and the pad covers the filters' ringing; a wash's ends about 0.1 s past it. `needed` is 1 outside the span; after the filters the gain is
exactly 1 from one window (3,529 samples) beyond the span, and `1 - (1 - gain) * ease` near the
ends, where `ease = clip(min(i - 1323, n - 1 - 1323 - i) / 3529, 0, 1)` in float64, rounded to
float32 (kept as it is where `ease` is 1), so the first and last 1,323 samples are the songs.

**in_context.** Native A from `a_source_start - before` to 30 ms past the clip's start, times A's
gain; the clip; native B from 30 ms before `b_source_end` for `after` seconds, times B's gain.
Each join is a 1,323-sample linear crossfade (`linspace(0, 1, 1323)` float32), then `limit`
over the whole. With `render.limit_span_everywhere` on (off until the owner has listened,
T-20261204-49de) nothing is limited again (`inContext(..., { asPlayed: true })`): the clip was
limited where it mixes and the songs play as they are, as the player joins them. Measured on the
golden songs at their own level the whole limit moved them by under 0.01 dB; a song playing 5 dB
hot it turned down by up to 4.1 dB in the preview, where the mix plays it as it is.

## audit(), check by check

Every value is rounded as Python rounds it (`round(x, n)`, half to even on the exact double).

| Check | Measures | Pass | Fix |
|---|---|---|---|
| beat alignment | Only with `expects_beats_aligned`. Beats every `meta.period` across the overlap (numpy arange) where both fader gains are at least 0.2: the strongest envelope frame within 45 ms in A's and B's dry signals before their sweep filters (`Rendered.a_beats`: a filter moves no beat but takes a side's attacks away, so a filter sweep at one tempo read 15.2 ms on its filtered sides and 0 on these; T-20261204-8246), each above its 92nd percentile (float32); the 75th percentile of the absolute differences, ms, 1 place | at most `meta.beat_limit_ms` or 20; fewer than 4 beats passes as 0 with no fix | change_recipe |
| vocal overlap | Skipped for an overlap under 0.5 s or `meta.wordplay`. Every 50 ms of the overlap, both sides singing (given spans, or lyric lines) and at least 0.25 on `meta.vocal_gains` or the fader; seconds, 2 places. With no spans and no lyrics: value 0, passes only if the overlap is 8 s or less | at most 2 s | shorten |
| phrase integrity | A cut mid-line (0.2 s margins) where A's voice is up, or B entering mid-line; 0 or 1 | 0 | move_cue |
| quiet time | 50 ms frames of the mix's mono RMS under 0.22 of the mean, from 2 s before to 2 s after the overlap; seconds, 2 places | at most 1.2 s plus `quiet_allowed` | close_gap |
| entry level | RMS of 3 s after the overlap over 3 s before it (before `meta.drop_lift.kill` when that is earlier: a drop lift's kill is on purpose; before `meta.entry_from`, where a filter drop, drop swap or loop roll starts to thin A, with `audit.entry_before_shaping`, and then at least 0.4 s of A), dB, 2 places; under 1 s of either passes as 0 with no fix | at most 2.5 dB | move_cue |
| level fall | 3 s before the overlap against 1 to 8 s after it, dB; skipped if too short | at most 3.5 dB | move_cue |
| low end clash | Overlaps of 1 s or more: 100 ms frames of each dry side's 200 Hz lowpass, share where both exceed 0.3 of the loudest, 3 places | at most 0.15 | change_recipe |
| harmony | Overlaps of 4 s and `meta.bars` 4 or more: chroma of each dry side (mono, resampled to 22,050 Hz, 4096-point frames every 2048, tuning estimated, no normalisation), roughness together over the mean of each alone, 3 places | at most 0.16, or 0.24 under 8 bars | shorten |
| true peak | `soxr` 4 times over, dBTP, 2 places, read only where the limiter governs: the span less 1,323 + 3,529 samples at each end of the clip (`limit_span.governed`) | at most -0.9 (limit -1.0 plus 0.1) | change_recipe |
| stretch | Largest warp slope away from 1 of A and B, percent, 2 places | at most 8 | change_recipe |

`audit_facts` keeps whether all passed and each failure's name, value, limit and fix.
Vocal spans: a script from JSON has no lyrics, so the browser passes the spans its studio
sensed, or none; with none it takes the careful path (the Desktop's audit does too when it has no
file to listen to). The audit's harmony check reuses the analysis port's chroma pieces
(`analysis/chroma.ts`) with this frame size.

## soxr

soxr has no browser port. The browser uses its analysis resampler (`analysis/resample.ts`, a
Kaiser-windowed sinc, 28 zero crossings) for the limiter's and the audit's true peak and the
harmony check's 22,050 Hz signal. The fixtures therefore run every Python function twice: once
with `soxr.resample` replaced by that resampler written in numpy (the port must match this one
closely), and once as the Desktop runs. Measured, Desktop against that reference: the clip moves
by up to 0.0105 where the limiter acts, the true peak check by up to 0.05 dB, loudness by
0.0018 LU; every other check value is identical and no verdict changes.

## Measured agreement

Twenty-four scripts (`manifest.json`). The first eleven, measured below: family **a** stretches
nothing (bass-swap blend, the same with B's grid 9 ms early so the nudge acts and a gain that
drives the limiter, filter sweep, cut on one, echo out, delay throw, reverb wash, a stem seam with
six lanes); family **b** stretches (blend to 126 BPM, filter sweep to 128, tempo ramp to 132).
Later cases add the mashup, acapella out, the low duck and its swap, the kill slam lift, the tone
match, the turntable moves and their variations (family a), the key move and a 32-bar blend to
126 BPM that stretches 68.6 s of B (`long-blend-126`, family b; T-20261204-c3e4), which WSOLA
refuses (its minute cap) and Signalsmith renders. Regenerated on 2026-12-06 after the one level
rule (T-20261204-a652: each song's gain is now `min(-14 - LUFS, -1 - peak)`, so entry level
passes on the blends and cuts that failed it) and the audit's beats timed before a side's sweep
filter (T-20261204-8246: filter-sweep-8's beat alignment 15.2 to 0 ms, sweep-128's 37.7 to 14.5
ms). The numbers below are from the first eleven before then. Against the `port` reference:

| Stage or check | a: largest difference | a: asserted | b: largest difference | b: asserted |
|---|---|---|---|---|
| Placed, moved, sent and summed signals | 6.3e-8 (most stages 0, bit-equal) | 1e-6 | not comparable | none |
| Pocket nudge | 6.5e-7 samples | 1e-3 samples | port nudged 6.3 and -4.8 ms where Python did not | none |
| Clip after the limiter; `in_context` | 1.2e-7; 0 | 1e-6 | 1.3 (different audio) | none |
| Every audit check's value | 0 (identical) | 1% of the limit's scale | beat alignment 5.0 ms, entry level 0.32 dB, level fall 0.27 dB, quiet time 0.05 s, harmony 0.003, true peak 0.39 dB, stretch 0 | none |
| Verdict and fix of each check | all equal | equal | all 30 equal | equal unless Python is within 10% of the limit (listed: ramp-132 beat alignment, 20.3 against 20), or known apart (sweep-128 beat alignment: WSOLA 21.8 ms where Rubber Band reads 14.5 and Signalsmith 2.9; T-20261126-afe7) |
| Loudness (playback meter); true peak | 0.0000 LU; 0.0000 dB | 0.05 LU; 0.05 dB | 0.194 LU; 0.39 dB | 0.5 LU; none |
| Onsets | every one at 0 ms | every one at 0 ms | 77 to 94% within 10 ms, median 0 to 2.9 ms, worst 44 ms | at least 70% within 10 ms, median at most 5 ms |
| Repair rule (38 cases); script JSON | exact | exact | | |

The brief's 10 ms for every stretched onset is not met by WSOLA; the tests assert what was
measured. The generator for the wash matches numpy for the first million normals except one last
bit (draw 773,935, in the ziggurat's tail, from `Math.log1p`); the reverb uses at most 291,060.

**What the browser's clips can be claimed to equal.** A script whose warps all play at real
speed renders to the Desktop's samples within float32 rounding (1.2e-7 here) with the browser's
resampler standing in for soxr, and to the Desktop as it runs within the limiter's 0.0105, with
the same audit. A stretched script does not: its clip is WSOLA's, not Rubber Band's, and carries
the id `web-render-1+wsola-stretch-v1`. On these three its verdicts matched; its numbers did not.
It is never to be presented as the Desktop engine's render.

**Signalsmith Stretch for warps (`render.device_stretch`, off by default; engine audit D16).**
With the flag named on, the render worker stretches warps with Signalsmith Stretch 1.3.2, the
phase vocoder already vendored for the key move (`render/warpSignalsmith.ts`): each block of input
goes in with the output its warp piece's rate asks for, read where the stretcher is hearing
(`inputLatency` behind the input), so the stretched part is exactly as long as the warp says, and
`stretch_to_warp` removes what drift is left as for any stretcher. A module that cannot load falls
back to WSOLA. Its clips carry `web-render-1+signalsmith-stretch-1.3.2-warp-v1` and are kept on the
device under that id only. On the three family-b fixtures (`deviceStretch.golden.test.ts`), the
share of Rubber Band's onsets with one of its own within 10 ms was 0.974, 1.000 and 0.987 (WSOLA:
0.935, 0.769, 0.923), the median distance 0 ms on all three (WSOLA: 0, 2.9, 2.9 ms), loudness
within 0.2 LU, and every audit verdict away from its limit matched. After the 2026-12-06
regeneration it read 0.981, 0.974 and 0.963 (WSOLA: 0.935, 0.905, 0.888), 0.993 on the key move,
and 0.986 with median 0 ms and loudness within 0.1 LU on `long-blend-126`, which WSOLA refuses.
The check also runs on
fixtures made fresh outside the repository:
`python tools/device_render_golden.py --out <folder>`, then
`SELECTA_STRETCH_GOLDEN_DIR=<folder> npx vitest run src/dsp/render/deviceStretch.golden.test.ts`.
The owner's listening pass and a timing on a phone are listed under Still to do.

## Implementation ids, memory and time

- `web-render-1` (`render/ids.ts`): render, in_context, audit and the repair rule; every result
  names it with its stretcher: `web-render-1+wsola-stretch-v1`, or
  `web-render-1+signalsmith-stretch-1.3.2-warp-v1` with `render.device_stretch`.
- The worker (`workers/renderWorker.ts`, a sibling of the analysis worker so a skipped song can
  end it without ending a whole-song measurement) receives only the windows the script reads
  (`engine.neededWindows`, one per source: two for a recipe's blend, seven for the stem seam
  fixture), transferred, and moves the clip back. While rendering it also holds about ten
  clip-sized stereo float32 buffers at the busiest moment (counted from the code, not measured;
  a 30 s clip is 10.6 MB), the wash's FFT arrays (up to about 24 MB) and the room noise (1.2 MB for
  a 2.2 s room, kept). `SeamRenderer` abandons a render by ending the worker.
- Time under node 24 on the development laptop (Intel, 8 threads, one used): render 0.8 to 8.4 s
  for clips of 12 to 37 s (3.6 to 15 times faster than real time; the filter sweep's bank is the
  slow stage), audit 0.5 to 2.3 s. Not measured in a browser or on a tablet.

## Still to do

A better stretcher than WSOLA (to-do T-20261126-afe7: Signalsmith Stretch is built behind
`render.device_stretch` and measured above; it waits for the owner's listening pass before its
default changes), a faster sweep (T-20261126-1ed4), and timings on a tablet and a phone
(T-20261126-d1a3). Playback, render-ahead and the repair loop are
in docs/engineering/device-studio-playback.md.
