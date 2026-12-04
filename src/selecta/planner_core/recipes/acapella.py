"""Vocals out (`move.acapella_out`): A drops to its own voice alone, then B slams in on the one.

The plan (docs/research/dj-craft-2.md, "Creative exits"): A's vocal stem alone for 1 or 2 bars
(at most 4 seconds), ending on A's phrase end, and B lands full on its next downbeat. It plays from
a named stem window of A, the same stem path as the mashup (`recipes.mashup`), so both studios
split the same stretch, and the voice gets the mashup's treatment: high-passed at 120 Hz with a
short room on it, never dry.

How it plays, in clip seconds: A's full mix as recorded until `voice_at`, where its band falls
away over half a beat (`BAND_FALL_BEATS`) and its voice carries on alone from the stem for the
last bar or two of its phrase; on the phrase's end (`cut`), B comes in full on its entry
downbeat, A's voice easing out over half a beat under it. Nothing is stretched: there is no
beat to share.

The seam (the script's overlap) runs from `voice_at` to the voice's last breath, so the audit
weighs B's level against A as it was playing in full, not against the voice alone: a voice alone
is always quieter than a song, and B landing over it is the move, not a jump to fix.

Made from song facts alone, so the account's planner can offer it to songs on a device too.
"""

from __future__ import annotations

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import mashup_fit
from selecta.planner_core.recipes import Room
from selecta.planner_core.recipes.mashup import CROSSFADE, DECLICK, VOICE_HIGHPASS_HZ, VOICE_WASH
from selecta.render.script import Curve, Part, TransitionScript, Warp

MOST_SECONDS = 4.0
"""The voice alone for at most this long, so the floor never waits."""
LEAD_BARS = 2
LEAD_LEAST_S = 3.0
AFTER_SECONDS = 8.0
WINDOW_PAD_BARS = 1
"""A's stem window reaches a bar either side of the voice alone."""
QUIET_SHARE = 0.5
"""A voice alone is quieter than two songs, and its breaths are quieter still: up to half the
stretch may read as quiet to the audit, which is the point of the move, not a hole."""
BAND_FALL_BEATS = 0.5
"""A's band (its mix less its voice) falls away over this many beats as the voice goes on alone,
rather than vanishing in a crossfade: the owner asked for the drop to the voice to be "a tad bit
smoother" (reel dj-craft-1, clip 04)."""
FIT = 0.7
SLAM_BONUS = 0.05
"""B landing on a chorus or a drop gives the voice alone something to slam into."""
UNSUNG_COST = 0.2


def voice_bars(a: SongInfo, exit_bar: int) -> int | None:
    """How many bars of A's voice play alone before `exit_bar`: two when they fit in
    `MOST_SECONDS`, else one; None when even one bar is too long, the voice isn't singing in
    them, or the phrase isn't over at the exit."""
    bar_seconds = a.period * a.beats_per_bar
    for count in (2, 1):
        if count * bar_seconds > MOST_SECONDS or exit_bar - count < 1:
            continue
        if exit_bar + WINDOW_PAD_BARS >= a.bar_starts.size:
            return None
        if not mashup_fit.sung(a, exit_bar - count, exit_bar):
            continue
        if a.vocals_known and a.mid_line(a.bar_time(exit_bar)):
            return None
        return count
    return None


def acapella_room(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int
) -> Room | None:
    """Whether the voice alone belongs at this exit (`Recipe.room`): nothing of B plays under A,
    so the room is empty, and None where A isn't singing into the end of its phrase."""
    if voice_bars(a, exit_cue.bar) is None:
        return None
    return Room(b_enters_bar=exit_cue.bar, overlap_bars=0, loop_bars=0)


def acapella_fit(a: SongInfo, b: SongInfo, bars: int, gap: float) -> float:
    """The move's own fit (`Recipe.fit`): no beat is shared, so the tempo gap doesn't matter."""
    return FIT


def acapella_bonus(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float,
    playbook: object | None,
) -> float:
    """What this moment adds (`Recipe.bonus`): B slamming into a chorus or drop."""
    if voice_bars(a, exit_cue.bar) is None:
        return -UNSUNG_COST
    return SLAM_BONUS if entry_cue.kind in {"chorus", "drop", "before chorus"} else 0.0


def acapella_out(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """A's voice alone to the end of its phrase, then B in full on the one."""
    count = voice_bars(a, exit_cue.bar)
    if count is None:
        return None
    exit_at = a.bar_time(exit_cue.bar)
    alone_from = a.bar_time(exit_cue.bar - count)
    alone = exit_at - alone_from
    lead = max(LEAD_LEAST_S, min(LEAD_BARS * a.beats_per_bar * a.period, alone_from))
    if alone_from - lead < 0 or alone <= 0:
        return None
    window_from = round(a.bar_time(exit_cue.bar - count - WINDOW_PAD_BARS), 3)
    window_to = round(a.bar_time(exit_cue.bar + WINDOW_PAD_BARS), 3)
    voice_at = lead
    cut = lead + alone
    fade_end = cut + 0.5 * a.period
    duration = cut + AFTER_SECONDS
    start = alone_from - lead
    if window_from > start + voice_at - CROSSFADE - 0.02 or window_to < start + fade_end + 0.05:
        return None
    voice_gain = Curve(
        [
            (voice_at - CROSSFADE - 1e-6, 0.0),
            (voice_at + CROSSFADE, 1.0),
            (cut, 1.0),
            (fade_end, 0.0),
        ]
    )
    voice = Part(
        song=a,
        warp=Warp.identity(0.0, start, fade_end + 0.05),
        stem="vocals",
        window_origin=window_from,
        stem_seconds=round(window_to - window_from, 3),
        render_from=voice_at - CROSSFADE - 0.02,
        gain=voice_gain,
        highpass=Curve.constant(VOICE_HIGHPASS_HZ),
        wash=VOICE_WASH,
        wash_send=voice_gain,
    )
    a_full = Part(
        song=a,
        warp=Warp.identity(0.0, start, voice_at + CROSSFADE + 0.05),
        gain=Curve([(voice_at - CROSSFADE, 1.0), (voice_at + CROSSFADE, 0.0)]),
    )
    band_gone = voice_at + BAND_FALL_BEATS * a.period
    a_band = Part(
        song=a,
        warp=Warp.identity(0.0, start, band_gone + 0.05),
        stem="band",
        window_origin=window_from,
        stem_seconds=round(window_to - window_from, 3),
        render_from=voice_at - CROSSFADE - 0.02,
        render_until=band_gone + 0.02,
        gain=Curve([(voice_at - CROSSFADE, 0.0), (voice_at + CROSSFADE, 1.0), (band_gone, 0.0)]),
    )
    b_start = cut - DECLICK
    b_full = Part(
        song=b,
        warp=Warp.identity(b_start, entry_cue.time - DECLICK, AFTER_SECONDS + DECLICK),
        gain=Curve([(b_start, 0.0), (cut, 1.0)]),
    )
    return TransitionScript(
        style="acapella_out",
        duration=duration,
        a=voice,
        b=b_full,
        overlap=(voice_at, fade_end),
        quiet_allowed=QUIET_SHARE * alone,
        extras=[a_full, a_band],
        meta={
            "cut": cut,
            "b_at": cut,
            "voice_at": voice_at,
            "stem_lanes": True,
            "vocal_gains": {"a": voice_gain, "b": Curve([(b_start, 0.0), (cut, 1.0)])},
            "acapella": {"bars": count, "seconds": round(alone, 3)},
        },
    )


__all__ = ["acapella_bonus", "acapella_fit", "acapella_out", "acapella_room", "voice_bars"]
