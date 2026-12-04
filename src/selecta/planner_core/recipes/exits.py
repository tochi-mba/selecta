"""Moves with no beatmatching, so they work across a tempo or key gap.

These are how open-format DJs jump, and they only work with a musical reason and no dead air. The
first listening reel rated every one of them badly: one left a full second of near silence, and
most landed on a quiet intro. So B always lands on A's next beat with the tail still ringing, and
never into a hole. Where B enters is the planner's job.
"""

from __future__ import annotations

from dataclasses import replace

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import variations
from selecta.planner_core.shaping import shape_for
from selecta.planner_core.variations.exits import BRAKE_CURVES
from selecta.planner_core.variations.moment import last_line_end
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


SHORTER_TAIL = 0.12
LONGER_TAIL = 0.15
LEAST_FEEDBACK, MOST_FEEDBACK = 0.12, 0.68
THIN_RETURN_HZ = 650.0
DARK_DAMP_HZ = 3200.0
"""How an echo's variations move it (`variations.exits.echo_out`, `delay_throw`): a short tail or
few repeats take `SHORTER_TAIL` off its feedback, a long one or many add `LONGER_TAIL`, within
the two bounds; a thin echo returns above `THIN_RETURN_HZ`, a dark one damps its repeats above
`DARK_DAMP_HZ` like tape."""


def _varied_echo(echo: Echo, beat: float, varied: variations.Variation) -> Echo:
    """`echo` with the time, tail and colour `varied` chose; as it was where they are today's."""
    beats = varied.get("echo_beats")
    if beats is not None:
        echo = replace(echo, delay_seconds=beat * float(beats))
    tail = varied.get("tail", varied.get("repeats", "shaped"))
    if tail in {"short", "few"}:
        echo = replace(echo, feedback=max(LEAST_FEEDBACK, echo.feedback - SHORTER_TAIL))
    elif tail in {"long", "many"}:
        echo = replace(echo, feedback=min(MOST_FEEDBACK, echo.feedback + LONGER_TAIL))
    colour = varied.get("colour", "standard")
    if colour == "thin":
        echo = replace(echo, return_highpass_hz=max(echo.return_highpass_hz, THIN_RETURN_HZ))
    elif colour == "dark":
        echo = replace(echo, damp_lowpass_hz=DARK_DAMP_HZ)
    return echo


def _word_send(a: SongInfo, exit_cue: Cue, lead: float, catch: float) -> Curve | None:
    """An echo send that catches A's last word (its last line's end, `catch` seconds of it),
    or None without a line ending at the exit."""
    ends = last_line_end(a, exit_cue)
    if ends is None:
        return None
    word_end = lead - (exit_cue.time - ends)
    send_from = word_end - catch
    if send_from - 0.02 <= 0.0:
        return None
    return Curve(
        [(send_from - 0.02, 0.0), (send_from, 1.0), (word_end + 0.05, 1.0), (word_end + 0.1, 0.0)]
    )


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
    send = Curve([(send_from - 0.02, 0.0), (send_from, 1.0), (lead, 1.0), (lead + 0.02, 0.0)])
    varied = variations.choose("echo_out", a, b, exit_cue, entry_cue, bars)
    if varied is not None:
        echo = _varied_echo(echo, beat, varied)
        if varied["send"] == "half_bar" and lead - 2.0 * beat - 0.02 > 0.0:
            send_from = lead - 2.0 * beat
            send = Curve(
                [(send_from - 0.02, 0.0), (send_from, 1.0), (lead, 1.0), (lead + 0.02, 0.0)]
            )
        elif varied["send"] == "word":
            send = _word_send(a, exit_cue, lead, min(beat, 0.6)) or send
    return TransitionScript(
        style="echo_out",
        duration=lead + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + 0.05),
            gain=Curve([(lead - 0.005, 1.0), (lead + 0.02, 0.0)]),
            echo=echo,
            echo_send=send,
        ),
        b=Part(
            song=b,
            warp=Warp.identity(lead, entry_cue.time, _AFTER_SECONDS),
            gain=fade_in(lead, lead + 0.02),
        ),
        overlap=(lead, lead + 0.02),
        meta=variations.recorded(
            {"cut": lead, "b_at": lead, "echo_wet": echo.wet, "echo_feedback": echo.feedback},
            varied,
        ),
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
    varied = variations.choose("delay_throw", a, b, exit_cue, entry_cue, bars)
    catch = min(beat, 0.6)
    if varied is not None and varied["send"] == "long" and word_end - min(2.0 * beat, 1.2) > 0.05:
        catch = min(2.0 * beat, 1.2)
    send_from = word_end - catch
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
    if varied is not None:
        echo = _varied_echo(echo, beat, varied)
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
        meta=variations.recorded(
            {"cut": lead, "echo_wet": echo.wet, "echo_feedback": echo.feedback}, varied
        ),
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
    varied = variations.choose("reverb_wash", a, b, exit_cue, entry_cue, bars)
    if varied is not None:
        wash_seconds = beat * float(varied["send_beats"])
        wash = replace(wash, damping=float(varied["damping"]))
        if varied["decay"] is not None:
            wash = replace(wash, decay_seconds=float(varied["decay"]))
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
        meta=variations.recorded(
            {"cut": lead, "wash_wet": wash.wet, "wash_decay_seconds": wash.decay_seconds}, varied
        ),
    )


def drop_swap(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """Fake-out drop swap: ride A right to the phrase boundary with a 1-beat resonant high-pass
    reverb breath, kill A on beat 1, and slam straight into B's drop or chorus."""
    lead = _lead_in(a, exit_cue)
    beat = a.period
    cut = lead
    varied = variations.choose("drop_swap", a, b, exit_cue, entry_cue, bars)
    breath_start = max(0.0, cut - beat * (1.0 if varied is None else varied["breath_beats"]))
    b_start = cut - _DECLICK * 1.5
    wash: Wash | None = Wash(wet=0.22, decay_seconds=0.85, damping=0.5, return_highpass_hz=450.0)
    wash_send: Curve | None = Curve(
        [
            (max(0.0, breath_start - 0.02), 0.0),
            (breath_start, 1.0),
            (cut, 1.0),
            (cut + 0.02, 0.0),
        ]
    )
    if varied is not None and varied["breath"] == "dry":
        wash, wash_send = None, None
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
            wash_send=wash_send,
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        meta=variations.recorded({"cut": cut, "breath_start": breath_start}, varied),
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
    varied = variations.choose("hp_tension_cut", a, b, exit_cue, entry_cue, bars)
    if varied is not None and varied["sweep_bars"] is not None:
        longer = max(bar_seconds * (int(varied["sweep_bars"]) + 0.5), lead)
        if exit_cue.time - longer >= 0:
            sweep_bars, lead = int(varied["sweep_bars"]), longer
            hp_end = float(varied["top_hz"]) if varied["top_hz"] is not None else hp_end
        else:
            varied = None  # the longer build doesn't fit before the exit: today's, as recorded
    lift = 1.0 if varied is None else float(varied["lift"])
    if exit_cue.time - lead < 0:
        lead = _lead_in(a, exit_cue)
    cut = lead
    sweep_start = max(0.0, cut - min(bar_seconds * sweep_bars, lead * 0.85))
    mid_end = 1.25 if lift >= 1.0 else 1.0 + 0.25 * lift
    high_end = 1.30 if lift >= 1.0 else 1.0 + 0.30 * lift
    b_start = cut - _DECLICK * 1.5
    return TransitionScript(
        style="hp_tension_cut",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 0.25, 1.0), (cut + _DECLICK, 0.0)]),
            low=Curve([(sweep_start, 1.0), (cut, 0.28)]),
            mid=Curve([(sweep_start, 1.0), (cut, mid_end)]),
            high=Curve([(sweep_start, 1.0), (cut, high_end)]),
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
        meta=variations.recorded(
            {"cut": cut, "sweep_start": sweep_start, "bars": sweep_bars}, varied
        ),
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
    varied = variations.choose("vinyl_brake", a, b, exit_cue, entry_cue, bars)
    if varied is not None and varied["brake_beats"] is not None:
        if min(beat * float(varied["brake_beats"]), lead * 0.6) >= 0.35:
            brake_beats = float(varied["brake_beats"])
        else:
            varied = None
    brake_seconds = min(beat * brake_beats, lead * 0.6)
    if brake_seconds < 0.35:
        return None
    brake_start = lead - brake_seconds
    cut = lead
    brake: dict = {"start": brake_start, "end": cut}
    curve = "motor" if varied is None else str(varied["curve"])
    if curve != "motor":
        brake["power"], brake["floor"] = BRAKE_CURVES[curve]
    lowpass_to = 1200.0 if varied is None else float(varied["lowpass_to"])
    b_start = cut - _DECLICK * 1.5
    script = TransitionScript(
        style="vinyl_brake",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 2, 1.0), (cut + _DECLICK, 0.0)]),
            lowpass=sweep(brake_start, cut, 14000.0, lowpass_to, steps=16),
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
        meta=variations.recorded(
            {"cut": cut, "brake_seconds": brake_seconds, FX_KEY: {"vinyl_brake": brake}}, varied
        ),
    )
    if curve != "motor":
        require(script, "brake_curve")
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
    varied = variations.choose("loop_roll_build", a, b, exit_cue, entry_cue, bars)
    roll = "standard" if varied is None else str(varied["roll"])
    if roll == "two_bar" and exit_cue.time < max(bar * 3.0, 3.0):
        roll, varied = "standard", None
    roll_bars = 2 if roll == "two_bar" else 1
    if roll == "two_bar":
        lead = max(bar * 3.0, 3.0)
    cut = lead
    roll_start = cut - roll_bars * bar
    src_roll = exit_cue.time - roll_bars * bar
    if src_roll < 0:
        return None
    taper = 0.006
    shaping = flags.on("planner.move_shaping")
    fast_bpm = roll == "slower" or (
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
    if roll == "two_bar":
        # a bar of half-bar repeats first, the filter only starting to rise, then the roll
        slices = (
            (0.0, 2.0 * beat, 30.0, 50.0, 1.03),
            (2.0 * beat, 2.0 * beat, 50.0, 70.0, 1.06),
            *(
                (offset + bar, dur, hp_from, hp_to, lift)
                for offset, dur, hp_from, hp_to, lift in slices
            ),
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
        meta=variations.recorded(
            {"cut": cut, "roll_start": roll_start, "slices": len(extras)}, varied
        ),
    )
