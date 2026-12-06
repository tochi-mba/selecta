"""Measure a rendered transition before anyone hears it.

A live DJ gets one take. Selecta can listen back. The thresholds start from published work and
judgement, and none has been calibrated against ratings yet. That's what the Listening Room is
for. Each failure names the fix most likely to help.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import soxr

from selecta.config import SAMPLE_RATE

# the harmony kernel and limit moved to the planner core, which guesses with them before a render;
# they stay importable from here
from selecta.planner_core.harmony import (  # noqa: F401
    _ROUGHNESS_BY_INTERVAL,
    HARMONY_LIMIT,
    _roughness,
    excess_roughness,
)
from selecta.planner_core.repair import AuditFacts, FailedCheck
from selecta.render import dsp, limit_span
from selecta.render.engine import Rendered
from selecta.render.script import Part, TransitionScript

if TYPE_CHECKING:
    from selecta.config import Settings

VocalSpans = dict[str, list[tuple[float, float]]]
"""Song seconds where each side sings, keyed "a" and "b", as a studio sensed them."""

BEAT_TARGET_MS = 10.0
BEAT_LIMIT_MS = 20.0
MIN_BEATS_MEASURED = 4
MIN_NUDGE_MS = 5.0
MAX_NUDGE_SPREAD_MS = 30.0
VOCAL_OVERLAP_TARGET = 1.0
VOCAL_OVERLAP_LIMIT = 2.0
QUIET_LIMIT_SECONDS = 1.2
MIN_ENERGY_RATIO = 0.22
ENTRY_LEVEL_LIMIT_DB = 2.5
ENTRY_SHAPED_LEAST_SECONDS = 0.4
"""The least of A, read before a shaped exit (`_shaped_from`), the entry level measures: a filter
drop's sweep covers at most 85 percent of its lead, which is at least 3 s, so at least 0.45 s of
A plays plain (more than a beat at any tempo the moves allow)."""
LEVEL_FALL_LIMIT_DB = 3.5
TRUE_PEAK_LIMIT_DB = -1.0
LOW_CLASH_LIMIT = 0.15
STRETCH_TARGET = 0.05
STRETCH_LIMIT = 0.08
# Measured on every seam and kept on its record, but not a check yet: each becomes one only if the
# owner's rated seams show it separates Good from Bad ("Smooth DJ mix transitions": kicks within
# 10 ms, and no more than about 1 LU of level change at the switch).
KICK_BAND_HZ = 150.0
KICK_HOP_SECONDS = 0.001
KICK_MAX_LAG_MS = 80
KICK_MIN_MATCH = 0.3
SWITCH_WINDOW_SECONDS = 3.0


@dataclass
class Check:
    name: str
    passed: bool
    value: float
    limit: float
    unit: str = ""
    fix: str | None = None
    detail: str = ""


@dataclass
class AuditReport:
    checks: list[Check] = field(default_factory=list)
    measures: dict[str, float] = field(default_factory=dict)
    """Numbers measured on the seam that no check judges yet (`kick lag ms`, `switch step lu`):
    kept on the seam's record so ratings can be read against them."""

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if not check.passed]

    def value(self, name: str) -> float | None:
        return next((check.value for check in self.checks if check.name == name), None)


def audit_facts(report: AuditReport) -> AuditFacts:
    """What the planner core's repair rule reads from a report, with no audio attached. It reads
    `passed` and `failures` only, as the loops always have. A check naming no fix has none."""
    return AuditFacts(
        bool(report.passed),
        tuple(
            FailedCheck(check.name, check.value, check.limit, getattr(check, "fix", None))
            for check in report.failures
        ),
    )


def _audible_window(part: Part, count: int, threshold: float = 0.3) -> np.ndarray:
    return part.gain.sample(count, SAMPLE_RATE) >= threshold


def _beat_differences(rendered: Rendered) -> list[float]:
    """How many milliseconds later A's beats land than B's, for each beat clear enough to hear."""
    script = rendered.script
    period = script.meta["period"]
    start, end = script.overlap
    count = rendered.audio.shape[0]
    both = _audible_window(script.a, count, 0.2) & _audible_window(script.b, count, 0.2)
    # timed on each side without its sweep filters, which move no beat but take its attacks away
    side_a = rendered.a_dry if rendered.a_beats is None else rendered.a_beats
    side_b = rendered.b_dry if rendered.b_beats is None else rendered.b_beats
    env_a = dsp.transient_envelope(side_a.mean(axis=1))
    env_b = dsp.transient_envelope(side_b.mean(axis=1))
    hop = 128 / SAMPLE_RATE
    reach = int(0.045 / hop)
    differences = []
    for beat_time in np.arange(start, end, period):
        sample = int(beat_time * SAMPLE_RATE)
        frame = int(beat_time / hop)
        if sample >= count or not both[sample] or frame + reach >= min(env_a.size, env_b.size):
            continue
        lo = max(frame - reach, 0)
        slice_a = env_a[lo : frame + reach + 1]
        slice_b = env_b[lo : frame + reach + 1]
        if slice_a.max() < np.percentile(env_a, 92) or slice_b.max() < np.percentile(env_b, 92):
            continue
        differences.append((int(np.argmax(slice_a)) - int(np.argmax(slice_b))) * hop * 1000.0)
    return differences


def beat_offset(rendered: Rendered) -> float | None:
    """Seconds to delay B by to line the beats up, if they're apart by a steady amount. Beats that
    scatter are a different problem, or the check misreading the drums, and a nudge won't help."""
    differences = _beat_differences(rendered)
    if len(differences) < MIN_BEATS_MEASURED:
        return None
    low, middle, high = np.percentile(differences, [25, 50, 75])
    if abs(middle) < MIN_NUDGE_MS or high - low > MAX_NUDGE_SPREAD_MS:
        return None
    return float(middle) / 1000.0


def _beat_alignment(rendered: Rendered) -> Check | None:
    script = rendered.script
    if not script.expects_beats_aligned:
        return None
    differences = _beat_differences(rendered)
    if len(differences) < MIN_BEATS_MEASURED:
        return Check(
            "beat alignment",
            True,
            0.0,
            BEAT_LIMIT_MS,
            "ms",
            detail="too few clean beats to measure",
        )
    value = float(np.percentile(np.abs(differences), 75))
    limit = script.meta.get("beat_limit_ms", BEAT_LIMIT_MS)
    return Check(
        "beat alignment",
        value <= limit,
        round(value, 1),
        limit,
        "ms",
        fix="change_recipe",
        detail=f"{len(differences)} beats measured",
    )


def _vocal_overlap(
    script: TransitionScript,
    count: int,
    vocal_spans: VocalSpans | None = None,
    settings: Settings | None = None,
) -> Check | None:
    a, b = script.a.song, script.b.song
    if script.overlap[1] - script.overlap[0] < 0.5 or script.meta.get("wordplay"):
        return None
    time_step = 0.05
    times = np.arange(script.overlap[0], script.overlap[1], time_step)
    vocal_gains = script.meta.get("vocal_gains", {})
    if vocal_spans is not None:
        sensed = _given_spans(script, vocal_spans)
    elif not (a.vocals_known and b.vocals_known):
        sensed = _sensed_spans(script, settings)
    else:
        sensed = {}
    if not (a.vocals_known and b.vocals_known) and not sensed:
        overlap_s = script.overlap[1] - script.overlap[0]
        # Allow standard 8-16 bar beatmatched blends from A's late section/outro into B's intro
        # when Cloud or Device lacks synced lyrics, while keeping mid-song overlaps <= 8s.
        a_exit = float(script.a.warp.source_at(script.overlap[1]))
        b_entry = float(script.b.warp.source[0])
        a_duration = float(getattr(a, "duration", 0.0) or script.meta.get("a_duration", 0.0))
        late_exit = (a_duration > 0 and a_exit >= a_duration * 0.60) or bool(
            script.meta.get("safe_outro_intro")
        )
        early_entry = b_entry <= 40.0
        safe_limit = 36.0 if (late_exit and early_entry) else 8.0
        return Check(
            "vocal overlap",
            overlap_s <= safe_limit,
            0.0,
            VOCAL_OVERLAP_LIMIT,
            "s",
            fix="shorten",
            detail="vocals unknown for one song, so a long overlap isn't safe",
        )

    def singing(part: Part, side: str) -> np.ndarray:
        source = np.asarray(part.warp.source_at(times))
        gain = vocal_gains.get(side, part.gain)
        audible = np.interp(times, gain.times, gain.values) >= 0.25
        mask = np.zeros(times.size, dtype=bool)
        spans = (
            sensed.get(side)
            if side in sensed
            else [(line.start, line.end) for line in part.song.lines]
        )
        for start, end in spans or []:
            mask |= (source >= start) & (source <= end)
        return mask & audible

    seconds = float((singing(script.a, "a") & singing(script.b, "b")).sum() * time_step)
    return Check(
        "vocal overlap",
        seconds <= VOCAL_OVERLAP_LIMIT,
        round(seconds, 2),
        VOCAL_OVERLAP_LIMIT,
        "s",
        fix="shorten",
        detail="measured from the separated voice" if sensed else "",
    )


def _given_spans(script: TransitionScript, vocal_spans: VocalSpans) -> VocalSpans:
    """Spans a studio passed in. Each named side uses them; a side left out keeps its lyrics.
    A side with neither leaves nothing, which sends the caller down the old careful path."""
    found = {side: list(spans) for side, spans in vocal_spans.items() if side in ("a", "b")}
    for side, part in (("a", script.a), ("b", script.b)):
        if side not in found and not part.song.vocals_known:
            return {}
    return found


def _sensed_spans(script: TransitionScript, settings: Settings | None = None) -> VocalSpans:
    """Singing measured from the voice stem, for each side whose lyrics don't say. Empty when the
    build can't hear voices, which sends the caller down the old careful path."""
    from selecta.analysis.vocal_sense import sense_on, singing_spans
    from selecta.config import Settings, default_home

    if not sense_on():
        return {}
    found: VocalSpans = {}
    settings = settings or Settings(home=default_home())
    for side, part in (("a", script.a), ("b", script.b)):
        if part.song.vocals_known:
            continue
        if not part.song.path:
            # a script from JSON has no file here to listen to; its studio passes spans in
            return {}
        source = np.asarray(part.warp.source)
        start, end = float(source.min()), float(source.max())
        spans = singing_spans(settings, Path(part.song.path), start, end - start)
        if spans is None:
            return {}
        found[side] = spans
    return found


def _phrase_integrity(script: TransitionScript) -> Check:
    a, b = script.a.song, script.b.song
    exit_source = float(script.a.warp.source_at(script.overlap[1]))
    if script.overlap[1] - script.overlap[0] < 1.5 and "cut" in script.meta:
        exit_source = float(script.a.warp.source_at(script.meta["cut"]))
    if script.meta.get("wordplay"):
        return Check("phrase integrity", True, 0.0, 0.0, "", detail="cut on aligned words")
    vocal_gains = script.meta.get("vocal_gains", {})

    def gain_at(side: str, part: Part, time: float) -> float:
        gain = vocal_gains.get(side)
        if gain is None:
            return 1.0
        return float(np.interp(time, gain.times, gain.values))

    a_midline = (
        gain_at("a", script.a, script.overlap[1]) >= 0.25
        and a.vocals_known
        and any(line.start + 0.2 < exit_source < line.end - 0.2 for line in a.lines)
    )
    entry_source = float(script.b.warp.source[0])
    b_midline = (
        gain_at("b", script.b, script.overlap[0]) >= 0.25
        and b.vocals_known
        and any(line.start + 0.2 < entry_source < line.end - 0.2 for line in b.lines)
    )
    return Check(
        "phrase integrity",
        not (a_midline or b_midline),
        float(a_midline or b_midline),
        0.0,
        "",
        fix="move_cue",
        detail=("A cut mid-line. " if a_midline else "")
        + ("B starts mid-line." if b_midline else ""),
    )


def _seam_energy(rendered: Rendered) -> list[Check]:
    mono = rendered.audio.mean(axis=1)
    frame = int(0.05 * SAMPLE_RATE)
    usable = mono.size - mono.size % frame
    rms = np.sqrt(np.mean(mono[:usable].reshape(-1, frame) ** 2, axis=1))
    mean = float(np.mean(rms)) or 1e-9
    ratio = rms / mean
    start, end = rendered.script.overlap
    margin = 2.0
    lo = max(int((start - margin) / 0.05), 0)
    hi = min(int((end + margin) / 0.05) + 1, ratio.size)
    zone = ratio[lo:hi]
    quiet = float((zone < MIN_ENERGY_RATIO).sum() * 0.05)
    allowed = QUIET_LIMIT_SECONDS + rendered.script.quiet_allowed
    return [
        Check("quiet time", quiet <= allowed, round(quiet, 2), allowed, "s", fix="close_gap"),
    ]


def _killed_from(script: TransitionScript) -> float:
    """Where a drop lift's kill begins (`planner_core.drop_lift`, `meta["drop_lift"]["kill"]`), or
    infinity. The bass goes there on purpose, so A's level is read before it."""
    lift = script.meta.get("drop_lift")
    kill = lift.get("kill") if isinstance(lift, dict) else None
    if isinstance(kill, (int, float)) and not isinstance(kill, bool):
        return float(kill)
    return float("inf")


def _shaped_from(script: TransitionScript) -> float:
    """Where A's exit shaping begins (`meta["entry_from"]`, written by the finishing pass with
    `audit.entry_before_shaping` on: a filter drop's sweep, a drop swap's breath, a loop roll's
    roll), or infinity. A is thinned there on purpose for B to slam in, so its level is read
    before it, as before a drop lift's kill."""
    at = script.meta.get("entry_from")
    if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at):
        return float(at)
    return float("inf")


def _entry_level(rendered: Rendered) -> Check:
    script = rendered.script
    start, end = script.overlap
    window = int(3.0 * SAMPLE_RATE)
    shaped = _shaped_from(script)
    a_end = int(min(start, _killed_from(script), shaped) * SAMPLE_RATE)
    b_begin = int(end * SAMPLE_RATE)
    before = rendered.audio[max(0, a_end - window) : a_end]
    after = rendered.audio[b_begin : b_begin + window]
    # a shaped exit keeps only 15 percent of its lead plain: read what there is of it
    least = int(ENTRY_SHAPED_LEAST_SECONDS * SAMPLE_RATE) if shaped < start else SAMPLE_RATE
    if before.shape[0] < least or after.shape[0] < SAMPLE_RATE:
        return Check("entry level", True, 0.0, ENTRY_LEVEL_LIMIT_DB, "dB", detail="too short")
    level = lambda x: 20.0 * np.log10(max(float(np.sqrt(np.mean(x**2))), 1e-6))  # noqa: E731
    jump = float(level(after) - level(before))
    return Check(
        "entry level",
        jump <= ENTRY_LEVEL_LIMIT_DB,
        round(jump, 2),
        ENTRY_LEVEL_LIMIT_DB,
        "dB",
        fix="move_cue",
    )


def _level_fall(rendered: Rendered) -> Check | None:
    """Whether the set sags after the seam and stays down.

    The first reel's seams that fell 6 to 9 dB were all disliked. A's echo or reverb tail can hide
    that for the first moment, so this measures from a second past the overlap.
    """
    script = rendered.script
    start, end = script.overlap
    before = rendered.audio[max(0, int((start - 3.0) * SAMPLE_RATE)) : int(start * SAMPLE_RATE)]
    after = rendered.audio[int((end + 1.0) * SAMPLE_RATE) : int((end + 8.0) * SAMPLE_RATE)]
    if before.shape[0] < SAMPLE_RATE or after.shape[0] < 2 * SAMPLE_RATE:
        return None
    fall = _level_db(before) - _level_db(after)
    return Check(
        "level fall",
        fall <= LEVEL_FALL_LIMIT_DB,
        round(fall, 2),
        LEVEL_FALL_LIMIT_DB,
        "dB",
        fix="move_cue",
    )


def _level_db(audio: np.ndarray) -> float:
    return 20.0 * float(np.log10(max(float(np.sqrt(np.mean(audio**2))), 1e-6)))


def true_peak_db(audio: np.ndarray) -> float:
    upsampled = soxr.resample(audio, SAMPLE_RATE, SAMPLE_RATE * 4, quality="HQ")
    return 20.0 * float(np.log10(max(float(np.max(np.abs(upsampled))), 1e-9)))


def mixed_true_peak_db(rendered: Rendered) -> float:
    """The clip's true peak where its limiter governs (`limit_span.governed`). Each end of a clip
    is a song as it plays alone, whose own peaks the player plays anyway, so only the stretch the
    clip mixes is the seam's to answer for."""
    first, last = limit_span.governed(rendered.script, rendered.audio.shape[0])
    peaks = dsp.true_peaks(rendered.audio)[first:last] if last > first else np.zeros(0)
    loudest = float(np.max(peaks)) if peaks.size else 0.0
    return 20.0 * float(np.log10(max(loudest, 1e-9)))


def _low_clash(rendered: Rendered) -> Check | None:
    start, end = rendered.script.overlap
    if end - start < 1.0:
        return None
    lo, hi = int(start * SAMPLE_RATE), int(end * SAMPLE_RATE)
    low_a = dsp.zero_phase_lowpass(rendered.a_dry[lo:hi], dsp.LOW_SPLIT_HZ).mean(axis=1)
    low_b = dsp.zero_phase_lowpass(rendered.b_dry[lo:hi], dsp.LOW_SPLIT_HZ).mean(axis=1)
    frame = int(0.1 * SAMPLE_RATE)
    usable = low_a.size - low_a.size % frame
    if usable == 0:
        return None
    rms_a = np.sqrt(np.mean(low_a[:usable].reshape(-1, frame) ** 2, axis=1))
    rms_b = np.sqrt(np.mean(low_b[:usable].reshape(-1, frame) ** 2, axis=1))
    reference = max(float(rms_a.max()), float(rms_b.max()), 1e-6)
    fighting = (rms_a > reference * 0.3) & (rms_b > reference * 0.3)
    value = float(fighting.mean())
    return Check(
        "low end clash",
        value <= LOW_CLASH_LIMIT,
        round(value, 3),
        LOW_CLASH_LIMIT,
        "",
        fix="change_recipe",
    )


def _kick_envelope(audio: np.ndarray) -> np.ndarray:
    """The rise of a song's low band, one value per millisecond: where its kicks land."""
    low = dsp.zero_phase_lowpass(audio, KICK_BAND_HZ).mean(axis=1)
    hop = int(KICK_HOP_SECONDS * SAMPLE_RATE)
    usable = low.size - low.size % hop
    if usable < 2 * hop:
        return np.zeros(0)
    level = np.log1p(1000.0 * np.mean(low[:usable].reshape(-1, hop) ** 2, axis=1))
    return np.maximum(np.diff(level, prepend=level[0]), 0.0)


def kick_lag_ms(rendered: Rendered) -> float | None:
    """How far B's kicks land behind A's through the overlap (+ is B late), from the low band of
    each song as rendered: the lag that lines the two up best. None when there is no shared kick
    to measure (a break, or no drums)."""
    start, end = rendered.script.overlap
    if end - start < 2.0:
        return None
    lo, hi = int(start * SAMPLE_RATE), int(end * SAMPLE_RATE)
    env_a = _kick_envelope(rendered.a_dry[lo:hi])
    env_b = _kick_envelope(rendered.b_dry[lo:hi])
    size = min(env_a.size, env_b.size)
    reach = int(KICK_MAX_LAG_MS / 1000 / KICK_HOP_SECONDS)
    if size <= 2 * reach:
        return None
    env_a, env_b = env_a[:size], env_b[:size]
    scale = float(np.sqrt(np.dot(env_a, env_a) * np.dot(env_b, env_b)))
    if scale <= 0:
        return None
    def matched(lag: int) -> float:
        early, late = max(0, -lag), max(0, lag)
        return float(np.dot(env_a[early : size - late], env_b[late : size - early]))

    scores = np.array([matched(lag) for lag in range(-reach, reach + 1)]) / scale
    best = int(np.argmax(scores))
    if scores[best] < KICK_MIN_MATCH:
        return None
    offset = 0.0
    if 0 < best < scores.size - 1:
        left, peak, right = scores[best - 1], scores[best], scores[best + 1]
        curve = left - 2 * peak + right
        if curve < 0:
            offset = float(np.clip(0.5 * (left - right) / curve, -0.5, 0.5))
    return round((best - reach + offset) * KICK_HOP_SECONDS * 1000.0, 1)


def switch_step_lu(rendered: Rendered) -> float | None:
    """How much louder the mix is just after the overlap ends than just before it, in LU, on
    SWITCH_WINDOW_SECONDS either side (EBU R 128's short-term window)."""
    import pyloudnorm

    switch = rendered.script.overlap[1]
    window = int(SWITCH_WINDOW_SECONDS * SAMPLE_RATE)
    at = int(switch * SAMPLE_RATE)
    audio = rendered.audio
    if at - window < 0 or at + window > audio.shape[0]:
        return None
    meter = pyloudnorm.Meter(SAMPLE_RATE)
    before = float(meter.integrated_loudness(audio[at - window : at].astype(np.float64)))
    after = float(meter.integrated_loudness(audio[at : at + window].astype(np.float64)))
    if not (np.isfinite(before) and np.isfinite(after)):
        return None
    return round(after - before, 2)


def _chroma_frames(audio: np.ndarray) -> np.ndarray:
    import librosa

    mono = soxr.resample(audio.mean(axis=1), SAMPLE_RATE, 22_050)
    power = np.abs(librosa.stft(mono, n_fft=4096, hop_length=2048)) ** 2
    return librosa.feature.chroma_stft(S=power, sr=22_050, norm=None)


def _harmony(rendered: Rendered) -> Check | None:
    """How rough the overlap really is, over and above how rough each song is alone.

    Trained listeners preferred alignments chosen by measured consonance over a key tool's picks,
    so this measures what's playing rather than comparing two key labels.
    """
    start, end = rendered.script.overlap
    bars = rendered.script.meta.get("bars", 0)
    if end - start < 4.0 or bars < 4:
        return None
    lo, hi = int(start * SAMPLE_RATE), int(end * SAMPLE_RATE)
    chroma_a = _chroma_frames(rendered.a_dry[lo:hi])
    chroma_b = _chroma_frames(rendered.b_dry[lo:hi])
    together = _roughness(chroma_a, chroma_b)
    alone = (_roughness(chroma_a, chroma_a) + _roughness(chroma_b, chroma_b)) / 2
    excess = together - alone
    limit = HARMONY_LIMIT if bars >= 8 else HARMONY_LIMIT * 1.5
    return Check("harmony", excess <= limit, round(excess, 3), round(limit, 3), "", fix="shorten")


def audit(
    rendered: Rendered,
    vocal_spans: VocalSpans | None = None,
    settings: Settings | None = None,
) -> AuditReport:
    """Measure a rendered seam. A studio that sensed singing itself passes `vocal_spans`, and then
    the audit separates nothing and reads no files. Otherwise it senses as it always has, with
    the caller's `settings` when it has them."""
    script = rendered.script
    count = rendered.audio.shape[0]
    report = AuditReport()
    for check in (
        _beat_alignment(rendered),
        _vocal_overlap(script, count, vocal_spans, settings),
        _phrase_integrity(script),
        *_seam_energy(rendered),
        _entry_level(rendered),
        _level_fall(rendered),
        _low_clash(rendered),
        _harmony(rendered),
    ):
        if check is not None:
            report.checks.append(check)

    peak = mixed_true_peak_db(rendered)
    report.checks.append(
        Check(
            "true peak",
            peak <= TRUE_PEAK_LIMIT_DB + 0.1,
            round(peak, 2),
            TRUE_PEAK_LIMIT_DB,
            "dBTP",
            fix="change_recipe",
        )
    )
    if script.expects_beats_aligned:
        lag = kick_lag_ms(rendered)
        if lag is not None:
            report.measures["kick lag ms"] = lag
    step = switch_step_lu(rendered)
    if step is not None:
        report.measures["switch step lu"] = step
    stretch = max(script.a.warp.max_stretch, script.b.warp.max_stretch)
    report.checks.append(
        Check(
            "stretch",
            stretch <= STRETCH_LIMIT,
            round(stretch * 100, 2),
            STRETCH_LIMIT * 100,
            "%",
            fix="change_recipe",
        )
    )
    return report
