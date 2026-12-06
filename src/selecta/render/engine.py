"""Plays any TransitionScript into audio."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np

from selecta import audio as audio_io
from selecta import flags, jobs
from selecta.config import SAMPLE_RATE
from selecta.render import dsp, limit_span
from selecta.render import duck as low_duck
from selecta.render.script import (
    EFFECT_WORDS,
    FX_KEY,
    KeyMove,
    Part,
    TransitionScript,
    Warp,
    needs,
)
from selecta.render.sources import LocalFiles, SourceRef, SourceResolver

_SEAM_SECONDS = 0.03

PLAYS = frozenset(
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
"""The effects this engine plays (`script.EFFECTS`). A script that needs any other is turned down
(`lacking`) rather than played without it."""


def lacking(script: TransitionScript) -> frozenset[str]:
    """The effects `script` needs that this engine doesn't play; empty when it can play it."""
    missing = needs(script) - PLAYS
    if any(part.low_duck is not None for part in (script.b, *script.extras)):
        # only A ducks, under B's kicks (`_low_ends`)
        missing = missing | {"low_duck"}
    return missing


class SongCache:
    """Decoded songs, since a run of renders tends to reuse the same few."""

    def __init__(self, capacity: int = 6):
        self.capacity = capacity
        self._songs: OrderedDict[str, np.ndarray] = OrderedDict()

    def get(self, path: str) -> np.ndarray:
        if path in self._songs:
            self._songs.move_to_end(path)
            return self._songs[path]
        decoded = audio_io.decode(path)
        self._songs[path] = decoded
        while len(self._songs) > self.capacity:
            self._songs.popitem(last=False)
        return decoded


def _fetch(
    resolver: SourceResolver, cache: SongCache, ref: SourceRef, local_path: str | None
) -> np.ndarray:
    """A source's audio. A path the resolver hands back is decoded through the cache."""
    found = resolver.resolve(ref, local_path)
    return cache.get(found) if isinstance(found, str) else found


def _part_source(part: Part, resolver: SourceResolver, cache: SongCache) -> np.ndarray:
    return _fetch(resolver, cache, part.source, part.local_path)


def _native(part: Part, resolver: SourceResolver, cache: SongCache) -> np.ndarray:
    """The part's whole song, even when the part itself plays one stem of it."""
    return _fetch(resolver, cache, SourceRef(part.song.id), part.song.path)


@dataclass
class Rendered:
    script: TransitionScript
    audio: np.ndarray
    a_dry: np.ndarray
    b_dry: np.ndarray
    drift_ms: dict[str, float] = field(default_factory=dict)
    a_beats: np.ndarray | None = None
    b_beats: np.ndarray | None = None
    """Each side as the audit times its beats: the dry side before its sweep filters, which move
    no beat but take a side's attacks away, so the strongest onset near a beat is often another
    one (a filter sweep at one tempo read 15 ms apart; T-20261204-8246). None where the side has
    no sweep filter: it is the dry side."""

    @property
    def seconds(self) -> float:
        return self.audio.shape[0] / SAMPLE_RATE


def _part_audio(part: Part, source: np.ndarray, count: int) -> tuple[np.ndarray, float]:
    """The part's song, placed on the output timeline, before any mixing moves."""
    placed, drift = _placed(part, source, count, part.heard_warp)
    if part.key_move is None:
        return placed, drift
    return _key_moved(part, part.key_move, source, count, placed), drift


_KEY_TAIL = 0.5
"""Seconds of moved audio made past the step back, so the stretcher's last frames never sound."""


def _key_moved(
    part: Part, move: KeyMove, source: np.ndarray, count: int, placed: np.ndarray
) -> np.ndarray:
    """The part moved to another key until `move.back`, then exactly as `placed`: the same warp
    made again in one Rubber Band pass that also moves the pitch, and an equal-power crossfade from
    it to `placed` ending on `back`. Both follow one warp, and the drift correction puts each one's
    onsets where the warp says, so the two line up beat for beat across the crossfade."""
    warp = part.heard_warp
    first, last = float(warp.output[0]), float(warp.output[-1])
    until = min(last, move.back + _KEY_TAIL)
    if until <= first:
        return placed
    stretched, _drift = dsp.stretch_to_warp(
        source,
        *_trimmed_points(warp, first, until),
        part.window_origin,
        semitones=move.semitones,
        preserve_formants=True,
    )
    moved = np.zeros_like(placed)
    start_sample = int(round(first * SAMPLE_RATE))
    length = max(0, min(stretched.shape[0], count - start_sample))
    moved[start_sample : start_sample + length] = stretched[:length]
    times = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    fade = max(float(move.fade), 1.0 / SAMPLE_RATE)
    across = np.clip((times - (move.back - fade)) / fade, 0.0, 1.0)
    # exactly 0 and 1 from `back` on, so the rest of the clip is the unmoved part, sample for sample
    to_moved = np.where(across >= 1.0, 0.0, np.cos(across * np.pi / 2)).astype(np.float32)
    to_placed = np.where(across >= 1.0, 1.0, np.sin(across * np.pi / 2)).astype(np.float32)
    return moved * to_moved[:, None] + placed * to_placed[:, None]


def _trimmed_points(warp: Warp, first: float, until: float) -> tuple[np.ndarray, np.ndarray]:
    trimmed = warp if until >= float(warp.output[-1]) else warp.trimmed(first, until)
    return trimmed.output, trimmed.source


def _placed(part: Part, source: np.ndarray, count: int, warp: Warp) -> tuple[np.ndarray, float]:
    """The part's song along `warp`, unmoved."""
    output = np.zeros((count, 2), dtype=np.float32)
    start_sample = int(round(float(warp.output[0]) * SAMPLE_RATE))

    if warp.is_identity:
        source_start = float(warp.source[0]) - part.window_origin
        begin = int(round(source_start * SAMPLE_RATE))
        length = min(
            count - start_sample,
            source.shape[0] - begin,
            int(round((float(warp.output[-1]) - float(warp.output[0])) * SAMPLE_RATE)),
        )
        if length > 0 and begin >= 0:
            output[start_sample : start_sample + length] = source[begin : begin + length]
        return output, 0.0

    stretched, drift = dsp.stretch_to_warp(source, warp.output, warp.source, part.window_origin)
    length = min(stretched.shape[0], count - start_sample)
    output[start_sample : start_sample + length] = stretched[:length]
    return output, drift


def _apply_moves(
    part: Part, placed: np.ndarray, low_gain: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Apply EQ, filters and fader. Returns the dry signal and any effect tails. `low_gain`, one
    float32 per sample, stands in for the low curve where the low end is ducked (`_low_ends`)."""
    dry, tails, _ = _moved(part, placed, low_gain)
    return dry, tails


def _moved(
    part: Part, placed: np.ndarray, low_gain: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """`_apply_moves`, and the dry signal without the part's sweep filters (the fader still on)
    for the audit to time beats on (`Rendered.a_beats`), or None when the part has none."""
    count = placed.shape[0]
    signal = placed * float(10.0 ** (part.song.gain_db / 20.0))

    if low_gain is not None or not (
        part.low.is_constant(1.0) and part.mid.is_constant(1.0) and part.high.is_constant(1.0)
    ):
        low, mid, high = dsp.split_bands(signal)
        if low_gain is None:
            low_gain = part.low.sample(count, SAMPLE_RATE)
        signal = (
            low * low_gain[:, None]
            + mid * part.mid.sample(count, SAMPLE_RATE)[:, None]
            + high * part.high.sample(count, SAMPLE_RATE)[:, None]
        )
    unfiltered = signal if part.highpass is not None or part.lowpass is not None else None
    if part.highpass is not None:
        signal = dsp.sweep_filter(signal, part.highpass.sample(count, SAMPLE_RATE), highpass=True)
    if part.lowpass is not None:
        signal = dsp.sweep_filter(signal, part.lowpass.sample(count, SAMPLE_RATE), highpass=False)

    tails = np.zeros_like(signal)
    if part.echo is not None and part.echo_send is not None:
        send = signal * part.echo_send.sample(count, SAMPLE_RATE)[:, None]
        tails += dsp.echo_tail(
            send,
            part.echo.delay_seconds,
            part.echo.feedback,
            part.echo.wet,
            part.echo.return_highpass_hz,
            part.echo.damp_lowpass_hz,
            count,
        )
    if part.wash is not None and part.wash_send is not None:
        send = signal * part.wash_send.sample(count, SAMPLE_RATE)[:, None]
        tails += dsp.reverb_tail(
            send,
            part.wash.decay_seconds,
            part.wash.damping,
            part.wash.wet,
            part.wash.return_highpass_hz,
        )
    fader = part.gain.sample(count, SAMPLE_RATE)[:, None]
    return signal * fader, tails, None if unfiltered is None else unfiltered * fader


POCKET_REACH = 0.02
"""Seconds each way the nudge searches: grids further apart read as no lag, or lock onto a
wrong peak nearby (T-20261204-d98f)."""
POCKET_REACH_WIDE = 0.045
"""With `render.pocket_reach` on: as far as the audit's beat check and the low duck reach."""


def pocket_reach() -> float:
    """How far the nudge searches each way (web/src/dsp/render/engine.ts `pocketLag`'s reach)."""
    return POCKET_REACH_WIDE if flags.on("render.pocket_reach") else POCKET_REACH


def _pocket_lag(script: TransitionScript, placed_a: np.ndarray, placed_b: np.ndarray) -> float:
    """Measure the last few milliseconds between two grids, as a DJ would by ear.

    Each song's grid sits on its own onsets, which may be a hat in one and a kick in the other.
    """
    start, end = script.overlap
    lo, hi = int(start * SAMPLE_RATE), int(end * SAMPLE_RATE)
    count = placed_b.shape[0]
    if not script.expects_beats_aligned or hi - lo < 4 * SAMPLE_RATE or count - hi < SAMPLE_RATE:
        return 0.0
    lag = dsp.onset_offset(
        placed_a[lo:hi].mean(axis=1), placed_b[lo:hi].mean(axis=1), reach=pocket_reach()
    )
    return 0.0 if lag is None or abs(lag) < 0.001 else lag


def _slide(script: TransitionScript, placed: np.ndarray, lag: float) -> np.ndarray:
    """Slide B by the lag. The slide fades out after the overlap, so B still arrives exactly on
    its native audio at the seam."""
    if lag == 0.0:
        return placed
    count = placed.shape[0]
    hi = int(script.overlap[1] * SAMPLE_RATE)
    samples = np.arange(count, dtype=np.float64)
    taper = np.interp(samples, [hi, count - 1], [1.0, 0.0])
    positions = np.clip(samples + lag * SAMPLE_RATE * taper, 0, count - 1)
    return dsp.fine_warp(placed, positions)


def _nudge_into_the_pocket(
    script: TransitionScript, placed_a: np.ndarray, placed_b: np.ndarray
) -> tuple[np.ndarray, float]:
    lag = _pocket_lag(script, placed_a, placed_b)
    return _slide(script, placed_b, lag), lag


def _fx(script: TransitionScript, name: str) -> dict | None:
    """The settings of effect `name` in the script's `meta["fx"]` (`script.FX_KEY`), or None."""
    fx = script.meta.get(FX_KEY)
    settings = fx.get(name) if isinstance(fx, dict) else None
    return settings if isinstance(settings, dict) else None


def _brake(script: TransitionScript) -> tuple[float, float] | None:
    """Where A's vinyl brake runs: `fx["vinyl_brake"]`, or the `[start, end]` pair older scripts
    kept in `meta["vinyl_brake"]`, outside the cache key (audit C14)."""
    settings = _fx(script, "vinyl_brake")
    if settings is not None:
        return float(settings["start"]), float(settings["end"])
    old = script.meta.get("vinyl_brake")
    if isinstance(old, (list, tuple)) and len(old) == 2:
        return float(old[0]), float(old[1])
    return None


def _brake_curve(script: TransitionScript) -> tuple[float, float]:
    """How A's vinyl brake stops (`dsp.vinyl_brake`'s power and floor): `fx["vinyl_brake"]`'s
    own, else a motor switched off, as every brake before move variations was."""
    settings = _fx(script, "vinyl_brake") or {}
    return (
        float(settings.get("power", dsp.BRAKE_POWER)),
        float(settings.get("floor", dsp.BRAKE_FLOOR)),
    )


def _played_a(script: TransitionScript, placed_a: np.ndarray) -> np.ndarray:
    """A as the turntable plays it out: braked (`dsp.vinyl_brake`) or spun backwards
    (`dsp.backspin`), before any mixing move."""
    brake = _brake(script)
    if brake is not None:
        power, floor = _brake_curve(script)
        placed_a = dsp.vinyl_brake(placed_a, *brake, power=power, floor=floor)
    spin = _fx(script, "backspin")
    if spin is not None:
        placed_a = dsp.backspin(
            placed_a,
            float(spin["start"]),
            float(spin["end"]),
            float(spin["back"]),
            drag=float(spin.get("drag", 0.0)),
        )
    return placed_a


def _with_swell(script: TransitionScript, placed_b: np.ndarray, tails_b: np.ndarray) -> np.ndarray:
    """B's tails with its reverse swell added (`dsp.reverse_swell`): made from B at its own level
    and heard before B's fader opens, as a send's return is."""
    swell = _fx(script, "reverse_reverb")
    if swell is None:
        return tails_b
    signal = placed_b * float(10.0 ** (script.b.song.gain_db / 20.0))
    return tails_b + dsp.reverse_swell(
        signal,
        float(swell["at"]),
        float(swell["beat"]),
        float(swell["decay_seconds"]),
        float(swell["damping"]),
        float(swell["wet"]),
        float(swell["return_highpass_hz"]),
    )


def _low_ends(
    script: TransitionScript, placed_a: np.ndarray, placed_b: np.ndarray, nudge: float
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """A's and B's low-band gains where A ducks under B's kicks (`render.duck`), or None for a side
    that plays its low curve as drawn. `placed_b` is B after its nudge."""
    duck = script.a.low_duck
    if duck is None:
        return None, None
    return low_duck.low_ends(
        duck, placed_a, placed_b, script.a.low, script.b.low, script.b.warp, nudge
    )


def render(
    script: TransitionScript,
    cache: SongCache | None = None,
    resolver: SourceResolver | None = None,
) -> Rendered:
    jobs.check_in()
    missing = lacking(script)
    if missing:
        # the seam's own refusal, so every caller steps over it as a move that can't be made here
        from selecta.seam_kinds import CannotRender

        words = " and ".join(EFFECT_WORDS.get(name, name) for name in sorted(missing))
        raise CannotRender(f"This transition needs {words}, which can't be made here.")
    cache = cache or SongCache()
    resolver = resolver or LocalFiles()
    count = int(round(script.duration * SAMPLE_RATE))

    placed_a, drift_a = _part_audio(script.a, _part_source(script.a, resolver, cache), count)
    placed_a = _played_a(script, placed_a)
    placed_b, drift_b = _part_audio(script.b, _part_source(script.b, resolver, cache), count)
    placed_b, nudge = _nudge_into_the_pocket(script, placed_a, placed_b)
    low_a, low_b = _low_ends(script, placed_a, placed_b, nudge)
    dry_a, tails_a, beats_a = _moved(script.a, placed_a, low_a)
    dry_b, tails_b, beats_b = _moved(script.b, placed_b, low_b)
    tails_b = _with_swell(script, placed_b, tails_b)

    mixed = dry_a + dry_b + tails_a + tails_b
    # a stem seam's lanes are each a part, so the audit hears each side as all its lanes together
    lanes = bool(script.meta.get("stem_lanes"))
    side_a, side_b = dry_a, dry_b
    # each side's beats are timed without its sweep filters (`Rendered.a_beats`); a side none of
    # whose lanes has one keeps None, and the audit times it on the side itself
    for extra in script.extras:
        placed, _ = _part_audio(extra, _part_source(extra, resolver, cache), count)
        if extra.follows_b:
            placed = _slide(script, placed, nudge)
        dry, tails, beats = _moved(extra, placed)
        mixed = mixed + dry + tails
        timed = dry if beats is None else beats
        if lanes and extra.follows_b:
            if beats_b is not None or beats is not None:
                beats_b = (side_b if beats_b is None else beats_b) + timed
            side_b = side_b + dry
        elif lanes:
            if beats_a is not None or beats is not None:
                beats_a = (side_a if beats_a is None else beats_a) + timed
            side_a = side_a + dry
    # only where the clip mixes, so its ends are the songs as the player joins them (audit C12)
    mixed = limit_span.limit(script, mixed)
    return Rendered(
        script,
        mixed,
        side_a,
        side_b,
        {
            "a": round(drift_a * 1000, 2),
            "b": round(drift_b * 1000, 2),
            "nudge": round(nudge * 1000, 2),
        },
        beats_a,
        beats_b,
    )


def in_context(
    rendered: Rendered,
    before: float,
    after: float,
    cache: SongCache | None = None,
    resolver: SourceResolver | None = None,
) -> tuple[np.ndarray, float]:
    """Native A, the clip, then native B: what a listener actually hears.

    Returns the audio and the offset where the clip begins. The seams are short linear
    crossfades, because each side holds the same song at the same position. With
    `render.limit_span_everywhere` on, nothing is limited again: the clip was limited where it
    mixes (`limit_span`) and the songs play as they are, as the player joins them; off, the whole
    preview runs through the limiter, as it always did (T-20261204-49de).
    """
    cache = cache or SongCache()
    resolver = resolver or LocalFiles()
    script = rendered.script
    a_native = _native(script.a, resolver, cache)
    b_native = _native(script.b, resolver, cache)
    gain_a = float(10.0 ** (script.a.song.gain_db / 20.0))
    gain_b = float(10.0 ** (script.b.song.gain_db / 20.0))

    a_end = int(round(script.a_source_start * SAMPLE_RATE))
    a_start = max(0, a_end - int(before * SAMPLE_RATE))
    seam = int(_SEAM_SECONDS * SAMPLE_RATE)
    head = a_native[a_start : a_end + seam] * gain_a

    b_start = int(round(script.b_source_end * SAMPLE_RATE))
    b_end = min(b_native.shape[0], b_start + int(after * SAMPLE_RATE))
    tail = b_native[max(0, b_start - seam) : b_end] * gain_b

    clip = rendered.audio
    fade_up = np.linspace(0.0, 1.0, seam, dtype=np.float32)[:, None]
    total = head.shape[0] - seam + clip.shape[0] - seam + tail.shape[0]
    out = np.zeros((total, 2), dtype=np.float32)
    out[: head.shape[0]] = head
    out[head.shape[0] - seam : head.shape[0]] *= 1.0 - fade_up

    clip_at = head.shape[0] - seam
    faded = clip.copy()
    faded[:seam] *= fade_up
    faded[-seam:] *= 1.0 - fade_up
    out[clip_at : clip_at + clip.shape[0]] += faded

    tail_at = clip_at + clip.shape[0] - seam
    faded_tail = tail.copy()
    faded_tail[:seam] *= fade_up
    out[tail_at : tail_at + tail.shape[0]] += faded_tail
    if flags.on("render.limit_span_everywhere"):
        return out, clip_at / SAMPLE_RATE
    return dsp.limit(out), clip_at / SAMPLE_RATE
