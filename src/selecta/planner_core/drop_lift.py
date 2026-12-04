"""Drop lift (`planner.drop_lift`), the second finishing pass (`finish`).

The plan (docs/research/dj-craft-2.md, "Drops and levels"): when B's drop lands inside the clip,
the playing track's low band is killed for 1 beat to 2 bars before the drop's downbeat and comes
back on the 1 with a 7 ms ramp: the kill-then-slam. A bass kill of 1 to 2 bars at the end of a
16-bar phrase is a lift (MusicRadar), so the kill is 2 bars after a section of 16 bars or more,
1 bar after one of 8 or more, and 1 beat otherwise, or where the clip has no room for more.

Cut, don't boost: B's low band is raised on the drop only where the song has headroom,
`min(LIFT_MOST_DB, headroom - LIFT_MARGIN_DB)` with `SongInfo.headroom_db` the clip limiter's
-1.1 dBTP less the song's peak at its playing gain, so a raised peak stays a decibel under the
ceiling even between samples. The lift is skipped where B's sub bass is heavy (`sub_bass_bars`,
the shaping pass's 0.55), held for up to 2 bars, and eased back to exactly 1.0 a beat before the
clip ends, so B meets its own file at its own level.

The slam has to land something: B carries the bass on its own drop (its low band at least half up
half a beat in), and some layer carries bass where the kill starts. It is a trick a crowd notices,
so it keeps its distance (`techniques.KILL_SLAM` is flashy): the technique ledger must allow it,
it takes at most 1 drop in `DROPS_PER_KILL_SLAM`, and with `planner.moments` on it is one of the
mix's moments too, at most one every `beam.MOMENT_MINUTES`. The mix so far comes from
`finish.mix()`. Every script whose clip holds B's drop lists `DROP` under `meta["techniques"]`, so
later ones can count drops; a kill-slam adds `KILL_SLAM` there and its settings under
`meta["drop_lift"]`.

Curves only (multiplied with `render.script.product`), so both engines play it the same, and the
clip limiter acts on the changed stretch as on any other (`render.limit_span`).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from selecta import flags
from selecta.analysis.song import SongInfo
from selecta.planner_core import techniques
from selecta.render.script import Curve, Part, TransitionScript, product

SLAM_RAMP = 0.007
"""Seconds the low band takes to come back, ending on the drop's downbeat."""
KILL_RAMP = 0.02
"""Seconds the low band takes to go, ending on the beat the kill starts on."""
EDGE_SECONDS = 0.25
"""The kill starts at least this far into the clip, so the clip still opens on the song itself."""
LONG_SECTION_BARS = 16
SHORT_SECTION_BARS = 8
"""A section this long before the drop gets a 2-bar kill (16) or a 1-bar kill (8); a shorter one,
a beat."""
LIFT_MOST_DB = 2.0
LIFT_MARGIN_DB = 1.0
"""Kept under the headroom, for the peaks between samples a sample peak doesn't show."""
LIFT_LEAST_DB = 0.5
"""A smaller lift goes unheard (band boosts are heard from about 1 dB), so none is made."""
SUB_HEAVY = 0.55
"""B's sub-bass share on the drop from which the lift is skipped (`shaping`'s heavy 808 line)."""
LIFT_HOLD_BARS = 2
LIFT_EASE_BARS = 1
CARRIES = 0.5
"""A layer carries the bass where its fader times its low band is at least this."""
BEAT_SNAP = 0.06
"""Seconds a song's beat may sit from the drop and still count as on it."""
DROPS_PER_KILL_SLAM = 4
DROP = "drop"
"""Not a technique: listed under `meta["techniques"]` when B's drop lands in the clip, so the pass
can count the drops in the mix so far."""
META = "drop_lift"


def _at(curve: Curve, time: float) -> float:
    return float(np.interp(time, curve.times, curve.values))


def _heard(part: Part) -> tuple[float, float]:
    warp = part.heard_warp
    return float(warp.output[0]), float(warp.output[-1])


def _sounds(part: Part, start: float, end: float) -> bool:
    first, last = _heard(part)
    return first < end and last > start


def _drop(script: TransitionScript, b: SongInfo) -> tuple[int, float, float] | None:
    """B's first drop whose downbeat and the beat after it play in this clip: its bar, the output
    second of its downbeat, and B's beat there in output seconds."""
    warp = script.b.heard_warp
    low, high = float(warp.source[0]), float(warp.source[-1])
    for bar in b.drop_start_bars():
        index = b.beat_index_of_bar(bar)
        if index + 1 >= b.beats.size:
            continue
        downbeat, following = float(b.beats[index]), float(b.beats[index + 1])
        if downbeat < low or following > high:
            continue
        at = float(warp.output_at(downbeat))
        beat = float(warp.output_at(following)) - at
        if beat > 0 and at + beat <= script.duration:
            return bar, at, beat
    return None


def _kill_beats(b: SongInfo, bar: int) -> list[int]:
    """Kill lengths in beats to try, longest first, from the section the drop ends."""
    before = next((s for s in b.sections if int(s["end_bar"]) == bar), None)
    length = bar - int(before["start_bar"]) if before is not None else 0
    lengths = [1]
    if length >= SHORT_SECTION_BARS:
        lengths.insert(0, b.beats_per_bar)
    if length >= LONG_SECTION_BARS:
        lengths.insert(0, 2 * b.beats_per_bar)
    return lengths


def _beat_back(song: SongInfo, part: Part, at: float, count: int) -> float | None:
    """The output second of `part`'s beat `count` beats before its beat on `at`, where `part`
    plays both beats."""
    warp = part.heard_warp
    beats = song.beats[(song.beats >= warp.source[0]) & (song.beats <= warp.source[-1])]
    if beats.size == 0:
        return None
    times = np.interp(beats, warp.source, warp.output)
    on = int(np.argmin(np.abs(times - at)))
    if abs(float(times[on]) - at) > BEAT_SNAP or on - count < 0:
        return None
    return float(times[on - count])


def _kill_start(
    script: TransitionScript, a: SongInfo, b: SongInfo, at: float, beat: float, count: int
) -> float:
    """Where a kill `count` beats long starts: on the beat of the song playing there (B's grid
    where B plays, else A's), or `count` of B's beats back where neither grid reaches."""
    for song, part in ((b, script.b), (a, script.a)):
        found = _beat_back(song, part, at, count)
        if found is not None:
            return found
    return at - count * beat


def _bass_at(script: TransitionScript, time: float) -> bool:
    """Whether some layer carries bass at `time`."""
    for part in (script.a, script.b, *script.extras):
        first, last = _heard(part)
        if first <= time <= last and _at(part.gain, time) * _at(part.low, time) >= CARRIES:
            return True
    return False


def _entries(recent: techniques.Recent) -> list[techniques.Played]:
    return [
        entry if isinstance(entry, techniques.Played) else techniques.Played((str(entry),))
        for entry in recent
    ]


def spaced(recent: techniques.Recent, now: float | None = None) -> bool:
    """Whether a kill-slam may play next in a mix with these transitions so far (oldest first)."""
    if not techniques.allowed(techniques.KILL_SLAM, recent, now=now):
        return False
    entries = _entries(recent)
    drops = [e for e in entries if DROP in e.techniques or techniques.KILL_SLAM in e.techniques]
    if any(techniques.KILL_SLAM in e.techniques for e in drops[-(DROPS_PER_KILL_SLAM - 1) :]):
        return False
    if flags.on("planner.moments"):
        from selecta.planner_core.beam import MOMENT_MINUTES

        for back, entry in enumerate(reversed(entries), start=1):
            if techniques.KILL_SLAM not in entry.techniques:
                continue
            if now is not None and entry.at is not None:
                since = now - entry.at
            else:
                since = back * techniques.TYPICAL_TRANSITION_SECONDS
            if since < MOMENT_MINUTES * 60.0:
                return False
            break
    return True


def lift_db(b: SongInfo, bar: int) -> float:
    """How far B's low band is raised on its drop at `bar`: within its headroom, never over
    `LIFT_MOST_DB`, and 0 where that is too little to hear or its sub bass is heavy."""
    if b.sub_bass_mean(bar, bar + 4) >= SUB_HEAVY:
        return 0.0
    lift = min(LIFT_MOST_DB, b.headroom_db - LIFT_MARGIN_DB)
    return float(lift) if lift >= LIFT_LEAST_DB else 0.0


def _lift_curve(
    script: TransitionScript, b: SongInfo, at: float, beat: float, db: float
) -> Curve | None:
    """B's low band raised `db` from the slam, held, then eased back to exactly 1.0 a beat before
    the clip ends; None where there is no lift or under a bar to do it in."""
    bar = beat * b.beats_per_bar
    end_by = script.duration - beat
    room = end_by - at
    if db <= 0.0 or room < bar:
        return None
    ease = min(LIFT_EASE_BARS * bar, room / 2.0)
    held = min(at + LIFT_HOLD_BARS * bar, end_by - ease)
    raised = float(10.0 ** (db / 20.0))
    return Curve([(at - SLAM_RAMP, 1.0), (at, raised), (held, raised), (held + ease, 1.0)])


def _listed(meta: dict, *names: str) -> dict:
    found = meta.get(techniques.META_KEY)
    listed = [str(name) for name in found] if isinstance(found, (list, tuple)) else []
    return {**meta, techniques.META_KEY: list(dict.fromkeys([*listed, *names]))}


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with the low end killed before B's drop and slammed back on its downbeat."""
    from selecta.planner_core.finish import mix

    found = _drop(script, b)
    if found is None:
        return script
    bar, at, beat = found
    marked = replace(script, meta=_listed(script.meta, DROP))
    lands = at + beat / 2.0
    if _at(script.b.gain, lands) * _at(script.b.low, lands) < CARRIES:
        return marked  # B holds its own bass out on its drop: nothing to slam in
    so_far = mix()
    if not spaced(so_far.recent, so_far.now):
        return marked
    kill = None
    for count in _kill_beats(b, bar):
        start = _kill_start(script, a, b, at, beat, count)
        if start - KILL_RAMP >= EDGE_SECONDS and _bass_at(script, start - KILL_RAMP):
            kill = start
            break
    if kill is None:
        return marked
    killed = Curve([(kill - KILL_RAMP, 1.0), (kill, 0.0), (at - SLAM_RAMP, 0.0), (at, 1.0)])
    db = lift_db(b, bar)
    lift = _lift_curve(script, b, at, beat, db)

    def finished(part: Part, follows_b: bool) -> Part:
        low = part.low
        if _sounds(part, kill - KILL_RAMP, at):
            low = product(low, killed)
        if lift is not None and follows_b and _sounds(part, at, at + beat):
            low = product(low, lift)
        return part if low is part.low else replace(part, low=low)

    settings = {
        "drop": round(at, 4),
        "kill": round(kill, 4),
        "lift_db": round(db, 2) if lift is not None else 0.0,
    }
    return replace(
        marked,
        a=finished(script.a, False),
        b=finished(script.b, True),
        extras=[finished(extra, extra.follows_b) for extra in script.extras],
        meta={**_listed(marked.meta, techniques.KILL_SLAM), META: settings},
    )


__all__ = [
    "CARRIES",
    "DROP",
    "DROPS_PER_KILL_SLAM",
    "KILL_RAMP",
    "LIFT_MARGIN_DB",
    "LIFT_MOST_DB",
    "META",
    "SLAM_RAMP",
    "apply",
    "lift_db",
    "spaced",
]
