"""Device-render golden cases: Mashup and vocals out (`move.mashup`, `move.acapella_out`), lane L1.

A's vocal stem over B's own beat for a section, and A's voice alone into B's
slam. Stem windows are named in the script, so the resolver serves them by name.
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.

Two longer songs in one key (8A, so the mashup moves no key), each with its sections and its
singing as bar facts: A sings a verse and a chorus (bars 8 to 24) with a breath in the verse's last
bar, B sings from bar 8 with its chorus (its hook) at bar 16, and B's energy turns at its verse.
The synthetic songs carry no voice, so each voice stem is silence and the band is the whole mix,
which is what a device makes of them too (band = mix minus voice); the cases check the stem
windows, the voice's stretch onto B's beats, its high-pass and room, and B's band under it.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.recipes.acapella import acapella_out
from selecta.planner_core.recipes.mashup import mashup

A_NAME = "render-mashup-a-124-a-minor"
B_NAME = "render-mashup-b-124-a-minor"
SONG_SECONDS = 92.0
PARTS = [("intro", 0, 8), ("verse", 8, 16), ("chorus", 16, 24)]


def songs(kit) -> list[dict]:
    """A and B for the mashup, long enough for a verse and a chorus each."""
    a_groove = (kit.FOUR, [1, 3], kit.OFFBEATS)
    b_groove = ([0, 1.5, 2], [1, 3], kit.EIGHTHS)
    return [
        kit._song(101, A_NAME, SONG_SECONDS, 124.0, 0.1, kit.A_MINOR, *a_groove),
        kit._song(102, B_NAME, SONG_SECONDS, 124.0, 0.3, kit.A_MINOR, *b_groove),
    ]


def _with_facts(info: SongInfo, voice: np.ndarray, energy: np.ndarray) -> SongInfo:
    bars = int(info.bar_starts.size)
    sections = [{"label": label, "start_bar": s, "end_bar": e} for label, s, e in PARTS]
    sections.append({"label": "outro", "start_bar": 24, "end_bar": bars})
    return replace(info, sections=sections, vocal_bars=voice, energy_bars=energy)


def _a(kit, song: dict) -> SongInfo:
    info = kit.song_info(song, -13.0, -3.0)
    bars = int(info.bar_starts.size)
    voice = np.zeros(bars, dtype=np.float32)
    voice[8:24] = 0.8
    voice[15] = 0.2  # a breath in the verse's last bar, where B plays its fill
    return _with_facts(info, voice, np.full(bars, 0.5))


def _b(kit, song: dict) -> SongInfo:
    info = kit.song_info(song, -15.5, -4.0)
    bars = int(info.bar_starts.size)
    voice = np.zeros(bars, dtype=np.float32)
    voice[8:24] = 0.8
    energy = np.full(bars, 0.4)
    energy[8:] = 0.6
    return _with_facts(info, voice, energy)


def _cue(song: SongInfo, bar: int, kind: str) -> Cue:
    return Cue(bar, song.bar_time(bar), kind, 0.9, 8)


def _sung(song: SongInfo) -> list[tuple[float, float]]:
    """Each side's sung bars, in song seconds, as a studio that split its windows hears them."""
    return [
        (song.bar_time(bar), song.bar_time(bar + 1))
        for bar in range(int(song.bar_starts.size) - 1)
        if song.vocal_bars[bar] >= 0.45
    ]


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """A mashup (A's verse and chorus over B's intro and verse, into B's chorus) and vocals out
    (the last two bars of A's chorus alone, then B's chorus on the one)."""
    a, b = _a(kit, by_name[A_NAME]), _b(kit, by_name[B_NAME])
    ride = mashup(a, b, _cue(a, 24, "after chorus"), _cue(b, 0, "intro"), 16)
    alone = acapella_out(a, b, _cue(a, 24, "after chorus"), _cue(b, 16, "chorus"), 0)
    spans = {"a": _sung(a), "b": _sung(b)}
    found = []
    for name, script in (("mashup", ride), ("acapella-out", alone)):
        assert script is not None, name
        found.append({"family": "a", "name": name, "script": script, "spans": spans})
    return found
