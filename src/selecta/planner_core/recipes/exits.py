"""Moves with no beatmatching, so they work across a tempo or key gap.

These are how open-format DJs jump, and they only work with a musical reason and no dead air. The
first listening reel rated every one of them badly: one left a full second of near silence, and
most landed on a quiet intro. So B always lands on A's next beat with the tail still ringing, and
never into a hole. Where B enters is the planner's job.
"""

from __future__ import annotations

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.shaping import shape_for
from selecta.render.script import (
    FX_KEY,
    Curve,
    Echo,
    Part,
    TransitionScript,
    Warp,
    Wash,
    fade_in,
    require,
    sweep,
)

_DECLICK = 0.008
_LEAD_IN_BARS = 2
_AFTER_SECONDS = 8.0
"""Long enough for the audit to hear where B settles, not just its first bar."""


def _next_vocal_room_beats(song: SongInfo, entry_time: float, beat: float) -> float:
    """How much rhythmic room B leaves before the next lyric can compete with A's tail."""
    if not song.vocals_known:
        return 0.5
    next_line = min((line.start for line in song.lines if line.start >= entry_time), default=None)
    if next_line is None:
        return 2.0
    return max(0.0, min((next_line - entry_time) / beat, 2.0))


def _tail_echo(entry: SongInfo, entry_cue: Cue, beat: float) -> Echo:
    """Keep a tail short when B's vocal arrives quickly; leave room when the intro is clear."""
    room = _next_vocal_room_beats(entry, entry_cue.time, beat) / 2.0
    # Echo is a send effect: a restrained floor keeps the handoff audible, while a clear
    # instrumental runway allows a longer, more obvious tail.
    feedback = 0.22 + 0.28 * room
    wet = 0.16 + 0.24 * room
    return Echo(
        delay_seconds=beat,
        feedback=feedback,
        wet=wet,
        return_highpass_hz=300.0,
    )


def _lead_in(a: SongInfo, exit_cue: Cue) -> float:
    return max(3.0, min(a.period * a.beats_per_bar * _LEAD_IN_BARS, exit_cue.time))


def cut_on_one(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    lead = _lead_in(a, exit_cue)
    cut = lead
    b_start = cut - _DECLICK * 1.5
    return TransitionScript(
        style="cut_on_one",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 0.25, 1.0), (cut + _DECLICK, 0.0)]),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        meta={"cut": cut},
    )


def echo_out(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """A's last beat rings on in time while B lands underneath it. There is no gap."""
    lead = _lead_in(a, exit_cue)
    beat = a.period
    send_from = lead - beat
    if flags.on("planner.move_shaping"):
        shape = shape_for(a, b, exit_cue, entry_cue, bars, "echo_out")
        echo = Echo(
            delay_seconds=beat * shape.echo_delay_beats,
            feedback=shape.echo_feedback,
            wet=shape.echo_wet,
            return_highpass_hz=shape.fx_return_hp_hz,
        )
    else:
        echo = _tail_echo(b, entry_cue, beat)
    return TransitionScript(
        style="echo_out",
        duration=lead + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + 0.05),
            gain=Curve([(lead - 0.005, 1.0), (lead + 0.02, 0.0)]),
            echo=echo,
            echo_send=Curve(
                [(send_from - 0.02, 0.0), (send_from, 1.0), (lead, 1.0), (lead + 0.02, 0.0)]
            ),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(lead, entry_cue.time, _AFTER_SECONDS),
            gain=fade_in(lead, lead + 0.02),
        ),
        overlap=(lead, lead + 0.02),
        meta={"cut": lead, "b_at": lead, "echo_wet": echo.wet, "echo_feedback": echo.feedback},
    )


def delay_throw(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """A's last word gets thrown into a delay, then the fader slams. Uses synced lyrics when
    present, or falls back to bar-level `vocal_bars` vocal peak ending when `planner.move_shaping`
    is on."""
    beat = a.period
    window = beat * 2
    last_word_end: float | None = None
    if a.vocals_known:
        last_word_end = max(
            (
                line.end
                for line in a.lines
                if exit_cue.time - window < line.end <= exit_cue.time + 0.1
            ),
            default=None,
        )
    elif flags.on("planner.move_shaping") and a.vocal_bars is not None and a.vocal_bars.size:
        prev_bar = max(0, min(exit_cue.bar - 1, a.vocal_bars.size - 1))
        if float(a.vocal_bars[prev_bar]) >= 0.45:
            last_word_end = exit_cue.time - min(beat * 0.25, 0.15)
    if last_word_end is None:
        return None
    lead = _lead_in(a, exit_cue)
    word_end = lead - (exit_cue.time - last_word_end)
    send_from = word_end - min(beat, 0.6)
    if flags.on("planner.move_shaping"):
        shape = shape_for(a, b, exit_cue, entry_cue, bars, "delay_throw")
        echo = Echo(
            delay_seconds=beat * shape.echo_delay_beats,
            feedback=shape.echo_feedback * 0.9,
            wet=shape.echo_wet * 0.95,
            return_highpass_hz=max(shape.fx_return_hp_hz, 350.0),
        )
    else:
        vocal_room = _next_vocal_room_beats(b, entry_cue.time, beat) / 2.0
        echo = Echo(
            delay_seconds=beat,
            feedback=0.18 + 0.24 * vocal_room,
            wet=0.12 + 0.24 * vocal_room,
            return_highpass_hz=350.0,
        )
    return TransitionScript(
        style="delay_throw",
        duration=lead + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + 0.05),
            gain=Curve([(lead - 0.005, 1.0), (lead + 0.015, 0.0)]),
            echo=echo,
            echo_send=Curve(
                [
                    (send_from - 0.02, 0.0),
                    (send_from, 1.0),
                    (word_end + 0.05, 1.0),
                    (word_end + 0.1, 0.0),
                ]
            ),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(lead, entry_cue.time, _AFTER_SECONDS),
            gain=fade_in(lead, lead + 0.015),
        ),
        overlap=(lead, lead + 0.015),
        meta={"cut": lead, "echo_wet": echo.wet, "echo_feedback": echo.feedback},
    )


def reverb_wash(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 2, **options
) -> TransitionScript | None:
    """Only A's last two beats go into the room. A longer send turns a full mix to mud, and the
    listener's note on the first reel was simply that the reverb wasn't nice."""
    beat = a.period
    wash_seconds = beat * 2
    lead = max(a.period * a.beats_per_bar * 2, 3.0)
    if exit_cue.time - lead < 0:
        return None
    fade_time = beat
    if flags.on("planner.move_shaping"):
        shape = shape_for(a, b, exit_cue, entry_cue, bars, "reverb_wash")
        wash = Wash(
            wet=shape.wash_wet,
            decay_seconds=shape.wash_decay_s,
            damping=0.45,
            return_highpass_hz=max(shape.fx_return_hp_hz, 340.0),
        )
    else:
        vocal_room = _next_vocal_room_beats(b, entry_cue.time, beat) / 2.0
        wash = Wash(
            wet=0.18 + 0.18 * vocal_room,
            decay_seconds=1.2 + 0.8 * vocal_room,
            damping=0.45,
            return_highpass_hz=350.0,
        )
    return TransitionScript(
        style="reverb_wash",
        duration=lead + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + fade_time),
            gain=Curve([(lead - 0.01, 1.0), (lead + fade_time, 0.0)]),
            wash=wash,
            wash_send=Curve(
                [
                    (lead - wash_seconds, 0.0),
                    (lead, 1.0),
                    (lead + fade_time, 1.0),
                    (lead + fade_time + 0.05, 0.0),
                ]
            ),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(lead, entry_cue.time, _AFTER_SECONDS),
            gain=fade_in(lead, lead + beat / 2),
        ),
        overlap=(lead, lead + fade_time),
        meta={"cut": lead, "wash_wet": wash.wet, "wash_decay_seconds": wash.decay_seconds},
    )


def drop_swap(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """Fake-out drop swap: ride A right to the phrase boundary with a 1-beat resonant high-pass
    reverb breath, kill A on beat 1, and slam straight into B's drop or chorus."""
    lead = _lead_in(a, exit_cue)
    beat = a.period
    cut = lead
    breath_start = max(0.0, cut - beat)
    b_start = cut - _DECLICK * 1.5
    wash = Wash(wet=0.22, decay_seconds=0.85, damping=0.5, return_highpass_hz=450.0)
    return TransitionScript(
        style="drop_swap",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 0.25, 1.0), (cut + _DECLICK, 0.0)]),
            low=Curve([(breath_start, 1.0), (cut, 0.35)]),
            mid=Curve([(breath_start, 1.0), (cut, 1.2)]),
            high=Curve([(breath_start, 1.0), (cut, 1.25)]),
            highpass=sweep(breath_start, cut, 70.0, 420.0, steps=16),
            wash=wash,
            wash_send=Curve(
                [
                    (max(0.0, breath_start - 0.02), 0.0),
                    (breath_start, 1.0),
                    (cut, 1.0),
                    (cut + 0.02, 0.0),
                ]
            ),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        meta={"cut": cut, "breath_start": breath_start},
    )


def hp_tension_cut(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 2, **options
) -> TransitionScript | None:
    """High-pass tension cut: sweep A's low end away over 1-2 bars with resonant mid/high lift so
    the room feels weightless without losing energy, then snap full-spectrum B in on beat 1."""
    bar_seconds = a.period * a.beats_per_bar
    shaping = flags.on("planner.move_shaping")
    shape = shape_for(a, b, exit_cue, entry_cue, bars, "hp_tension_cut") if shaping else None
    sweep_bars = shape.tension_sweep_bars if shape else max(1, min(int(bars) or 2, 2))
    hp_end = shape.tension_hp_end_hz if shape else 460.0
    lead = max(bar_seconds * 2.0, 3.0)
    if exit_cue.time - lead < 0:
        lead = _lead_in(a, exit_cue)
    cut = lead
    sweep_start = max(0.0, cut - min(bar_seconds * sweep_bars, lead * 0.85))
    b_start = cut - _DECLICK * 1.5
    return TransitionScript(
        style="hp_tension_cut",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 0.25, 1.0), (cut + _DECLICK, 0.0)]),
            low=Curve([(sweep_start, 1.0), (cut, 0.28)]),
            mid=Curve([(sweep_start, 1.0), (cut, 1.25)]),
            high=Curve([(sweep_start, 1.0), (cut, 1.30)]),
            highpass=sweep(sweep_start, cut, 70.0, hp_end, steps=24),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        meta={"cut": cut, "sweep_start": sweep_start, "bars": sweep_bars},
    )


def vinyl_brake(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """Turntable motor-off varispeed power-down over A's final 1-2 beats (drops both pitch and
    speed together via `dsp.vinyl_brake`), landing cleanly on B's downbeat."""
    lead = _lead_in(a, exit_cue)
    beat = a.period
    shaping = flags.on("planner.move_shaping")
    brake_beats = (
        shape_for(a, b, exit_cue, entry_cue, bars, "vinyl_brake").brake_beats if shaping else 2.0
    )
    brake_seconds = min(beat * brake_beats, lead * 0.6)
    if brake_seconds < 0.35:
        return None
    brake_start = lead - brake_seconds
    cut = lead
    b_start = cut - _DECLICK * 1.5
    script = TransitionScript(
        style="vinyl_brake",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 2, 1.0), (cut + _DECLICK, 0.0)]),
            lowpass=sweep(brake_start, cut, 14000.0, 1200.0, steps=16),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        # the brake's window is an effect's setting, so the seam's cache key holds it (audit C14)
        meta={
            "cut": cut,
            "brake_seconds": brake_seconds,
            FX_KEY: {"vinyl_brake": {"start": brake_start, "end": cut}},
        },
    )
    return require(script, "vinyl_brake")


def loop_roll_build(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """Classic club loop-roll build: tightens A's final bar into 1/2 -> 1/4 -> 1/8 (or 1/4 at
    fast DnB BPMs so it doesn't buzz) repeats with a resonant rising high-pass sweep."""
    beat = a.period
    bar = beat * a.beats_per_bar
    lead = max(bar * 2.0, 3.0)
    if exit_cue.time < lead or beat < 0.25:
        return None
    cut = lead
    roll_start = cut - bar
    src_roll = exit_cue.time - bar
    if src_roll < 0:
        return None
    taper = 0.006
    shaping = flags.on("planner.move_shaping")
    fast_bpm = (
        shaping
        and shape_for(a, b, exit_cue, entry_cue, bars, "loop_roll_build").roll_min_subdiv <= 4
    )
    if fast_bpm:
        slices: tuple[tuple[float, float, float, float, float], ...] = (
            (0.0, 2.0 * beat, 70.0, 240.0, 1.12),
            (2.0 * beat, 1.0 * beat, 240.0, 400.0, 1.20),
            (3.0 * beat, 1.0 * beat, 400.0, 560.0, 1.26),
        )
    else:
        slices = (
            (0.0, 2.0 * beat, 70.0, 220.0, 1.1),
            (2.0 * beat, 1.0 * beat, 220.0, 360.0, 1.18),
            (3.0 * beat, 0.5 * beat, 360.0, 480.0, 1.24),
            (3.5 * beat, 0.5 * beat, 480.0, 580.0, 1.28),
        )
    extras: list[Part] = []
    for offset, dur, hp_from, hp_to, lift in slices:
        t0 = roll_start + offset
        t1 = t0 + dur
        extras.append(
            Part(
                song=a,
                warp=Warp.identity(t0, src_roll, dur + taper),
                gain=Curve(
                    [
                        (t0, 0.0),
                        (t0 + taper, 1.0),
                        (max(t0 + taper, t1 - taper), 1.0),
                        (t1 + taper, 0.0),
                    ]
                ),
                mid=Curve.constant(lift),
                high=Curve.constant(lift + 0.05),
                highpass=sweep(t0, t1, hp_from, hp_to, steps=12),
            )
        )
    b_start = cut - _DECLICK * 1.5
    return TransitionScript(
        style="loop_roll_build",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, roll_start + taper),
            gain=Curve([(roll_start - taper, 1.0), (roll_start + taper, 0.0)]),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        extras=extras,
        meta={"cut": cut, "roll_start": roll_start, "slices": len(extras)},
    )
