"""The core device-render cases: the recipes and stem seam the fixtures have always held.

Moved out of tools/device_render_golden.py. Each song's loudness and peak are the ones its audio
measures (`kit.song_info`), so every side is gained as a library song would be; only
`blend-8-nudged-hot` declares B quieter than it is, on purpose. `kit` is the generator
(`song_info`, `cue` and the rest it defines).
"""

from __future__ import annotations

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.lyrics.lrclib import Line
from selecta.planner_core.recipes.blend import bass_swap_blend, filter_sweep, tempo_ramp
from selecta.planner_core.recipes.exits import cut_on_one, delay_throw, echo_out, reverb_wash
from selecta.render.script import Curve
from selecta.render.stem_seam import LANES, Lane, stem_script


def songs(kit) -> list[dict]:
    """The core five are the generator's own (`songs()`); this adds none."""
    return []


def _stem_seam(a: SongInfo, b: SongInfo):
    bar = 4 * a.period
    seconds = 8 * bar
    a_start, b0 = a.bar_time(12), b.bar_time(4)
    steps = np.arange(9) * bar
    half = seconds * 0.5

    def lane(side, origin, gain):
        return Lane(f"synthetic/{side}.wav", origin, seconds + 1.0, gain)

    gains = {
        ("a", "drums"): Curve([(0.0, 1.0), (seconds * 0.6, 1.0), (seconds, 0.0)]),
        ("a", "bass"): Curve([(half - 0.1, 1.0), (half + 0.1, 0.0)]),
        ("a", "other"): Curve([(0.0, 1.0), (seconds, 0.2)]),
        ("a", "vocals"): Curve.constant(0.0),
        ("b", "drums"): Curve([(0.0, 0.0), (seconds * 0.4, 1.0)]),
        ("b", "bass"): Curve([(half - 0.1, 0.0), (half + 0.1, 1.0)]),
        ("b", "other"): Curve([(0.0, 0.3), (seconds, 1.0)]),
        ("b", "vocals"): Curve.constant(0.0),
    }
    lanes = {
        key: lane(key[0], (a_start if key[0] == "a" else b0) - 0.5, gain)
        for key, gain in gains.items()
    }
    assert set(lanes) == {(side, stem) for side in ("a", "b") for stem in LANES}
    vocal_gains = {"a": Curve([(0.0, 1.0), (half, 0.0)]), "b": Curve([(half, 0.0), (seconds, 1.0)])}
    script = stem_script(
        "seam_studio",
        a,
        b,
        seconds,
        a_start,
        steps,
        b0 + steps,
        lanes,
        {"bars": 8, "vocal_gains": vocal_gains},
    )
    spans = {"a": [(a_start + 2.0, a_start + 5.0)], "b": [(b0 + 4.0, b0 + 8.0)]}
    return script, spans


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """The cases every fixture set has had: the core recipes at one tempo (family a), the
    stem seam, and the tempo-changing ones (family b)."""
    song_info, cue = kit.song_info, kit.cue
    a = song_info(by_name["a124"])
    b = song_info(by_name["b124"])
    # B declared 5 LU quieter than it measures, so it plays 5 dB hot and drives the limiter: the
    # one case whose entry level fails on purpose, B alone coming in too loud
    b_hot_late = song_info(by_name["b124"], -20.0, -8.0, beat_shift=-0.009)
    exit_time = a.bar_time(20)
    a_sung = song_info(
        by_name["a124"],
        lines=[
            Line(exit_time - 9.0, exit_time - 4.5, "la"),
            Line(exit_time - 3.2, exit_time - 0.25, "la"),
        ],
    )
    out = [
        ("a", "blend-8", bass_swap_blend(a, b, cue(a, 20), cue(b, 4), bars=8), "blend"),
        (
            "a",
            "blend-8-nudged-hot",
            bass_swap_blend(a, b_hot_late, cue(a, 20), cue(b_hot_late, 4), bars=8),
            None,
        ),
        ("a", "filter-sweep-8", filter_sweep(a, b, cue(a, 20), cue(b, 4), bars=8), None),
        ("a", "cut-on-one", cut_on_one(a, b, cue(a, 20), cue(b, 4)), None),
        ("a", "echo-out", echo_out(a, b, cue(a, 20), cue(b, 4)), None),
        ("a", "delay-throw", delay_throw(a_sung, b, cue(a_sung, 20), cue(b, 4)), None),
        ("a", "reverb-wash", reverb_wash(a, b, cue(a, 20), cue(b, 4)), None),
    ]
    found = []
    for family, name, script, spans in out:
        assert script is not None, name
        found.append({"family": family, "name": name, "script": script, "spans": spans})
    seam, seam_spans = _stem_seam(a, b)
    found.append({"family": "a", "name": "stem-seam", "script": seam, "spans": seam_spans})
    b126 = song_info(by_name["b126"])
    b128 = song_info(by_name["b128"])
    b132 = song_info(by_name["b132"])
    for name, script in (
        ("blend-126", bass_swap_blend(a, b126, cue(a, 20), cue(b126, 4), bars=8)),
        ("sweep-128", filter_sweep(a, b128, cue(a, 20), cue(b128, 4), bars=8)),
        ("ramp-132", tempo_ramp(a, b132, cue(a, 20), cue(b132, 4), bars=4)),
    ):
        assert script is not None, name
        found.append({"family": "b", "name": name, "script": script, "spans": None})
    for case in found:
        if case["spans"] == "blend":
            script = case["script"]
            a_in = float(script.a.warp.source_at(script.overlap[0]))
            b_in = float(script.b.warp.source_at(script.overlap[0]))
            case["spans"] = {"a": [(a_in + 1.0, a_in + 6.0)], "b": [(b_in + 4.0, b_in + 9.0)]}
    return found
