"""TransitionScript: a transition described as data.

A recipe is a small function that returns one of these. One `render` plays any script and the
audit can measure any result, so adding a style never touches the engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.render.sources import SongFacts, SourceRef


class Curve:
    """A value that changes over output time, defined by points and interpolated linearly."""

    def __init__(self, points: list[tuple[float, float]]):
        ordered = sorted(points, key=lambda p: p[0])
        self.times = np.array([p[0] for p in ordered], dtype=np.float64)
        self.values = np.array([p[1] for p in ordered], dtype=np.float64)

    @classmethod
    def constant(cls, value: float) -> Curve:
        return cls([(0.0, value)])

    def sample(self, count: int, sample_rate: int) -> np.ndarray:
        times = np.arange(count, dtype=np.float64) / sample_rate
        return np.interp(times, self.times, self.values).astype(np.float32)

    def is_constant(self, value: float) -> bool:
        return bool(np.all(np.abs(self.values - value) < 1e-9))

    def _sides(self, time: float) -> tuple[float, float]:
        """The value just before and just after `time`: equal except where the curve jumps, with
        two points at one time."""
        first = int(np.searchsorted(self.times, time, side="left"))
        last = int(np.searchsorted(self.times, time, side="right"))
        if last - first >= 2:
            return float(self.values[first]), float(self.values[last - 1])
        value = float(np.interp(time, self.times, self.values))
        return value, value


def product(*curves: Curve) -> Curve:
    """The curves multiplied together, so a finishing pass (`planner_core.finish`) scales what a
    recipe drew instead of replacing it. Exact at every point any of them names, a jump included;
    between those points it is linear, as every curve is."""
    if not curves:
        return Curve.constant(1.0)
    if len(curves) == 1:
        return Curve(list(zip(curves[0].times.tolist(), curves[0].values.tolist(), strict=True)))
    times = np.unique(np.concatenate([curve.times for curve in curves]))
    points: list[tuple[float, float]] = []
    for time in times.tolist():
        before, after = 1.0, 1.0
        for curve in curves:
            left, right = curve._sides(time)
            before *= left
            after *= right
        points.append((time, before))
        if after != before:
            points.append((time, after))
    return Curve(points)


def fade_in(start: float, end: float, steps: int = 48) -> Curve:
    """Equal power rise, for joining two different songs."""
    points = [(start - 1e-6, 0.0)]
    for i in range(steps + 1):
        x = i / steps
        points.append((start + (end - start) * x, float(np.sin(x * np.pi / 2))))
    return Curve(points)


def fade_out(start: float, end: float, steps: int = 48) -> Curve:
    points = []
    for i in range(steps + 1):
        x = i / steps
        points.append((start + (end - start) * x, float(np.cos(x * np.pi / 2))))
    points.append((end + 1e-6, 0.0))
    return Curve(points)


def step(time: float, before: float, after: float, ramp: float = 0.01) -> Curve:
    return Curve([(time - ramp / 2, before), (time + ramp / 2, after)])


def sweep(start: float, end: float, from_hz: float, to_hz: float, steps: int = 48) -> Curve:
    """A filter move: logarithmic in frequency, linear in time."""
    points = []
    for i in range(steps + 1):
        x = i / steps
        frequency = from_hz * (to_hz / from_hz) ** x
        points.append((start + (end - start) * x, frequency))
    return Curve(points)


@dataclass
class Warp:
    """Maps output time to source time, piecewise linear between matched points."""

    output: np.ndarray
    source: np.ndarray

    def __post_init__(self) -> None:
        self.output = np.asarray(self.output, dtype=np.float64)
        self.source = np.asarray(self.source, dtype=np.float64)

    @classmethod
    def identity(cls, output_start: float, source_start: float, duration: float) -> Warp:
        return cls(
            np.array([output_start, output_start + duration]),
            np.array([source_start, source_start + duration]),
        )

    @property
    def is_identity(self) -> bool:
        dt = np.diff(self.output)
        ds = np.diff(self.source)
        return bool(np.all(np.abs(ds / dt - 1.0) < 2e-4))

    @property
    def max_stretch(self) -> float:
        """The largest tempo change this warp asks for, as a fraction."""
        return float(np.max(np.abs(np.diff(self.source) / np.diff(self.output) - 1.0)))

    def trimmed(self, start: float, end: float) -> Warp:
        """The same mapping, covering only this stretch of output time."""
        inside = (self.output > start) & (self.output < end)
        output = np.concatenate(([start], self.output[inside], [end]))
        return Warp(output, np.interp(output, self.output, self.source))

    def source_at(self, time: np.ndarray | float) -> np.ndarray | float:
        return np.interp(time, self.output, self.source)

    def output_at(self, time: np.ndarray | float) -> np.ndarray | float:
        return np.interp(time, self.source, self.output)


@dataclass
class Echo:
    delay_seconds: float
    feedback: float = 0.6
    wet: float = 0.35
    return_highpass_hz: float = 250.0
    damp_lowpass_hz: float = 6000.0


@dataclass
class Wash:
    wet: float = 0.38
    decay_seconds: float = 2.2
    damping: float = 0.45
    return_highpass_hz: float = 350.0


@dataclass
class KeyMove:
    """A part played some semitones away from its own key (pitch only: its timing is the warp's),
    from its first sample until output second `back`, where it is back in its own key. The step back
    is an equal-power crossfade `fade` seconds long that ends on `back`, from the moved audio to the
    part as it plays unmoved, so everything after `back` is exactly what plays without the move
    (`render.engine`). The key-moved blend (`planner_core.recipes.key_move`) is its only user."""

    semitones: float
    back: float
    fade: float = 0.04


@dataclass
class LowDuck:
    """A's band below 200 Hz dipped on each of B's kicks while the two overlap (`render.low_duck`,
    `planner_core.low_duck`, played by `render.duck`). `start`, `end` and the durations are output
    seconds of the clip; `hits` and `swap` are seconds of song B, placed through B's warp, so a take
    that moves B (a beat tightened, a nudge) moves its kicks with it.

    The depth eases in over `ramp` seconds from `start` and out over `ramp` seconds to `end`.
    Around each hit the band dips `lead` seconds early, stays down `depth_db` for `hold` seconds
    and comes back over `release` seconds. An engine snaps each hit to the strongest low-band rise
    in B within 15 ms of it, so both engines duck the same kicks. Where the two songs' beats still
    sit more than 2 ms apart once B is nudged, two kicks would flam in the bass, so the engine
    trades the low end outright on `swap` instead (`render.engine._low_ends`)."""

    start: float
    end: float
    hits: tuple[float, ...]
    """Where B's kicks are predicted to fall, in seconds of song B (its beats and drum pattern)."""
    ramp: float
    """Seconds the depth eases in and out over: one bar of B."""
    release: float
    """Seconds back to full level after the hold: a sixteenth note of B."""
    depth_db: float = 3.5
    """How far the band dips; at most `LOW_DUCK_MOST_DB`."""
    hold: float = 0.045
    lead: float = 0.002
    swap: float | None = None
    """B's downbeat (seconds of song B) the low end changes hands on when the kicks can't be lined
    up: A's low band whole until it and gone after, B's the other way round. None leaves the low
    end as the recipe drew it, undipped."""


LOW_DUCK_MOST_DB = 6.0
"""Past this, or with a release of a quarter note or more, a duck is heard as pumping."""


@dataclass
class Part:
    song: SongInfo | SongFacts
    """A `SongFacts` when the script came from JSON; the audio then comes from a resolver."""
    warp: Warp
    source_path: str | None = None
    gain: Curve = field(default_factory=lambda: Curve.constant(1.0))
    low: Curve = field(default_factory=lambda: Curve.constant(1.0))
    mid: Curve = field(default_factory=lambda: Curve.constant(1.0))
    high: Curve = field(default_factory=lambda: Curve.constant(1.0))
    highpass: Curve | None = None
    lowpass: Curve | None = None
    echo: Echo | None = None
    echo_send: Curve | None = None
    wash: Wash | None = None
    wash_send: Curve | None = None
    window_origin: float = 0.0
    """Where `source_path` starts in the song, for a stem file covering only part of it."""
    render_from: float | None = None
    render_until: float | None = None
    """Output times to read audio between. The warp still describes the whole song's timing."""
    follows_b: bool = False
    """An extra layer of song B, which has to take the same small timing nudge as B."""
    stem: str | None = None
    """Which stem `source_path` holds (`sources.STEM_NAMES`), so the part can be named in JSON."""
    stem_seconds: float = 0.0
    """How long the separated window is, from `window_origin`."""
    key_move: KeyMove | None = None
    """Played moved to another key until a downbeat, then back in its own (`KeyMove`)."""
    low_duck: LowDuck | None = None
    """This part's low end dipped under the other song's kicks (`LowDuck`)."""

    @classmethod
    def from_source(cls, ref: SourceRef, facts: SongFacts, warp: Warp, **moves: object) -> Part:
        """A part known only by its source reference, as a script from JSON is."""
        if ref.role == "stem":
            moves = {**moves, "stem": ref.stem, "stem_seconds": ref.duration}
            moves.setdefault("window_origin", ref.start)
        return cls(song=facts, warp=warp, **moves)  # type: ignore[arg-type]

    @property
    def source(self) -> SourceRef:
        """The part's audio, named without a path."""
        if self.stem is None:
            return SourceRef(self.song.id)
        # a stem with no file of its own was never split here: its song's file is the full mix,
        # named only so the window can be split from it (`sources.SeparatingResolver`)
        unsplit = None if self.source_path else self.song.path
        return SourceRef(
            self.song.id, "stem", self.stem, self.window_origin, self.stem_seconds, unsplit
        )

    @property
    def local_path(self) -> str | None:
        """The file this part was built with on this machine, if it was."""
        return self.source_path or self.song.path

    @property
    def heard_warp(self) -> Warp:
        if self.render_until is None and self.render_from is None:
            return self.warp
        first = float(self.warp.output[0]) if self.render_from is None else self.render_from
        last = float(self.warp.output[-1]) if self.render_until is None else self.render_until
        return self.warp.trimmed(first, last)

    @property
    def output_start(self) -> float:
        return float(self.warp.output[0])

    @property
    def output_end(self) -> float:
        return float(self.warp.output[-1])

    @property
    def audio_path(self) -> str:
        return self.source_path or self.song.path


@dataclass
class TransitionScript:
    style: str
    duration: float
    a: Part
    b: Part
    overlap: tuple[float, float]
    """Output seconds when both songs sound. Equal values mean no overlap, as in a cut."""
    expects_beats_aligned: bool = False
    quiet_allowed: float = 0.0
    """Output seconds of intended silence, so the audit doesn't flag a deliberate gap."""
    extras: list[Part] = field(default_factory=list)
    """More layers on the same timeline, such as one word of a separated voice."""
    meta: dict = field(default_factory=dict)

    @property
    def a_source_start(self) -> float:
        """Where native playback of A hands over to this clip."""
        return float(self.a.warp.source_at(0.0))

    @property
    def b_source_end(self) -> float:
        """Where native playback of B takes over after this clip."""
        return float(self.b.warp.source_at(self.duration))


EFFECTS = frozenset(
    {
        "key_move",
        "low_duck",
        "vinyl_brake",
        "backspin",
        "reverse_reverb",
        "spin_drag",
        "brake_curve",
    }
)
"""Every effect a script can need by name. A script lists what it needs in `meta["requires"]`
(`require`), and an effect with settings of its own keeps them in `meta["fx"][name]`, which the
seam cache key reads (`cache_key.canonical_script`). A reader refuses a script that needs an effect
it doesn't know (`script_json`, scriptJson.ts), and an engine one it can't play, so an older
reader or engine never drops an effect unheard."""
FX_KEY = "fx"
REQUIRES_KEY = "requires"
EFFECT_WORDS = {
    "key_move": "a song moved to another key",
    "low_duck": "the bass ducking under the kicks",
    "vinyl_brake": "a vinyl brake",
    "backspin": "a backspin",
    "reverse_reverb": "a reverse swell",
    "spin_drag": "a backspin dragged to a stop by hand",
    "brake_curve": "a vinyl brake with its own stop",
}
"""Each effect in plain words, for saying why a player turned a script down."""


def require(script: TransitionScript, *effects: str) -> TransitionScript:
    """`script`, listing `effects` among those it can't be played without."""
    unknown = sorted(set(effects) - EFFECTS)
    if unknown:
        raise ValueError(f"no effect is called {', '.join(unknown)}")
    listed = script.meta.get(REQUIRES_KEY) or []
    script.meta[REQUIRES_KEY] = sorted({*map(str, listed), *effects})
    return script


def needs(script: TransitionScript) -> frozenset[str]:
    """Every effect `script` can't be played without: those `meta["requires"]` names, those in
    `meta["fx"]`, the vinyl brake `meta["vinyl_brake"]` asks for, and a part's key move or low
    duck."""
    found: set[str] = set()
    listed = script.meta.get(REQUIRES_KEY)
    if isinstance(listed, (list, tuple)):
        found.update(str(name) for name in listed)
    fx = script.meta.get(FX_KEY)
    if isinstance(fx, dict):
        found.update(str(name) for name in fx)
    if script.meta.get("vinyl_brake") is not None:
        found.add("vinyl_brake")
    for part in (script.a, script.b, *script.extras):
        if part.key_move is not None:
            found.add("key_move")
        if part.low_duck is not None:
            found.add("low_duck")
    return frozenset(found)


def heard_span(part: Part) -> tuple[float, float]:
    """Where a part starts and ends in heard (output) seconds, by its heard warp."""
    warp = part.heard_warp
    return float(warp.output[0]), float(warp.output[-1])
