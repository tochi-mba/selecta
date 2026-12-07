"""Exact resolved-spec cache key for deterministic Cloud transition clips (Phase 6).

The key is computed strictly AFTER the musical planner has chosen a candidate and resolved its
complete `TransitionScript`. Candidate generation, ranking, variety, and repair loops never
read or query this key or any cache state.

Key inputs:
- Ordered verified source identities `(a_sha256, b_sha256)` — strictly non-commutative
  (`(A, B) != (B, A)`).
- Full canonical resolved `TransitionScript`: exact source cues, warps, overlap, sample rate,
  gain/EQ/filter/FX curves and settings, per-part `gain_db`, stem window refs (if any),
  and renderer / analysis engine versions.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from selecta.config import ANALYSIS_VERSION, SAMPLE_RATE
from selecta.render.script import FX_KEY, Curve, Echo, Part, TransitionScript, Warp, Wash
from selecta.seam_kinds import RENDER_VERSION

CACHE_SPEC_VERSION = "seam-v1"
AUDIT_VERSION = 1
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _r(value: float | int) -> float:
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"Non-finite render parameter: {value!r}")
    return round(num, 6)


def _curve(curve: Curve | None) -> list[list[float]] | None:
    if curve is None:
        return None
    return [
        [_r(t), _r(v)] for t, v in zip(curve.times.tolist(), curve.values.tolist(), strict=True)
    ]


def _warp(warp: Warp) -> dict[str, list[float]]:
    return {
        "output": [_r(x) for x in warp.output.tolist()],
        "source": [_r(x) for x in warp.source.tolist()],
    }


def _echo(echo: Echo | None) -> dict[str, float] | None:
    if echo is None:
        return None
    return {
        "delay_seconds": _r(echo.delay_seconds),
        "feedback": _r(echo.feedback),
        "wet": _r(echo.wet),
        "return_highpass_hz": _r(echo.return_highpass_hz),
        "damp_lowpass_hz": _r(echo.damp_lowpass_hz),
    }


def _wash(wash: Wash | None) -> dict[str, float] | None:
    if wash is None:
        return None
    return {
        "wet": _r(wash.wet),
        "decay_seconds": _r(wash.decay_seconds),
        "damping": _r(wash.damping),
        "return_highpass_hz": _r(wash.return_highpass_hz),
    }


def _part(part: Part) -> dict[str, Any]:
    found = _plain_part(part)
    if part.key_move is not None:
        # only a key-moved part adds this, so every other clip keeps its key
        found["key_move"] = {
            "semitones": _r(part.key_move.semitones),
            "back": _r(part.key_move.back),
            "fade": _r(part.key_move.fade),
        }
    if part.low_duck is not None:
        # only a ducked part adds this, likewise
        duck = part.low_duck
        found["low_duck"] = {
            "start": _r(duck.start),
            "end": _r(duck.end),
            "hits": [_r(hit) for hit in duck.hits],
            "ramp": _r(duck.ramp),
            "release": _r(duck.release),
            "depth_db": _r(duck.depth_db),
            "hold": _r(duck.hold),
            "lead": _r(duck.lead),
        }
        if duck.swap is not None:
            # only a duck with a swap to fall back on says so, so older keys stay as they were
            found["low_duck"]["swap"] = _r(duck.swap)
    return found


def _settings(value: Any) -> Any:
    """An effect's settings from `meta["fx"]`, every number rounded as the rest of the key is."""
    if isinstance(value, Curve):
        return _curve(value)
    if isinstance(value, dict):
        return {str(key): _settings(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_settings(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    return _r(value)


def _plain_part(part: Part) -> dict[str, Any]:
    return {
        "gain_db": _r(part.song.gain_db),
        "warp": _warp(part.warp),
        "gain": _curve(part.gain),
        "low": _curve(part.low),
        "mid": _curve(part.mid),
        "high": _curve(part.high),
        "highpass": _curve(part.highpass),
        "lowpass": _curve(part.lowpass),
        "echo": _echo(part.echo),
        "echo_send": _curve(part.echo_send),
        "wash": _wash(part.wash),
        "wash_send": _curve(part.wash_send),
        "window_origin": _r(part.window_origin),
        "render_from": _r(part.render_from) if part.render_from is not None else None,
        "render_until": _r(part.render_until) if part.render_until is not None else None,
        "follows_b": bool(part.follows_b),
        "stem": part.stem,
        "stem_seconds": _r(part.stem_seconds),
    }


def is_cacheable(script: TransitionScript, a_sha256: str | None, b_sha256: str | None) -> bool:
    """Only deterministic Cloud transition renders over verified standard originals are eligible."""
    if not isinstance(a_sha256, str) or not isinstance(b_sha256, str):
        return False
    if not (_HEX64.match(a_sha256.lower()) and _HEX64.match(b_sha256.lower())):
        return False
    meta = script.meta if isinstance(script.meta, dict) else {}
    return not (
        meta.get("private_asset") or meta.get("non_deterministic") or meta.get("uncacheable")
    )


def canonical_script(
    script: TransitionScript,
    *,
    sample_rate: int = SAMPLE_RATE,
    render_version: int = RENDER_VERSION,
    analysis_version: int = ANALYSIS_VERSION,
) -> dict[str, Any]:
    """Deterministic canonical representation of every parameter affecting rendered samples. An
    effect with settings of its own (`meta["fx"]`, `render.script.EFFECTS`) adds `fx`, only when
    there is one, so every other clip keeps its key."""
    spec = {
        "spec_version": CACHE_SPEC_VERSION,
        "style": str(script.style),
        "duration": _r(script.duration),
        "overlap": [_r(script.overlap[0]), _r(script.overlap[1])],
        "a_source_start": _r(script.a_source_start),
        "b_source_end": _r(script.b_source_end),
        "expects_beats_aligned": bool(script.expects_beats_aligned),
        "quiet_allowed": _r(script.quiet_allowed),
        "sample_rate": int(sample_rate),
        "render_version": int(render_version),
        "analysis_version": int(analysis_version),
        "a": _part(script.a),
        "b": _part(script.b),
        "extras": [_part(extra) for extra in script.extras],
    }
    fx = script.meta.get(FX_KEY) if isinstance(script.meta, dict) else None
    if fx:
        spec["fx"] = _settings(fx)
    return spec


def seam_cache_key(
    a_sha256: str,
    b_sha256: str,
    script: TransitionScript,
    *,
    sample_rate: int = SAMPLE_RATE,
    render_version: int = RENDER_VERSION,
    analysis_version: int = ANALYSIS_VERSION,
) -> str:
    """SHA-256 exact resolved-spec cache key for ordered `(a_sha256, b_sha256)` + `script`."""
    a_norm = a_sha256.strip().lower()
    b_norm = b_sha256.strip().lower()
    if not (_HEX64.match(a_norm) and _HEX64.match(b_norm)):
        raise ValueError("Both a_sha256 and b_sha256 must be 64-char hex SHA-256 digests")
    payload = {
        "v": CACHE_SPEC_VERSION,
        "a_sha256": a_norm,
        "b_sha256": b_norm,
        "spec": canonical_script(
            script,
            sample_rate=sample_rate,
            render_version=render_version,
            analysis_version=analysis_version,
        ),
    }
    # its bytes are every stored render cache key: never change the settings
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "AUDIT_VERSION",
    "CACHE_SPEC_VERSION",
    "canonical_script",
    "is_cacheable",
    "seam_cache_key",
]
