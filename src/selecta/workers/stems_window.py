"""`stems.window`: one window of a stored song split into four stems (T-20261126-fdde).

A hosted seam needs stems only where two songs meet, so this job splits one window of at most
46 s (the windows `seam_making.windows_for` names: one per side per hand-off, never a whole
song) with Cloud's commercially clean separator, Spleeter 4 stems (`selecta.separator`,
docs/verification/bf-tier3-spleeter-2026-12-01.md). It runs on the gpu pool, whose workers run
on CPU (Spleeter needs no GPU), behind `cloud.hosted_stems`.

Input reference (no paths or URLs; the source names its SHA-256 and is checked against it):

    {"source_sha256", "source_key"?, "start", "duration", "model"?, "output"?: {"kind": "stems",
     "input_hash"}}

`model` defaults to `spleeter.4stems`; any other id is refused, and `require_model` is asked
before the original is even fetched, so a build whose licence register does not allow the model
reads nothing. Without `source_key` the worker downloads the claimed input `source`.

Work: the original is downloaded, checked and normalised to 44.1 kHz stereo FLAC exactly as the
engine's handlers do (`engine_handlers.normalise`), the window's samples are cut from it and
split. Outputs, published under the derived kind `stems` with one input hash
(`window_hash`): `vocals.flac`, `drums.flac`, `bass.flac`, `other.flac`, 44.1 kHz 24-bit, each
exactly the window's samples, adding up to the window (`other` carries what Spleeter's masks
leave, everything above 16.5 kHz). The result names their keys and checksums and the window's
`singing_spans` in song seconds, measured on the voice stem as `analysis.vocal_sense` measures
a local stem window, so the server can give a seam's audit the singing without lyrics.

A hosted seam (`seam.render` with `cloud.hosted_brain`) splits the stretches it needs itself, as
the Desktop does: which bars two songs overlap on is only known once the planner has placed a
take, so no window can be asked for ahead. The server marks such a seam's mix context with
`with_stems` while `cloud.hosted_stems` is on, so its hash is its own, and the worker then lets
the planner hear voices (`workers.engine_core`).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

STEMS_JOB = "stems.window"
STEMS_KIND = "stems"
STEMS_VERSION = 1
"""Bump when the stems' bytes would change: the separator, its settings or the residual rule."""
MAX_WINDOW_S = 46.0
MODEL = "spleeter.4stems"
STEMS = ("vocals", "drums", "bass", "other")
NAMES = tuple(f"{stem}.flac" for stem in STEMS)


STEMS_MARK = "stems"
"""The mix-context key that lets a hosted seam split stems; its value is STEMS_VERSION."""


def hosted_stems_on() -> bool:
    """Whether hosted seams may split stems now: `cloud.hosted_stems` on (it needs `stems`) and
    the licence register allowing the separator."""
    from selecta import flags
    from selecta.modes.models import allowed_in_cloud

    return flags.on("cloud.hosted_stems") and flags.on("stems") and allowed_in_cloud(MODEL)


def with_stems(mix_context: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A planner-core seam's mix context, marked when hosted stems are on, so a seam made with
    stems never shares a hash with one made without. Unchanged (None stays None) when off."""
    if not hosted_stems_on():
        return dict(mix_context) if mix_context else None
    return {**(mix_context or {}), STEMS_MARK: STEMS_VERSION}


def stems_marked(mix_context: Any) -> bool:
    """Whether the server let this seam split stems."""
    return isinstance(mix_context, Mapping) and mix_context.get(STEMS_MARK) == STEMS_VERSION


def _seconds(value: Any, what: str) -> float:
    from selecta.workers.context import InputInvalid

    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise InputInvalid(f"A stems window's {what} must be a number of seconds.")
    return round(float(value), 3)


def window_hash(source_sha256: str, start: float, duration: float, model: str = MODEL) -> str:
    """The input hash a window's stems are published under; the server asks for the same one."""
    payload = {"source_sha256": source_sha256.lower(), "start": round(float(start), 3),
               "duration": round(float(duration), 3), "model": model, "stems": STEMS_VERSION}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _cut(path, start: float, duration: float) -> np.ndarray:
    """The window's samples from the normalised file, float32 [samples, 2]."""
    import soundfile as sf

    from selecta.config import SAMPLE_RATE
    from selecta.workers.context import InputInvalid

    with sf.SoundFile(str(path)) as audio:
        first = int(round(start * SAMPLE_RATE))
        if first >= audio.frames:
            raise InputInvalid("The stems window starts after the song ends.")
        audio.seek(first)
        count = min(int(round(duration * SAMPLE_RATE)), audio.frames - first)
        data = audio.read(count, dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    return np.ascontiguousarray(data[:, :2])


def separate_window(job, ctx, *, ffmpeg: str = "ffmpeg",
                    separate: Callable[..., Any] | None = None) -> dict:
    import soundfile as sf

    from selecta.analysis.vocal_sense import spans_in
    from selecta.config import SAMPLE_RATE
    from selecta.modes.models import ModelNotAllowed, require_model
    from selecta.work.provenance import build
    from selecta.workers.context import InputInvalid
    from selecta.workers.engine_handlers import _CheckedSource, _source_hash

    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Stems input must be an object.")
    model = ref.get("model", MODEL)
    if model != MODEL:
        raise InputInvalid(f"Cloud splits stems with {MODEL} only.")
    try:
        require_model(model)
    except ModelNotAllowed as refused:
        raise InputInvalid(str(refused)) from None
    start, duration = _seconds(ref.get("start"), "start"), _seconds(ref.get("duration"), "length")
    if start < 0 or not 0 < duration <= MAX_WINDOW_S:
        raise InputInvalid(
            f"A stems window starts at 0 s or later and lasts up to {MAX_WINDOW_S:g} s.")
    source_sha = _source_hash(ref, "song 'source'")
    digest = window_hash(source_sha, start, duration, model)
    output = ref.get("output")
    if isinstance(output, Mapping) and output.get("input_hash") not in (None, digest):
        raise InputInvalid("The stems output doesn't match its window.")
    ctx.check_in()
    source = _CheckedSource(ctx, ref, "source", ffmpeg)
    mix = _cut(source.path, start, duration)
    source.path.unlink(missing_ok=True)
    ctx.progress(1, 3)
    if separate is None:
        from selecta.separator import spleeter

        separation = spleeter.separate(mix, check_in=ctx.check_in)
        implementation = separation.implementation
    else:
        separation = separate(mix, check_in=ctx.check_in)
        implementation = getattr(separation, "implementation", "injected")
    stems = separation.stems
    if set(stems) != set(STEMS) or any(stems[name].shape != mix.shape for name in STEMS):
        raise RuntimeError("The separator returned the wrong stems.")
    ctx.progress(2, 3)
    spans = spans_in(stems["vocals"], SAMPLE_RATE, start)
    provenance = build(
        inputs={"source": source_sha},
        versions={"stems": STEMS_VERSION},
        settings={"start": start, "duration": duration, "model": model,
                  "implementation": implementation},
        models={"stems": model},
    )
    keys: dict[str, str] = {}
    checksums: dict[str, str | None] = {}
    for stem, name in zip(STEMS, NAMES, strict=True):
        path = ctx.scratch / name
        sf.write(path, stems[stem], SAMPLE_RATE, subtype="PCM_24")
        made = ctx.publish(STEMS_KIND, digest, path, name, provenance=provenance)
        keys[name] = made.keys[0]
        checksums[name] = made.checksum
        ctx.check_in()
    ctx.progress(3, 3)
    return {
        "input_hash": digest,
        "keys": keys,
        "checksums": checksums,
        "singing_spans": [[round(a, 3), round(b, 3)] for a, b in spans],
        "start": start,
        "seconds": round(mix.shape[0] / SAMPLE_RATE, 3),
        "model": model,
        "implementation": implementation,
    }


__all__ = ["MAX_WINDOW_S", "MODEL", "NAMES", "STEMS_JOB", "STEMS_KIND", "STEMS_MARK",
           "STEMS_VERSION", "hosted_stems_on", "separate_window", "stems_marked", "window_hash",
           "with_stems"]
