"""Device-render golden case: a blend whose stretched source window is over a minute
(T-20261204-c3e4).

`long-blend-126` blends the mashup's A (92 s at 124 BPM) into a song at 126 BPM over 32 bars, so
B's part stretches over a minute of its song onto A's beats: more than WSOLA takes in one call
(web/src/dsp/stretchLimits.ts `STRETCH_MAX_WINDOW_SECONDS`, 60 s). The Desktop renders it with
Rubber Band. The browser's Signalsmith Stretch (`render.device_stretch`) is held to Rubber Band on
it by the ear's measures (deviceStretch.golden.test.ts); WSOLA refuses it, and the WSOLA golden
(deviceRender.golden.test.ts) holds it to that refusal.
"""

from __future__ import annotations

from selecta.planner_core.recipes.blend import bass_swap_blend

from .mashup import A_NAME

B_NAME = "render-long-b-126-c-major"
B_SECONDS = 80.0
"""32 bars and B's 16-beat ease back at 126 BPM are 69 s of B, from its first beat."""


def songs(kit) -> list[dict]:
    """B: the core B's groove and key at 126 BPM, long enough for the whole blend."""
    groove = ([0, 1.5, 2], [1, 3], kit.EIGHTHS)
    return [kit._song(301, B_NAME, B_SECONDS, 126.0, 0.3, kit.C_MAJOR, *groove)]


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """A's bars 8 to 40 over B's first 32, B stretched onto A's beats throughout. Neither song
    sings, as a studio that split them hears it: without that, a minute's overlap of two songs
    whose vocals are unknown fails the vocal check, as it should (`audit.checks._vocal_overlap`)."""
    a, b = kit.song_info(by_name[A_NAME]), kit.song_info(by_name[B_NAME])
    script = bass_swap_blend(a, b, kit.cue(a, 40), kit.cue(b, 0), bars=32)
    assert script is not None, "long-blend-126"
    silent = {"a": [], "b": []}
    return [{"family": "b", "name": "long-blend-126", "script": script, "spans": silent}]
