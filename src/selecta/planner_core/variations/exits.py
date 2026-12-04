"""Variations of the moves with no beatmatching: backspin, vinyl brake, reverse swell, echo out,
delay throw, reverb wash, filter drop, loop roll and drop swap (docs/research/move-variations.md,
section 2).

Every chooser lists today's choice first in each dimension (`standard=True`), then the others,
each with the evidence the pair's facts give it. Evidence comes in three strengths: `STRONG` for a
fact that decides the choice on its own, `CLEAR` for a good reason, `SOME` for a nudge; a fact
against a choice counts the same amounts below zero.
"""

from __future__ import annotations

from selecta import flags
from selecta.planner_core.variations import Choice, Variation, compose
from selecta.planner_core.variations.moment import Moment

STRONG = 0.3
CLEAR = 0.2
SOME = 0.1

FALLING = -0.05
"""A's energy trend below this: A is falling away into its exit."""
RISING_LIFT = 0.05
"""B comes in at least this much harder than A is playing."""
CALMER = -0.04
"""B comes in at least this much softer."""
LOUD_END = 0.65
"""A's last bars at least this energetic are hitting hard."""
SINGING = 0.5
"""Vocal activity at or above this: someone is singing."""
QUIET_VOICE = 0.3
SOON = 0.4
"""B's runway under this: B sings within about a beat."""
ROOMY = 0.9
"""B's runway at or above this: two beats or more before B sings."""
BRIGHT_HZ = 2600.0
DARK_HZ = 1400.0
HEAVY_SUB = 0.55


# ---------------------------------------------------------------- backspin


def backspin(m: Moment) -> Variation:
    """A spin's length, how hard it is thrown, a hand dragging the record first, and where B
    lands. A fast song into a drop: a short, hard rip; a big jump into something calmer: a long
    spin; A ending on a voice or falling away: the record dragged and thrown gently, so the voice
    reads backwards; B starting a line on its pickup: land on the pickup."""
    hit = m.into_hit and m.bpm_a >= 118.0
    falling = m.a_trend < FALLING
    voiced = m.a_sings_end >= SINGING
    length = [
        Choice("one", {"spin_beats": 1.0}, standard=True),
        Choice(
            "half",
            {"spin_beats": 0.5},
            "a quick half-beat rip",
            (CLEAR if hit else 0.0)
            + (SOME if m.bpm_a >= 135.0 else 0.0)
            - (CLEAR if falling else 0.0)
            - (SOME if voiced else 0.0),
        ),
        Choice(
            "two",
            {"spin_beats": 2.0},
            "a long two-beat spin",
            (CLEAR if m.big_jump and m.lift < 0.0 else 0.0)
            + (SOME if falling else 0.0)
            + (SOME if m.bpm_a >= 128.0 else 0.0)
            - (CLEAR if hit and m.lift > RISING_LIFT else 0.0)
            - (STRONG if 2.0 * m.beat_a > 1.4 else 0.0),
        ),
    ]
    throw = [
        Choice("thrown", {"throw": 3.0}, standard=True),
        Choice(
            "hard",
            {"throw": 5.0},
            "a hard throw",
            (CLEAR if m.a_energy >= LOUD_END and m.a_sings_end < QUIET_VOICE else 0.0)
            + (SOME if hit else 0.0)
            - (CLEAR if voiced else 0.0),
        ),
        Choice(
            "gentle",
            {"throw": 2.0},
            "a gentle throw",
            (CLEAR if voiced else 0.0) + (SOME if falling else 0.0) - (SOME if hit else 0.0),
        ),
    ]
    drag = [
        Choice("thrown-straight", {"drag": 0.0}, standard=True),
        Choice(
            "dragged",
            {"drag": 0.3},
            "the record dragged to a stop first",
            (CLEAR if voiced else 0.0)
            + (CLEAR if falling else 0.0)
            + (SOME if m.outro else 0.0)
            - (STRONG if hit else 0.0),
        ),
    ]
    landing = [Choice("on-the-one", {"pickup_beats": 0.0}, standard=True)]
    if m.b_pickup is not None:
        landing.append(
            Choice(
                "pickup",
                {"pickup_beats": m.b_pickup},
                "landing on the next song's pickup",
                STRONG,
            )
        )
    return compose("backspin", [length, throw, drag, landing], "backspin")


# ---------------------------------------------------------------- vinyl brake

BRAKE_CURVES = {
    "motor": (2.0, 0.08),
    "hand": (1.0, 0.04),
    "slow": (3.0, 0.08),
}
"""Each stop curve's power and the speed it ends at (`dsp.vinyl_brake`): speed falls as
`1 - (1 - floor) * u ** power`. "motor" is today's brake."""


def standard_brake_beats(bpm: float) -> float:
    """Today's brake length (`shaping.shape_for` with shaping on, else two beats)."""
    from selecta.planner_core.shaping import brake_beats_for

    return brake_beats_for(bpm) if flags.on("planner.move_shaping") else 2.0


def vinyl_brake(m: Moment) -> Variation:
    """A brake's length (in seconds that suit the moment), how the record stops, and how dark the
    filter closes. Into a drop: short and sharp, like a hand on the platter; out of an outro or a
    falling song: a long power-down, holding speed then falling late, darker."""
    hit = m.into_hit
    winding = m.outro or m.a_trend < FALLING
    target = 0.55 if hit else (1.4 if winding else 0.9)

    def near(beats: float) -> float:
        seconds = beats * m.beat_a
        return -STRONG * min(abs(seconds - target) / target, 1.5)

    standard = standard_brake_beats(m.bpm_a)
    lengths = [Choice("shaped", {"brake_beats": None}, standard=True, evidence=near(standard))]
    for beats, key, words in ((1.0, "one", "a one-beat brake"), (2.0, "two", "a two-beat brake")):
        if beats != standard:
            # into a drop a brake is short and sharp, a hand slapped on the platter
            sharp = CLEAR if beats == 1.0 and hit else 0.0
            lengths.append(Choice(key, {"brake_beats": beats}, words, near(beats) + sharp))
    lengths.append(
        Choice(
            "bar",
            {"brake_beats": 4.0},
            "a whole bar's power-down",
            near(4.0) + (SOME if winding and not hit else 0.0) - (STRONG if hit else 0.0),
        )
    )
    curve = [
        Choice("motor", {"curve": "motor"}, standard=True),
        Choice(
            "hand",
            {"curve": "hand"},
            "stopped by hand",
            (STRONG if hit and m.lift >= 0.0 else 0.0)
            + (SOME if m.bpm_a >= 125.0 else 0.0)
            - (CLEAR if m.outro else 0.0),
        ),
        Choice(
            "slow",
            {"curve": "slow"},
            "a slow motor that holds, then falls",
            (STRONG if winding else 0.0)
            + (SOME if m.bpm_a < 100.0 else 0.0)
            - (CLEAR if hit else 0.0),
        ),
    ]
    tone = [
        Choice("open", {"lowpass_to": 1200.0}, standard=True),
        Choice(
            "dark",
            {"lowpass_to": 500.0},
            "closing darker",
            (CLEAR if winding else 0.0)
            + (SOME if m.a_bright < DARK_HZ else 0.0)
            - (CLEAR if hit else 0.0),
        ),
    ]
    return compose("vinyl_brake", [lengths, curve, tone], "brake")


# ---------------------------------------------------------------- reverse swell


def reverse_reverb(m: Moment) -> Variation:
    """How long B's reversed beat swells, how much of B is reversed, the room's colour, and how
    far A makes room. A kick-heavy drop: a short, dark reversed hit; B's voice on the landing: a
    longer, airy swell; a slow B, whose bar outlasts the two-second swell: half a bar."""
    drop = m.b_kind == "drop" or (m.b_hits and m.b_low >= 0.35 and m.b_sings_in < QUIET_VOICE)
    voice = m.b_sings_in >= SINGING or m.b_runway < SOON
    rise = [
        Choice("bar", {"rise_share": 0.9}, standard=True),
        Choice(
            "half-bar",
            {"rise_share": 0.45},
            "a short swell over half a bar",
            (STRONG if m.bar_b > 2.1 else 0.0) + (SOME if drop else 0.0) - (SOME if voice else 0.0),
        ),
    ]
    source = [
        Choice("one-beat", {"source_beats": 1.0}, standard=True),
        Choice(
            "half-beat",
            {"source_beats": 0.5},
            "a reversed kick",
            (CLEAR if drop else 0.0) - (CLEAR if voice else 0.0),
        ),
        Choice(
            "two-beats",
            {"source_beats": 2.0},
            "swelling from two beats of the next song",
            (CLEAR if voice else 0.0)
            + (SOME if m.b_energy < 0.45 else 0.0)
            - (CLEAR if drop else 0.0),
        ),
    ]
    tone = [
        Choice("room", {"damping": 0.45, "return_hz": 400.0}, standard=True),
        Choice(
            "dark",
            {"damping": 0.6, "return_hz": 250.0},
            "a dark room",
            (CLEAR if drop else 0.0)
            + (SOME if m.b_bright < DARK_HZ + 100.0 else 0.0)
            - (SOME if voice else 0.0),
        ),
        Choice(
            "airy",
            {"damping": 0.3, "return_hz": 650.0},
            "an airy room",
            (CLEAR if voice else 0.0)
            + (SOME if m.b_bright >= BRIGHT_HZ else 0.0)
            - (SOME if drop else 0.0),
        ),
    ]
    room = [
        Choice("eased", {"room_mids": 0.7, "room_highs": 0.6}, standard=True),
        Choice(
            "deep",
            {"room_mids": 0.5, "room_highs": 0.4},
            "the first song stepping back further",
            (CLEAR if m.a_energy >= 0.7 else 0.0)
            + (SOME if m.a_bright >= BRIGHT_HZ else 0.0)
            - (SOME if m.a_sings_end >= SINGING else 0.0),
        ),
    ]
    return compose("reverse_reverb", [rise, source, tone, room], "swell")


# ---------------------------------------------------------------- echo out and delay throw


def standard_echo_beats(m: Moment) -> float:
    """Today's echo time in beats (`shaping.shape_for` with shaping on, else one beat)."""
    from selecta.planner_core.shaping import echo_beats_for

    return echo_beats_for(m.bpm_a, m.b_runway) if flags.on("planner.move_shaping") else 1.0


ECHO_TIMES = (
    (0.5, "half", "a half-beat echo"),
    (0.75, "dotted", "a dotted echo"),
    (1.0, "beat", "a one-beat echo"),
    (2.0, "two", "a two-beat echo"),
)


def _echo_times(m: Moment, slowest: float = 2.0) -> list[Choice]:
    standard = standard_echo_beats(m)
    found = [Choice("shaped", {"echo_beats": None}, standard=True)]
    for beats, key, words in ECHO_TIMES:
        if beats == standard or beats > slowest:
            continue
        seconds = beats * m.beat_a
        evidence = -STRONG if not 0.18 <= seconds <= 1.3 else 0.0
        if beats == 0.5:
            evidence += (CLEAR if m.bpm_a >= 135.0 else 0.0) + (SOME if m.b_runway < SOON else 0.0)
        elif beats == 0.75:
            evidence += (CLEAR if 108.0 <= m.bpm_a <= 132.0 and m.b_runway >= 0.65 else 0.0) + (
                SOME if m.a_energy >= LOUD_END else 0.0
            )
        elif beats == 1.0:
            evidence += CLEAR if m.bpm_a < 100.0 else 0.0
        else:
            evidence += (
                (CLEAR if m.bpm_a < 100.0 and m.b_runway >= ROOMY else 0.0)
                + (SOME if m.a_trend < FALLING else 0.0)
                - (CLEAR if m.b_runway < 0.65 else 0.0)
            )
        found.append(Choice(key, {"echo_beats": beats}, words, evidence))
    return found


def _tails(m: Moment) -> list[Choice]:
    return [
        Choice("shaped-tail", {"tail": "shaped"}, standard=True),
        Choice(
            "short",
            {"tail": "short"},
            "a short tail",
            (STRONG if m.b_runway < SOON else 0.0) + (SOME if m.lift > RISING_LIFT else 0.0),
        ),
        Choice(
            "long",
            {"tail": "long"},
            "a long ringing tail",
            (STRONG if m.b_runway >= ROOMY and (m.a_trend < FALLING or m.lift < 0.0) else 0.0)
            - (STRONG if m.b_runway < 0.5 else 0.0),
        ),
    ]


def echo_out(m: Moment) -> Variation:
    """An echo's time, its tail, what of A goes into it, and its colour. Tempo sets the time; how
    soon B sings sets the tail; A's last line ending at the exit is what to send; a heavy sub in
    B wants a thin return, a bright A darker repeats."""
    line_ends = m.a_line_start is not None and m.a_sings_end >= QUIET_VOICE
    send = [
        Choice("last-beat", {"send": "beat"}, standard=True),
        Choice(
            "half-bar",
            {"send": "half_bar"},
            "echoing the last half bar",
            (CLEAR if m.a_sings_end < QUIET_VOICE and m.a_energy >= 0.6 else 0.0)
            - (SOME if line_ends else 0.0),
        ),
    ]
    if line_ends:
        send.append(Choice("word", {"send": "word"}, "echoing the last word", STRONG))
    colour = [
        Choice("plain", {"colour": "standard"}, standard=True),
        Choice(
            "thin",
            {"colour": "thin"},
            "a thin echo",
            CLEAR if m.b_sub >= 0.6 or m.b_low >= 0.4 else 0.0,
        ),
        Choice(
            "dark",
            {"colour": "dark"},
            "dark tape repeats",
            (CLEAR if m.a_bright >= BRIGHT_HZ else 0.0) + (SOME if m.a_trend < FALLING else 0.0),
        ),
    ]
    return compose("echo_out", [_echo_times(m), _tails(m), send, colour], "echo")


def delay_throw(m: Moment) -> Variation:
    """A throw's time, its repeats, and how much of the line it catches. A short line with room
    after it: catch more and let it ring; B singing soon: few repeats."""
    repeats = [
        Choice("shaped-repeats", {"repeats": "shaped"}, standard=True),
        Choice("few", {"repeats": "few"}, "a few repeats", STRONG if m.b_runway < SOON else 0.0),
        Choice(
            "many",
            {"repeats": "many"},
            "many repeats",
            (STRONG if m.b_runway >= ROOMY else 0.0) - (STRONG if m.b_runway < 0.5 else 0.0),
        ),
    ]
    catch = [
        Choice("last-word", {"send": "word"}, standard=True),
        Choice(
            "longer",
            {"send": "long"},
            "catching the last two words",
            (CLEAR if m.a_sings_end < SINGING and m.b_runway >= 0.65 else 0.0)
            - (SOME if m.bpm_a >= 140.0 else 0.0),
        ),
    ]
    return compose("delay_throw", [_echo_times(m, slowest=1.0), repeats, catch], "throw")


# ---------------------------------------------------------------- reverb wash


def reverb_wash(m: Moment) -> Variation:
    """A wash's room size, how much of A goes in, and how bright it is. A big jump or a song
    falling away: a hall and a longer send; B singing soon: a small room and a short send."""
    soon = m.b_runway < SOON
    size = [
        Choice("shaped", {"decay": None}, standard=True),
        Choice(
            "room",
            {"decay": 1.0},
            "a small room",
            (STRONG if soon else 0.0) + (SOME if m.lift > RISING_LIFT else 0.0),
        ),
        Choice(
            "hall",
            {"decay": 2.6},
            "a big hall",
            (CLEAR if m.big_jump else 0.0)
            + (SOME if m.a_trend < FALLING or m.lift < -RISING_LIFT else 0.0)
            - (STRONG if soon else 0.0),
        ),
    ]
    send = [
        Choice("two-beats", {"send_beats": 2.0}, standard=True),
        Choice(
            "one-beat", {"send_beats": 1.0}, "washing only the last beat", CLEAR if soon else 0.0
        ),
        Choice(
            "bar",
            {"send_beats": 4.0},
            "washing the whole last bar",
            (CLEAR if m.a_trend < FALLING and m.b_runway >= 0.65 else 0.0)
            - (CLEAR if soon else 0.0),
        ),
    ]
    tone = [
        Choice("even", {"damping": 0.45}, standard=True),
        Choice(
            "darker", {"damping": 0.6}, "a darker room", CLEAR if m.a_bright >= BRIGHT_HZ else 0.0
        ),
        Choice(
            "brighter", {"damping": 0.3}, "a brighter room", CLEAR if m.a_bright < DARK_HZ else 0.0
        ),
    ]
    return compose("reverb_wash", [size, send, tone], "wash")


# ---------------------------------------------------------------- filter drop, roll, drop swap


def hp_tension_cut(m: Moment) -> Variation:
    """A filter drop's length and its band lift. An 8-bar phrase end with no voice into a much
    harder B: a four-bar build reaching higher; a bright or sung A: no lift, which turns harsh."""
    build = m.phrase_line and m.a_sings_end < QUIET_VOICE and m.lift >= 0.08
    sweep = [
        Choice("shaped", {"sweep_bars": None, "top_hz": None}, standard=True),
        Choice(
            "four-bars",
            {"sweep_bars": 4, "top_hz": 900.0},
            "a four-bar build",
            (STRONG if build else 0.0) - (STRONG if m.a_sings_end >= SINGING else 0.0),
        ),
        Choice(
            "one-bar",
            {"sweep_bars": 1, "top_hz": None},
            "a one-bar build",
            (CLEAR if m.lift < 0.0 else 0.0) + (SOME if m.bpm_a >= 140.0 else 0.0),
        ),
    ]
    lift = [
        Choice("lifted", {"lift": 1.0}, standard=True),
        Choice(
            "clean",
            {"lift": 0.0},
            "no band lift",
            STRONG if m.a_bright >= BRIGHT_HZ or m.a_sings_end >= SINGING else 0.0,
        ),
    ]
    return compose("hp_tension_cut", [sweep, lift], "filter drop")


def loop_roll_build(m: Moment) -> Variation:
    """A roll's pattern. A slow song or a voice in A's last bar: slower halves, so words stay
    whole; a big drop into a harder B: a two-bar roll."""
    roll = [
        Choice("halves", {"roll": "standard"}, standard=True),
        Choice(
            "slower",
            {"roll": "slower"},
            "slower repeats",
            (STRONG if m.bpm_a < 100.0 else 0.0)
            + (CLEAR if m.a_sings_end >= SINGING else 0.0)
            - (CLEAR if m.bpm_a >= 130.0 else 0.0),
        ),
        Choice(
            "two-bar",
            {"roll": "two_bar"},
            "a two-bar roll",
            (STRONG if m.b_kind == "drop" and m.lift >= 0.08 else 0.0)
            - (STRONG if m.a_sings_end >= SINGING else 0.0),
        ),
    ]
    return compose("loop_roll_build", [roll], "roll")


def drop_swap(m: Moment) -> Variation:
    """The breath before the slam: how long, and through a room or dry."""
    breath = [
        Choice("one-beat", {"breath_beats": 1.0}, standard=True),
        Choice(
            "half-beat",
            {"breath_beats": 0.5},
            "a half-beat breath",
            (STRONG if m.bpm_a < 100.0 else 0.0) + (SOME if m.lift < 0.0 else 0.0),
        ),
        Choice(
            "two-beats",
            {"breath_beats": 2.0},
            "a two-beat breath",
            (STRONG if m.bpm_a >= 125.0 and m.b_kind == "drop" and m.lift >= RISING_LIFT else 0.0)
            - (STRONG if m.bpm_a < 100.0 else 0.0),
        ),
    ]
    sound = [
        Choice("room", {"breath": "room"}, standard=True),
        Choice(
            "dry",
            {"breath": "dry"},
            "a dry filter breath",
            (STRONG if m.a_energy >= 0.7 and m.a_sings_end < QUIET_VOICE else 0.0)
            - (CLEAR if m.a_sings_end >= SINGING else 0.0),
        ),
    ]
    return compose("drop_swap", [breath, sound], "drop swap")


__all__ = [
    "BRAKE_CURVES",
    "backspin",
    "delay_throw",
    "drop_swap",
    "echo_out",
    "hp_tension_cut",
    "loop_roll_build",
    "reverb_wash",
    "reverse_reverb",
    "standard_brake_beats",
    "standard_echo_beats",
    "vinyl_brake",
]
