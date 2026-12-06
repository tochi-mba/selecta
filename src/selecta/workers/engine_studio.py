"""The Stem Studio for songs in a cloud library (`stem_studio` in Cloud).

Two jobs do what Desktop's Studio does on a computer (`selecta.studio`):

- `studio.session` splits the stretch where two songs meet into eight stems laid on A's bars
  (`studio.prepare_session`, Demucs on the two overlap windows only). Each stem is its own
  artifact (`studio_stem`), and the session's timing is one more (`studio_session`), so a pair
  is separated once per workspace and every later open of the Studio is instant.
- `seam.render` with `style` `stem_studio` and a `shape` renders a grid the person settled on
  from those cached stems (`studio.render_shape` on the stem files, so no separation runs
  again), as a seam the shared player plays like any other.

Everything is content addressed: `session_hash` names the session by both songs' bytes, the
cue bars and the versions that shape it, and `shape_part` adds the grid to a seam's hash, so the
same grid on the same session is rendered once.

Input references:

- `studio.session`: `{"a": side, "b": side, "session": hash, "exit_bar"?, "entry_bar"?,
  "objects": [...], "output": {...}, "outputs": {name: {kind, input_hash}}}`.
- `seam.render` (studio): the seam's own reference plus `"shape"` and
  `"studio": {"session", "session_key", "stems": {name: key}}`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

SESSION_KIND = "studio_session"
STEM_KIND = "studio_stem"
STUDIO_JOB = "studio.session"
STUDIO_STYLE = "stem_studio"
STUDIO_VERSION = 1
LANES = ("vocals", "drums", "bass", "other")
SIDES = ("a", "b")
CELLS = 8
STEM_NAMES = tuple(f"{side}_{lane}.flac" for side in SIDES for lane in LANES)
SESSION_NAME = "session.json"
DEMUCS = "demucs.htdemucs"
"""The model row a Cloud build must allow before any stems are separated (ADR-0405)."""


def _hash(payload: Mapping[str, Any]) -> str:
    # the engine's own rule (engine_handlers._hash), so the server finds what a worker published
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def session_hash(a_sha256: str, b_sha256: str, exit_bar: int | None = None,
                 entry_bar: int | None = None) -> str:
    """The session for these two songs at these cue bars (None: the Studio's own placement)."""
    from selecta.config import ANALYSIS_VERSION

    return _hash({"studio": STUDIO_VERSION, "a": a_sha256.lower(), "b": b_sha256.lower(),
                  "exit_bar": exit_bar, "entry_bar": entry_bar, "analysis": ANALYSIS_VERSION})


def stem_hash(session: str, name: str) -> str:
    """One stem's artifact hash within a session."""
    return _hash({"session": session, "stem": name})


def clean_shape(raw: Any) -> dict[str, dict[str, list[int]]] | None:
    """A grid from outside as eight 0/1 cells per lane and side, or None when it isn't one."""
    if not isinstance(raw, Mapping):
        return None
    shape: dict[str, dict[str, list[int]]] = {}
    for side in SIDES:
        lanes = raw.get(side)
        if not isinstance(lanes, Mapping):
            return None
        shape[side] = {}
        for lane in LANES:
            cells = lanes.get(lane)
            if not isinstance(cells, list) or len(cells) != CELLS:
                return None
            if not all(isinstance(cell, bool | int) and cell in (0, 1) for cell in cells):
                return None
            shape[side][lane] = [1 if cell else 0 for cell in cells]
    return shape


def shape_text(shape: Mapping[str, Any]) -> str:
    return json.dumps(shape, sort_keys=True, separators=(",", ":"))


def shape_part(shape: Mapping[str, Any], session: str) -> dict[str, str]:
    """What a studio grid adds to its seam's hash (`hosted_render.seam_hash`'s `core`)."""
    return {"studio": session, "shape": shape_text(shape)}


def _provenance(ref: Mapping[str, Any], session: str, **settings: Any) -> dict:
    from selecta.config import ANALYSIS_VERSION
    from selecta.work.provenance import build

    return build(
        inputs={"a": ref["a"]["source_sha256"], "b": ref["b"]["source_sha256"]},
        versions={"studio": STUDIO_VERSION, "analysis": ANALYSIS_VERSION},
        settings={"session": session, **settings},
        models={"stems": "htdemucs"},
    )


def _bar(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100_000:
        from selecta.workers.context import InputInvalid

        raise InputInvalid("A studio cue bar must be a whole bar number.")
    return value


def prepare_studio(job, ctx, *, ffmpeg: str = "ffmpeg") -> dict:
    """`studio.session`: separate both overlap windows and publish the eight aligned stems."""
    from selecta import studio
    from selecta.config import Settings
    from selecta.workers.context import InputInvalid
    from selecta.workers.engine_handlers import _song, _source_hash

    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Studio input must be an object.")
    exit_bar, entry_bar = _bar(ref.get("exit_bar")), _bar(ref.get("entry_bar"))
    digest = session_hash(_source_hash(ref.get("a"), "song 'a'"),
                          _source_hash(ref.get("b"), "song 'b'"), exit_bar, entry_bar)
    if ref.get("session") != digest:
        raise InputInvalid("The studio session doesn't match its songs.")
    ctx.check_in()
    a = _song(ctx, ref.get("a"), "a", 1, ffmpeg)
    b = _song(ctx, ref.get("b"), "b", 2, ffmpeg)
    ctx.progress(1, 3)
    reason = studio.why_no_studio(a, b)
    if reason:
        raise InputInvalid(reason)
    folder = ctx.scratch / "studio"
    try:
        session = studio.prepare_session(
            Settings(home=ctx.scratch / "home"), a, b, folder, exit_bar, entry_bar)
    except ValueError as problem:
        raise InputInvalid(str(problem)) from None
    ctx.check_in()
    ctx.progress(2, 3)
    stems: dict[str, str] = {}
    for name in STEM_NAMES:
        made = ctx.publish(STEM_KIND, stem_hash(digest, name), folder / name, name,
                           provenance=_provenance(ref, digest, stem=name))
        stems[name] = made.keys[0]
        ctx.check_in()
    meta = {**session, "session": digest, "stems": stems}
    path = ctx.scratch / SESSION_NAME
    path.write_text(json.dumps(meta, sort_keys=True))
    made = ctx.publish(SESSION_KIND, digest, path, SESSION_NAME,
                       provenance=_provenance(ref, digest, bars=int(session["bars"])))
    ctx.progress(3, 3)
    return {"input_hash": digest, "keys": made.keys, "bars": session["bars"],
            "seconds": round(float(session["seconds"]), 3), "checksum": made.checksum}


def render_studio_seam(job, ctx, *, ffmpeg: str = "ffmpeg") -> dict:
    """`seam.render` for a Studio grid: the cached stems through `studio.render_shape`."""
    import soundfile as sf

    from selecta import studio
    from selecta.audit.checks import audit
    from selecta.config import SAMPLE_RATE
    from selecta.workers.context import InputInvalid
    from selecta.workers.engine_handlers import _fetch, _hash, _played, _song, _versions

    ref = job.input_ref
    shape = clean_shape(ref.get("shape"))
    found = ref.get("studio")
    if shape is None or not isinstance(found, Mapping):
        raise InputInvalid("A studio seam must name its grid and its stems.")
    session_id = found.get("session")
    stems = found.get("stems")
    if not isinstance(session_id, str) or not isinstance(stems, Mapping) or set(stems) != set(
            STEM_NAMES):
        raise InputInvalid("A studio seam must name all eight stems.")
    ctx.check_in()
    a = _song(ctx, ref.get("a"), "a", 1, ffmpeg)
    b = _song(ctx, ref.get("b"), "b", 2, ffmpeg)
    if session_hash(ref["a"]["source_sha256"], ref["b"]["source_sha256"],
                    _bar(found.get("exit_bar")), _bar(found.get("entry_bar"))) != session_id:
        raise InputInvalid("The studio stems don't belong to these songs.")
    folder = ctx.scratch / "studio"
    folder.mkdir(parents=True, exist_ok=True)
    meta_path = _fetch(ctx, found.get("session_key"), "studio_session", SESSION_NAME)
    session = json.loads(meta_path.read_text())
    for name in STEM_NAMES:
        _fetch(ctx, stems[name], name.removesuffix(".flac"), f"studio/{name}")
        ctx.check_in()
    ctx.progress(1, 2)
    # no settings: the grid mixes the stem files themselves, so nothing is separated again
    rendered = studio.render_shape(a, b, folder, session, shape, STUDIO_STYLE)
    # the person chose every lane, so the voices are theirs to overlap: no stems are sensed
    report = audit(rendered, vocal_spans={})
    ctx.check_in()
    output = ctx.scratch / "seam.flac"
    sf.write(output, rendered.audio, SAMPLE_RATE, subtype="PCM_24")
    hashes = {"a": ref["a"]["source_sha256"], "b": ref["b"]["source_sha256"]}
    input_hash = _hash({**hashes, "style": STUDIO_STYLE, **_versions(),
                        **shape_part(shape, session_id)})
    cues = {
        "a_source_start": round(rendered.script.a_source_start, 4),
        "b_source_end": round(rendered.script.b_source_end, 4),
        "seconds": round(rendered.seconds, 4),
        "frames": int(rendered.audio.shape[0]),  # the clip's own length (hosted_timeline)
    }
    checks = [
        {"name": c.name, "passed": bool(c.passed), "value": round(float(c.value), 3),
         "limit": round(float(c.limit), 3),
         **({"unit": c.unit} if getattr(c, "unit", None) else {})}
        for c in report.checks
    ]
    why = "Your Studio grid, made from both songs' stems."
    from selecta.work.provenance import build

    provenance = build(
        inputs=hashes,
        versions=_versions(),
        settings={
            "style": STUDIO_STYLE, "cues": cues, "engine": "stem-studio", "move": STUDIO_STYLE,
            "passed": bool(report.passed), "fell_back": False, "why": why, "tried": [],
            "checks": checks, "studio": session_id, "shape": shape_text(shape),
            **_played(rendered.script),
        },
    )
    artifact = ctx.publish("seam", input_hash, output, "seam.flac", provenance=provenance)
    ctx.progress(2, 2)
    return {
        "input_hash": input_hash, "keys": artifact.keys, "style": STUDIO_STYLE,
        "move": STUDIO_STYLE, "engine": "stem-studio", "why": why,
        "audit_passed": bool(report.passed), "fell_back": False, "checks": checks, "tried": [],
        "not_on_server": [], "seconds": round(rendered.seconds, 3), "checksum": artifact.checksum,
    }


__all__ = [
    "DEMUCS", "SESSION_KIND", "STEM_KIND", "STEM_NAMES", "STUDIO_JOB", "STUDIO_STYLE",
    "clean_shape", "prepare_studio", "render_studio_seam", "session_hash", "shape_part",
    "stem_hash",
]
