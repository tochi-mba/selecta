"""Mashup (`move.mashup`): A's separated voice over B's own beat for whole sections of A.

The plan (docs/research/dj-craft-2.md, "Mashups"): a hook or verse of A, 8 to 16 bars, rides B's
native instrumental, entering on a section start (a beat-4 pickup allowed) and never mid-line, the
two leads overlapping by at most a beat, and it ends as a vocal ride into B's own voice at B's hook.
Only A's vocal stem is stretched (at most 5%, or not at all against a half- or double-time B), so
B's drums are never warped. The stems are named by window in the script, so both studios split
the same stretches: A's run a bar either side, B's ride to two bars past its hook
(`planner_core.mashup_fit`, which also says where a mashup belongs at all).

How it plays, in clip seconds:

- A's full mix plays as recorded to the start of its section (`cut`), where its band drops out;
- A's voice carries on from the vocal stem, stretched onto B's beats, high-passed at 120 Hz with
  a short room on it (never dry), moved by `shift` semitones where that sits least roughly on
  B's chords (an ordinary key move on the voice part);
- B's band (its mix without its voice) comes in on the section's one and plays as recorded, its
  mids 2 dB down while A sings; over the first beat A's band fades out under it and B's mids and
  highs rise to full (`BAND_SWAP_BEATS`), A's low end gone on the one;
- a beat before B's hook B's voice comes back (its own pickup, if it has one), and B plays on
  untouched. A's voice has finished by then, or within a beat of it.

When the voice is moved and the line may come in on a pickup, A's band drops a beat early so the
pickup is sung in the new key alone, then B lands on the one: the "beat 4 acapella" DJs use.

Made from song facts alone, so the account's planner can offer it to songs on a device too.
"""

from __future__ import annotations

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import mashup_fit
from selecta.planner_core.mashup_fit import MashupPlan
from selecta.planner_core.recipes import Room
from selecta.render.script import Curve, KeyMove, Part, TransitionScript, Warp, Wash

DECLICK = 0.008
CROSSFADE = 0.015
LEAD_BARS = 2
LEAD_LEAST_S = 3.0
AFTER_SECONDS = 8.0
VOICE_HIGHPASS_HZ = 120.0
"""An acapella is high-passed between 80 and 150 Hz so only B carries the low end."""
VOICE_WASH = Wash(wet=0.2, decay_seconds=0.7, damping=0.5, return_highpass_hz=300.0)
"""A short room on the voice: an acapella is never played dry."""
UNDER_VOICE_MID = float(10.0 ** (-2.0 / 20.0))
"""B's mids 2 dB down while A sings, to make room for the voice."""
VOICE_FADE_BEATS = 0.5
"""A's voice eases out over half a beat past its last bar, so a trailing syllable isn't cut."""
B_PICKUP_BEATS = 1
BAND_SWAP_BEATS = 1.0
"""Over this many of B's beats from the section's one, A's band (its mix less its voice) fades
out under B's band while B's mids and highs rise from `BAND_SWAP_FROM`, so the change of beat is a
quick blend, not a step. A's low end goes on the one, so only B's kick and bass land there. The
owner heard the step as "too abrupt" and "too jarring" (reel dj-craft-1, clips 02 and 03)."""
BAND_SWAP_FROM = 0.5
"""B's mids and highs on the one, about 6 dB under where they settle a beat later."""
WINDOW_CONTEXT_S = 0.6
"""A stretched stem part reads half a second either side of what plays, so its window must too."""
FIT_ACROSS = 0.8
"""How much the planner wants a mashup between songs of different families: the contrast is the
point (contextual incongruity, Brøvig-Hanssen and Harkins); fitting anyway is the checks' job."""
FIT_WITHIN = 0.72
CHECK_BONUS = 0.03
"""Each interaction check past the two a mashup needs."""

_plans: dict[tuple, MashupPlan | None] = {}
_PLANS_KEPT = 512


def plan_for(
    a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int, bars: int
) -> MashupPlan | None:
    """`mashup_fit.plan`, worked out once per cue pair while a planner weighs it."""
    key = (id(a), id(b), a.id, b.id, exit_bar, entry_bar, bars)
    if key not in _plans:
        if len(_plans) >= _PLANS_KEPT:
            _plans.clear()
        _plans[key] = mashup_fit.plan(a, b, exit_bar, entry_bar, bars)
    return _plans[key]


def mashup_room(a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int) -> Room | None:
    """Where the mashup puts its ride for the planner (`Recipe.room`): B comes in at the start of
    A's run, plays `bars` of A's bars to its hook, and A's run is what plays over B's bars."""
    found = plan_for(a, b, exit_cue.bar, entry_cue.bar, bars)
    if found is None:
        return None
    return Room(b_enters_bar=found.a_start_bar, overlap_bars=bars, loop_bars=found.run_bars)


def mashup_fit_score(a: SongInfo, b: SongInfo, bars: int, gap: float) -> float:
    """The move's own fit (`Recipe.fit`)."""
    return FIT_ACROSS if a.family != b.family else FIT_WITHIN


def mashup_bonus(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float,
    playbook: object | None,
) -> float:
    """What this moment adds (`Recipe.bonus`): each interaction check past the two it needs."""
    found = plan_for(a, b, exit_cue.bar, entry_cue.bar, bars)
    if found is None:
        return 0.0
    return CHECK_BONUS * max(len(found.checks) - mashup_fit.MIN_CHECKS, 0)


def _b_time(b: SongInfo, index: float) -> float | None:
    """B's beat time at a beat position, between beats for a half-time pair."""
    if index < 0 or index > b.beats.size - 1:
        return None
    return float(np.interp(index, np.arange(b.beats.size), b.beats))


def _pickup(a: SongInfo, start_bar: int) -> bool:
    """Whether A's voice may come in on the beat before its section: a line starting in that beat
    when the lyrics say, else singing in the bar before."""
    at = a.bar_time(start_bar)
    if a.vocals_known:
        return any(at - a.period * 1.05 <= line.start < at - 0.05 for line in a.lines)
    level = a.vocal_activity_at(start_bar - 1)
    return level is not None and level >= mashup_fit.VOCAL_LEVEL


def _voice_warp(a: SongInfo, b: SongInfo, p: MashupPlan, lead: float) -> Warp | None:
    """A as recorded up to its section start (clip second `lead`), then each of A's bars pinned to
    B's bars as B plays them, a bar past A's run for the voice's last syllable and its room."""
    bpb = a.beats_per_bar
    a0 = a.beat_index_of_bar(p.a_start_bar)
    b0 = b.beat_index_of_bar(p.b_entry_bar)
    start_a = float(a.beats[a0])
    start_b = float(b.beats[b0])
    outputs, sources = [0.0], [start_a - lead]
    for bar in range(p.run_bars + 2):
        a_index = a0 + bar * bpb
        b_at = _b_time(b, b0 + bar * bpb * p.fold)
        if a_index >= a.beats.size or b_at is None:
            return None
        outputs.append(lead + b_at - start_b)
        sources.append(float(a.beats[a_index]))
    if np.any(np.diff(outputs) <= 0) or np.any(np.diff(sources) <= 0):
        return None
    return Warp(np.array(outputs), np.array(sources))


def _voice(
    a: SongInfo, p: MashupPlan, warp: Warp, cut: float, voice_from: float, voice_until: float,
    voice_end: float, fade_end: float,
) -> Part:
    """A's voice stem riding B's beats (a step of `script_for`): in at the cut, out by
    `fade_end`, washed, and moved by the plan's key shift while it sings."""
    a_window = p.a_window
    voice_gain = Curve(
        [
            (voice_from - 1e-6, 0.0),
            (cut + CROSSFADE, 1.0),
            (voice_end, 1.0),
            (fade_end, 0.0),
        ]
    )
    voice = Part(
        song=a,
        warp=warp,
        stem="vocals",
        window_origin=a_window[0],
        stem_seconds=a_window[1],
        render_from=voice_from - 0.02,
        render_until=voice_until,
        gain=voice_gain,
        highpass=Curve.constant(VOICE_HIGHPASS_HZ),
        wash=VOICE_WASH,
        wash_send=voice_gain,
        key_move=KeyMove(float(p.shift), back=voice_until) if p.shift else None,
    )
    return voice


def _b_band(
    b: SongInfo, p: MashupPlan, b_warp: Warp, lead: float, b_voice_at: float, blended: bool,
    swap_end: float, voice_end: float, fade_end: float, beat_out: float,
) -> Part:
    """B's band under A's voice (a step of `script_for`): its mids held down while the voice
    sings, rising over the beat swap when the two bands blend, gone when B's own voice comes
    back."""
    b_window = p.b_window
    rise = BAND_SWAP_FROM if blended else 1.0
    b_band = Part(
        song=b,
        warp=b_warp,
        stem="band",
        window_origin=b_window[0],
        stem_seconds=b_window[1],
        render_until=b_voice_at + CROSSFADE + 0.02,
        gain=Curve(
            [
                (lead - DECLICK, 0.0),
                (lead, 1.0),
                (b_voice_at - CROSSFADE, 1.0),
                (b_voice_at + CROSSFADE, 0.0),
            ]
        ),
        mid=Curve(
            [
                *([(lead, UNDER_VOICE_MID * rise)] if blended else []),
                (swap_end if blended else lead, UNDER_VOICE_MID),
                (voice_end, UNDER_VOICE_MID),
                # back up after the voice; when B's voice comes back first the band has gone by then
                (max(voice_end + 0.01, min(fade_end + beat_out, b_voice_at)), 1.0),
            ]
        ),
        high=Curve([(lead, rise), (swap_end, 1.0)]) if blended else Curve.constant(1.0),
        follows_b=True,
    )
    return b_band


def script_for(a: SongInfo, b: SongInfo, p: MashupPlan) -> TransitionScript | None:
    """The mashup a plan describes (module notes)."""
    bpb = a.beats_per_bar
    start_a = a.bar_time(p.a_start_bar)
    lead = max(LEAD_LEAST_S, min(LEAD_BARS * bpb * a.period, start_a))
    if start_a - lead < 0:
        return None
    warp = _voice_warp(a, b, p, lead)
    if warp is None:
        return None
    b0 = b.beat_index_of_bar(p.b_entry_bar)
    hook = b.beat_index_of_bar(p.b_hook_bar)
    start_b = float(b.beats[b0])
    to_b = lead - start_b  # B plays as recorded: clip second = B's second + to_b
    b_beat = float(b.beats[hook]) - float(b.beats[hook - 1]) if hook >= 1 else b.period
    hook_at = float(b.beats[hook]) + to_b
    voice_end = float(warp.output_at(a.bar_time(p.a_end_bar)))
    beat_out = b.period * p.fold
    fade_end = voice_end + VOICE_FADE_BEATS * beat_out
    # B's voice comes back a beat early for its own pickup when A has finished by then; when A
    # sings to the hook, B's comes back on the one, so the two leads share half a beat at most
    pickup_at = hook_at - B_PICKUP_BEATS * b_beat
    b_voice_at = pickup_at if voice_end <= pickup_at + 1e-6 else hook_at
    if b_voice_at <= lead + 1.0 or fade_end > b_voice_at + beat_out:
        return None

    early = p.shift != 0 and _pickup(a, p.a_start_bar)
    cut = lead - a.period if early else lead
    voice_from = cut - CROSSFADE
    duration = hook_at + AFTER_SECONDS
    a_window, b_window = p.a_window, p.b_window
    voice_until = fade_end + 0.05
    first_read = float(warp.source_at(voice_from - 0.02)) - WINDOW_CONTEXT_S
    last_read = float(warp.source_at(voice_until)) + WINDOW_CONTEXT_S
    if first_read < a_window[0] or last_read > a_window[0] + a_window[1]:
        return None
    if start_b - DECLICK < b_window[0] or float(b.beats[hook]) > b_window[0] + b_window[1]:
        return None

    voice = _voice(a, p, warp, cut, voice_from, voice_until, voice_end, fade_end)
    a_full = Part(
        song=a,
        warp=Warp.identity(0.0, start_a - lead, cut + CROSSFADE + 0.05),
        gain=Curve([(cut - CROSSFADE, 1.0), (cut + CROSSFADE, 0.0)]),
    )
    b_warp = Warp.identity(lead - DECLICK, start_b - DECLICK, duration - lead + DECLICK)
    # the beats swap over one beat (`BAND_SWAP_BEATS`), except after the beat-4 acapella, whose
    # pickup is sung alone on purpose
    swap_end = lead + BAND_SWAP_BEATS * beat_out
    blended = not early and swap_end < voice_end
    extras = [a_full]
    if blended:
        extras.append(
            Part(
                song=a,
                warp=Warp.identity(0.0, start_a - lead, swap_end + 0.05),
                stem="band",
                window_origin=a_window[0],
                stem_seconds=a_window[1],
                render_from=cut - CROSSFADE - 0.02,
                render_until=swap_end + 0.02,
                gain=Curve([(cut - CROSSFADE, 0.0), (cut + CROSSFADE, 1.0), (swap_end, 0.0)]),
                low=Curve([(cut - CROSSFADE, 1.0), (cut + CROSSFADE, 0.0)]),
            )
        )
    extras.append(
        _b_band(b, p, b_warp, lead, b_voice_at, blended, swap_end, voice_end, fade_end, beat_out)
    )
    b_full = Part(
        song=b,
        warp=b_warp,
        render_from=b_voice_at - CROSSFADE - 0.02,
        gain=Curve([(b_voice_at - CROSSFADE, 0.0), (b_voice_at + CROSSFADE, 1.0)]),
    )
    return TransitionScript(
        style="mashup",
        duration=duration,
        a=voice,
        b=b_full,
        overlap=(lead, hook_at),
        # a voice over a band has no beats of its own to line up: B plays as recorded, and the
        # warp puts the voice on B's beats
        expects_beats_aligned=False,
        quiet_allowed=a.period if early else 0.0,
        extras=extras,
        meta={
            "bars": p.ride_bars,
            "period": beat_out,
            "cut": cut,
            "b_at": lead,
            "voice_end": voice_end,
            "handoff": b_voice_at,
            # the voice, A's lead-in and B's band are each a lane: the audit hears A's side as its
            # lead-in then its voice, and B's as its band then its full mix
            "stem_lanes": True,
            "vocal_gains": {
                "a": voice.gain,
                "b": Curve([(b_voice_at - CROSSFADE, 0.0), (b_voice_at + CROSSFADE, 1.0)]),
            },
            "mashup": {
                "a_bars": [p.a_start_bar, p.a_end_bar],
                "b_bars": [p.b_entry_bar, p.b_hook_bar],
                "fold": p.fold,
                "stretch": p.stretch,
                "shift": p.shift,
                "rap": p.rap,
                "checks": list(p.checks),
                "early_cut": early,
                "band_swap": [lead, swap_end] if blended else None,
            },
        },
    )


def mashup(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """A's voice over B's beat for one or more whole sections of A, handing to B's voice at B's
    hook. `exit_cue` is where A's voice ends, `entry_cue` where B's band comes in, `bars` the ride
    to B's hook in A's bars."""
    found = plan_for(a, b, exit_cue.bar, entry_cue.bar, bars)
    if found is None:
        return None
    return script_for(a, b, found)


__all__ = ["mashup", "mashup_bonus", "mashup_fit_score", "mashup_room", "plan_for", "script_for"]
