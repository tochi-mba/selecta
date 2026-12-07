"""Cloud handlers for analysis, seam rendering and export rendering (ADR-0396, SC-0396-02).

They wrap the same engine the local app runs (`analysis.pipeline.analyse_audio`,
`planner.choose.choose_transition`); `export.render` joins the parts the player plays
(`workers.export_join`) and runs no engine at all. They read and write files only
through the job context: `ctx.open_input(key)` for a stored object, or the claim's signed URL
(`ctx.download_input(name)`) behind the gateway, and `ctx.publish(...)` for outputs, which uses the
worker's `ArtifactStore` when it has one and the gateway's signed upload slot when it doesn't.

Input references (no paths or URLs; every source names its SHA-256 and is checked against it):

- `analyse.song`: `{"source_sha256", "source_key"?}`; the source is input `source` (or slot 0).
- `seam.render`: `{"a": side, "b": side, "style"?}`.
- `export.render`: `{"timeline": [part, ...]}` (`workers.export_join`).
- `stems.window`: one window of a stored song split into four stems (`workers.stems_window`).

A side is `{"source_sha256", "source_key"?, "analysis_key"?, "title"?, "artist"?, "genre"?}`;
without keys the worker downloads inputs named `{side}` and `{side}_analysis` (`a`, `a_analysis`,
`song0`, `song0_analysis` and so on). Each source is first normalised to a scratch FLAC by an
ffmpeg that allows local-file protocols only.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import soundfile as sf

from selecta import audio
from selecta.analysis.song import SongInfo
from selecta.config import (
    ANALYSIS_KEY_VERSION,
    ANALYSIS_VERSION,
    FEATURES_REVISION,
    SAMPLE_RATE,
)
from selecta.seam_kinds import RENDER_VERSION
from selecta.work.model import Job
from selecta.work.provenance import build as build_provenance
from selecta.workers.analysis_file import (  # noqa: F401 - this module's public names
    SUMMARY_FIELDS,
    song_from_analysis,
)
from selecta.workers.context import Handler, InputInvalid, JobContext, run_tool
from selecta.workers.export_join import EXPORT_VERSION, render_export  # noqa: F401 - re-exported

if TYPE_CHECKING:
    # The pipeline loads torch, librosa and the beat model: only `analyse.song` runs it, so
    # it is imported there and an export or seam worker never pays for it (T-20261130-3b7b).
    from selecta.analysis.pipeline import Analysers, Earlier

SHA256 = re.compile(r"[0-9a-f]{64}")


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _sha256_of(path: Path, ctx: JobContext) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ctx.check_in()
            digest.update(chunk)
    return digest.hexdigest()


def _source_hash(ref: Any, what: str) -> str:
    value = ref.get("source_sha256") if isinstance(ref, Mapping) else None
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise InputInvalid(f"The {what} must name its original's SHA-256.")
    return value


def _fetch(ctx: JobContext, key: Any, selector: str | int, name: str) -> Path:
    """A private copy in scratch of a stored object (by key) or a claimed input (by name)."""
    destination = ctx.scratch / name
    if isinstance(key, str):
        with ctx.open_input(key) as path:
            shutil.copyfile(path, destination)
        return destination
    return ctx.download_input(selector, destination)


def normalise(source: Path, output: Path, ffmpeg: str = "ffmpeg",
              ctx: JobContext | None = None) -> Path:
    """The source as stereo 24-bit FLAC at the engine rate, reading local files only.

    Engine code then decodes this scratch copy with its own decoder, so an uploaded playlist or
    container can never make it read from the network. With `ctx` (every worker call) ffmpeg
    runs under `run_tool`: stopped at once by a cancel or the job's runtime limit, so a file
    that makes it hang never holds a worker past its job's limit.
    """
    command = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        "wav,flac,mp3,mov,ogg,aac,aiff,ape,wv",
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-ac",
        "2",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "flac",
        "-sample_fmt",
        "s32",
        "-bits_per_raw_sample",
        "24",
        "-threads",
        "1",
        str(output),
    ]
    failure = "The original could not be decoded."
    if ctx is not None:
        run_tool(command, ctx, failure)
    elif subprocess.run(command, capture_output=True, check=False).returncode != 0:
        raise InputInvalid(failure)
    if not output.is_file() or output.stat().st_size == 0:
        raise InputInvalid(failure)
    return output


class _CheckedSource:
    """One source downloaded, checked against its SHA-256 and normalised for the engine."""

    def __init__(self, ctx: JobContext, ref: Any, selector: str, ffmpeg: str,
                 identify: bool = False):
        self.sha256 = _source_hash(ref, f"song {selector!r}")
        original = _fetch(ctx, ref.get("source_key"), selector, f"{selector}.original")
        if _sha256_of(original, ctx) != self.sha256:
            raise InputInvalid("A source checksum does not match the job.")
        ctx.check_in()
        # the stored original's audio id (library.audio_identity), so the server can match the
        # song by its audio as a device does; worked out before the original is let go
        self.audio_id = _audio_id(original) if identify else None
        self.path = normalise(original, ctx.scratch / f"{selector}.flac", ffmpeg, ctx)
        original.unlink(missing_ok=True)


def _audio_id(path: Path) -> str | None:
    from selecta import flags
    from selecta.library.audio_identity import audio_id

    if not flags.on("library.audio_identity"):
        return None  # off: no audio id is computed, sent or stored (audio-identity.md)
    try:
        return audio_id(path)
    except OSError:
        return None


# --- analyse.song --------------------------------------------------------------------------------


def default_analysers() -> Analysers:
    """The pinned beat model from the image; key falls back to chroma (S-KEY isn't pinned)."""
    from selecta.analysis.beats import BeatTracker
    from selecta.analysis.pipeline import Analysers

    return Analysers(beats=BeatTracker("small0"), key=None)


def _reuse_shared(
    ctx: JobContext, ref: Mapping, analysers: Callable[[], Analysers]
) -> dict | None:
    """The answer of `analyse` from a shared analysis of the same file, when the job names one
    and its bytes check out; None to analyse the file itself."""
    shared_hit = ref.get("shared_analysis")
    if not (
        isinstance(shared_hit, Mapping)
        and shared_hit.get("shared_key")
        and shared_hit.get("blob_sha256")
    ):
        return None
    cached_path = ctx.scratch / "shared_analysis.npz"
    try:
        with ctx.open_input(str(shared_hit["shared_key"])) as local_shared:
            if _sha256_of(local_shared, ctx) == str(shared_hit["blob_sha256"]):
                cached_path.write_bytes(local_shared.read_bytes())
    except Exception:  # noqa: BLE001 - an unreadable shared copy is analysed afresh
        # a shared copy that can't be read or checked is analysed afresh, never trusted
        cached_path.unlink(missing_ok=True)
    if cached_path.is_file():
        with np.load(cached_path) as data:
            summary = json.loads(str(data["summary"]))
        source_sha = _source_hash(ref, "song 'source'")
        input_hash = _hash({"source_sha256": source_sha, "analysis": ANALYSIS_KEY_VERSION})
        provenance = build_provenance(
            inputs={"source": source_sha},
            # the shared copy was made at this very spec (`hosted_analysis_cache`), which
            # names the analysis version and the features revision
            versions={"analysis": ANALYSIS_VERSION, "features": FEATURES_REVISION,
                      "cache": "shared_verified"},
            models={"beats": getattr(analysers().beats, "checkpoint", "small0")},
        )
        artifact = ctx.publish(
            "analysis", input_hash, cached_path, "analysis.npz", provenance=provenance
        )
        ctx.progress(3, 3)
        return {
            "input_hash": input_hash,
            "keys": artifact.keys,
            "bpm": summary.get("bpm"),
            "camelot": summary.get("camelot"),
            "lufs": summary.get("lufs"),
            "peak_db": summary.get("peak_db"),
            "checksum": artifact.checksum,
            "reused_shared_analysis": True,
            # the song's audio id, as an analysis of its own file would say (T-20261203-2e7b)
            **(
                {"audio_id": shared_hit["audio_id"]}
                if isinstance(shared_hit.get("audio_id"), str) and shared_hit["audio_id"]
                else {}
            ),
        }
    return None


def analyse(
    job: Job, ctx: JobContext, *, analysers: Callable[[], Analysers], ffmpeg: str = "ffmpeg"
) -> dict:
    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Analysis input must be an object.")
    ctx.check_in()
    reused = _reuse_shared(ctx, ref, analysers)
    if reused is not None:
        return reused
    source = _CheckedSource(ctx, ref, "source", ffmpeg, identify=True)
    # a refresh (`hosted_render.prepare_songs`): the beats the song's older analysis found, so
    # only the bar features, key and loudness are measured again and Beat This never runs
    earlier = _earlier(ctx, ref.get("earlier_analysis"))
    try:
        stereo = audio.decode(source.path)
    except audio.DecodeError as error:
        raise InputInvalid("The original could not be decoded.") from error
    ctx.progress(1, 3)
    ctx.check_in()
    from selecta.analysis.pipeline import Analysers, analyse_audio

    if earlier is None:
        tools = analysers()
        checkpoint = str(getattr(tools.beats, "checkpoint", "small0"))
        result = analyse_audio(stereo, tools)
    else:
        kept, checkpoint = earlier
        # no model is loaded: the kept beats stand in for the tracker, the chroma key is redone
        result = analyse_audio(stereo, Analysers(beats=None, key=None), kept)  # type: ignore[arg-type]
    if result is None:
        raise InputInvalid("No steady beat was found in this song.")
    ctx.check_in()
    ctx.progress(2, 3)
    grid, features = result.grid, result.features
    summary = {
        "bpm": round(grid.bpm, 2),
        "constant_tempo": int(grid.constant_tempo),
        "grid_confidence": round(grid.confidence, 3),
        "beats_per_bar": grid.beats_per_bar,
        "key": result.key.name,
        "camelot": result.key.camelot,
        "key_confidence": round(result.key.confidence, 3),
        "lufs": round(result.lufs, 2),
        "peak_db": round(result.peak_db, 2),
        "energy": round(features.energy, 3),
        "sections": features.sections,
        "duration": stereo.shape[0] / SAMPLE_RATE,
        # which bar features the file holds, so the server keeps its facts as that revision
        # (`facts_store.facts_from_hosted_analysis`)
        "features_revision": FEATURES_REVISION,
    }
    output = ctx.scratch / "analysis.npz"
    # the drum pattern and swing, as the Desktop saves them (`features.rhythm_bars`); they only
    # travel as a pair, and a file without them reads as no opinion on rhythm
    rhythm = (
        {"pattern_bars": features.pattern_bars.astype(np.float16),
         "swing_bars": features.swing_bars.astype(np.float16)}
        if features.pattern_bars is not None and features.swing_bars is not None else {}
    )
    extra_bars = {
        **(
            {"vocal_bars": features.vocal_bars.astype(np.float16)}
            if features.vocal_bars is not None else {}
        ),
        **(
            {"keyness_bars": features.keyness_bars.astype(np.float16)}
            if features.keyness_bars is not None else {}
        ),
        **(
            {"centroid_bars": features.centroid_bars.astype(np.float32)}
            if features.centroid_bars is not None else {}
        ),
        **(
            {"sub_bass_bars": features.sub_bass_bars.astype(np.float16)}
            if features.sub_bass_bars is not None else {}
        ),
        # bass and treble against the middle in dB (`features.tone_bars`), as measured
        **{
            name: getattr(features, name).astype(np.float32)
            for name in ("tone_low_bars", "tone_high_bars")
            if getattr(features, name) is not None
        },
    }
    np.savez_compressed(
        output,
        **rhythm,
        **extra_bars,
        beats=grid.beats,
        bar_starts=grid.bar_starts.astype(np.int32),
        raw_beats=grid.raw_beats.astype(np.float32),
        raw_downbeats=grid.raw_downbeats.astype(np.float32),
        chroma_bars=features.chroma_bars.astype(np.float16),
        mfcc_bars=features.mfcc_bars.astype(np.float16),
        energy_bars=features.energy_bars.astype(np.float16),
        rms_db_bars=features.rms_db_bars.astype(np.float16),
        low_share_bars=features.low_share_bars.astype(np.float16),
        peaks=_waveform_peaks(stereo.mean(axis=1)),
        summary=np.array(json.dumps(summary)),
    )
    input_hash = _hash({"source_sha256": source.sha256, "analysis": ANALYSIS_KEY_VERSION})
    provenance = build_provenance(
        inputs={"source": source.sha256},
        # the server refreshes an analysis whose versions are older than its own
        # (`hosted_render.prepare_songs`)
        versions={"analysis": ANALYSIS_VERSION, "features": FEATURES_REVISION},
        models={"beats": checkpoint},
    )
    artifact = ctx.publish("analysis", input_hash, output, "analysis.npz", provenance=provenance)
    ctx.progress(3, 3)
    found = {
        "input_hash": input_hash,
        "keys": artifact.keys,
        "bpm": summary["bpm"],
        "camelot": summary["camelot"],
        # what a player needs to play the song at its mix level (SongInfo.gain_db)
        "lufs": summary["lufs"],
        "peak_db": summary["peak_db"],
        "checksum": artifact.checksum,
    }
    if source.audio_id:
        # a worker has no database: the server keeps the song's facts from this file and
        # matches the song by this id too (hosted_facts)
        found["audio_id"] = source.audio_id
    return found


def _waveform_peaks(mono: np.ndarray):
    from selecta.analysis.features import waveform_peaks

    return waveform_peaks(mono)


def _earlier(ctx: JobContext, ref: Any) -> tuple[Earlier, str] | None:
    """The raw beats of the song's older hosted analysis, named in a refresh job as
    `{"key": analysis object key}`, and the beat model it says found them; None for a first
    analysis. The key is checked to be this workspace's (`ctx.open_input`); the song is keyed
    again, since the chroma key is cheap and may be what changed."""
    if ref is None:
        return None
    key = ref.get("key") if isinstance(ref, Mapping) else None
    if not isinstance(key, str) or not key:
        raise InputInvalid("A refresh must name the older analysis it keeps the beats of.")
    try:
        with ctx.open_input(key) as path, np.load(path) as data:
            beats = data["raw_beats"].astype(np.float64)
            downbeats = data["raw_downbeats"].astype(np.float64)
    except (OSError, ValueError, KeyError) as error:
        raise InputInvalid("The older analysis could not be read.") from error
    if beats.ndim != 1 or downbeats.ndim != 1 or beats.size < 2:
        raise InputInvalid("The older analysis holds no beats to keep.")
    model = ref.get("beats") if isinstance(ref.get("beats"), str) else "small0"
    from selecta.analysis.pipeline import Earlier

    return Earlier(beats, downbeats, None), model


# --- seam.render ---------------------------------------------------------------------------------


def _song(ctx: JobContext, side: Any, name: str, number: int, ffmpeg: str,
          core: bool = False) -> SongInfo:
    if not isinstance(side, Mapping):
        raise InputInvalid(f"Song {name!r} must be an object.")
    source = _CheckedSource(ctx, side, name, ffmpeg)
    analysis = _fetch(ctx, side.get("analysis_key"), f"{name}_analysis", f"{name}.npz")
    if core:
        from selecta.workers.engine_core import song_from_facts

        return song_from_facts(analysis, source.path, number, side)
    return song_from_analysis(analysis, source.path, number, side)


def _versions() -> dict[str, int]:
    return {"analysis": ANALYSIS_VERSION, "render": RENDER_VERSION}


def _key_versions() -> dict[str, int]:
    """The versions a seam's input hash names (`hosted_render.seam_hash`, the server's rule): the
    analysis by its pinned key version, so a newer analysis refreshed in place (its beats kept,
    `config.ANALYSIS_KEY_VERSION`) leaves every seam made from it found, and the render's own."""
    return {"analysis": ANALYSIS_KEY_VERSION, "render": RENDER_VERSION}


def _played_before(ctx_map: Mapping[str, Any]) -> tuple[list[Any] | None, float | None]:
    """The mix so far a seam's context carries (`hosted_mix_seams`): each earlier transition as
    the technique ledger keeps it (`techniques.Played`), and the second of the mix this one plays
    at. Anything malformed is read as nothing."""
    from selecta.planner_core import techniques

    def seconds(value: Any) -> float | None:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        return float(value) if ok and np.isfinite(value) else None

    raw = ctx_map.get("played")
    played = None
    if isinstance(raw, (list, tuple)):
        played = [
            techniques.played(
                str(one["move"]),
                {techniques.META_KEY: [str(name) for name in one.get("techniques") or ()
                                       if isinstance(name, str)]},
                seconds(one.get("at")),
            )
            for one in raw
            if isinstance(one, Mapping) and isinstance(one.get("move"), str) and one["move"]
        ]
    return played or None, seconds(ctx_map.get("at"))


MAX_WARP_POINTS = 2_000


def _played(script) -> dict:
    """What a player joining the clip to the songs' own files needs beyond the cues
    (`hosted_pairs`): the level each song was rendered at (exact), the clip second the ear moves
    to B (the overlap's end), and B's warp from clip seconds to its own (left out when long)."""
    import math

    found: dict[str, Any] = {"switch_at": round(float(script.overlap[1]), 4)}
    gains = (float(script.a.song.gain_db), float(script.b.song.gain_db))
    if all(math.isfinite(gain) for gain in gains):
        found["levels"] = {"a_gain_db": gains[0], "b_gain_db": gains[1]}
    output, source = script.b.warp.output, script.b.warp.source
    if 2 <= len(output) <= MAX_WARP_POINTS:
        found["b_warp"] = {"output": [round(float(t), 4) for t in output],
                           "source": [round(float(t), 4) for t in source]}
    meta = getattr(script, "meta", None)
    moved = meta.get("key_move") if isinstance(meta, Mapping) else None
    key_move = getattr(script.b, "key_move", None)
    if isinstance(moved, Mapping) and key_move is not None:
        # a key-moved blend (cloud.key_moved_blend): how far B moved, when it was back in its own
        # key, and the words the player shows for it (`hosted_pairs._key_move`)
        found["key_move"] = {"semitones": int(moved.get("semitones") or 0),
                             "back": round(float(key_move.back), 4),
                             "words": str(moved.get("words") or "")[:300]}
    return found


def render_seam(job: Job, ctx: JobContext, *, ffmpeg: str = "ffmpeg") -> dict:
    import time

    from selecta.workers import engine_core, engine_seams, engine_studio

    # the render budget runs from the job's start, songs fetched and decoded included (C9)
    deadline = time.monotonic() + engine_core.render_budget_s()
    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Seam input must be an object.")
    style = ref.get("style")
    if style is not None and not isinstance(style, str):
        raise InputInvalid("A seam style must be a name.")
    if style == engine_studio.STUDIO_STYLE and ref.get("shape") is not None:
        return engine_studio.render_studio_seam(job, ctx, ffmpeg=ffmpeg)
    # `cloud.hosted_brain` on the server: the planner core's loop (engine_core); a job without
    # the mark (every kiosk seam, and hosted seams with the flag off) renders as before
    core = ref.get("brain") == engine_core.MARK
    ctx.check_in()
    a = _song(ctx, ref.get("a"), "a", 1, ffmpeg, core)
    b = _song(ctx, ref.get("b"), "b", 2, ffmpeg, core)
    ctx.progress(1, 2)
    if core:
        ctx_map = ref.get("mix_context") if isinstance(ref.get("mix_context"), Mapping) else {}
        leave_after = (
            float(ctx_map["leave_after"])
            if isinstance(ctx_map.get("leave_after"), (int, float))
            else None
        )
        used_moves = (
            {str(k): int(v) for k, v in ctx_map["used_moves"].items()}
            if isinstance(ctx_map.get("used_moves"), Mapping)
            else None
        )
        recent_moves = (
            tuple(str(m) for m in ctx_map["recent_moves"] if isinstance(m, str) and m)
            if isinstance(ctx_map.get("recent_moves"), (list, tuple))
            else None
        )
        avoid_moves = (
            {str(m) for m in ctx_map["avoid_moves"]}
            if isinstance(ctx_map.get("avoid_moves"), (list, tuple, set))
            else None
        )
        preferred_moves = (
            {str(m) for m in ctx_map["preferred_moves"]}
            if isinstance(ctx_map.get("preferred_moves"), (list, tuple, set))
            else None
        )
        # the bars two songs share when the member said their chords line up
        # (cloud.harmonic_answers_shape_mixes); anything malformed is read as nothing. Whether
        # B may be moved to meet A is the context's to say (cloud.key_moved_blend), since the
        # seam's hash is made from it
        from selecta.hosted_stems import stems_marked
        from selecta.planner_core.chord_answers import Lined

        played, now = _played_before(ctx_map)

        take, engine_name = (
            engine_core.core_seam(
                a,
                b,
                style,
                leave_after=leave_after,
                used_moves=used_moves,
                recent_moves=recent_moves,
                avoid_moves=avoid_moves,
                preferred_moves=preferred_moves,
                chords=Lined.from_list(ctx_map.get("chords")),
                key_move=ctx_map.get("key_move") is True,
                stems=stems_marked(ctx_map),
                played=played,
                now=now,
                deadline=deadline,
            ),
            engine_core.ENGINE,
        )
    else:
        # The local app's own move choice (engine_seams): blends and effects placed and
        # beat-tightened as the local app places them, falling back to a clean cut.
        take = engine_seams.best_seam(a, b, style, deadline=deadline)
        engine_name = engine_seams.ENGINE
    ctx.check_in()
    output = ctx.scratch / "seam.flac"
    sf.write(output, take.rendered.audio, SAMPLE_RATE, subtype="PCM_24")
    hashes = {"a": ref["a"]["source_sha256"], "b": ref["b"]["source_sha256"]}
    mix_ctx = ref.get("mix_context") if isinstance(ref.get("mix_context"), Mapping) else None
    craft = ref.get("craft") if isinstance(ref.get("craft"), str) else ""
    tone = ref.get("tone") if isinstance(ref.get("tone"), str) else ""
    extra = engine_core.hash_part(ref["a"], ref["b"], mix_ctx, craft, tone) if core else {}
    input_hash = _hash({**hashes, "style": style, **_key_versions(), **extra})
    # Where native playback of A hands over to the clip and of B takes over after it, so a
    # player that plays the songs and the clip as separate files can join them (ADR-0446).
    cues = {
        "a_source_start": round(take.rendered.script.a_source_start, 4),
        "b_source_end": round(take.rendered.script.b_source_end, 4),
        "seconds": round(take.rendered.seconds, 4),
        # the clip's own length in samples: 4 decimals of seconds can be 2 samples out, and the
        # hosted timeline starts the parts after it here (hosted_timeline.clip_seconds)
        "frames": int(take.rendered.audio.shape[0]),
    }
    checks_payload = [
        {
            "name": c.name,
            "passed": bool(c.passed),
            "value": round(float(c.value), 3),
            "limit": round(float(c.limit), 3),
            **({"unit": c.unit} if getattr(c, "unit", None) else {}),
            **({"fix": c.fix} if getattr(c, "fix", None) else {}),
            **({"detail": c.detail} if getattr(c, "detail", None) else {}),
        }
        for c in take.report.checks
    ]
    provenance = build_provenance(
        inputs=hashes,
        versions=_versions(),
        settings={
            "style": style or "auto", "cues": cues, "engine": engine_name, "move": take.move,
            "engine_rev": 2,
            "passed": bool(take.report.passed), "fell_back": take.fell_back,
            "why": take.why[:300], "tried": take.tried[:8], "checks": checks_payload,
            **_played(take.rendered.script),
            "techniques": _techniques(take),
            "variations": _variations(take),
        },
    )
    artifact = ctx.publish("seam", input_hash, output, "seam.flac", provenance=provenance)
    ctx.progress(2, 2)
    return {
        "input_hash": input_hash,
        "keys": artifact.keys,
        "style": take.rendered.script.style,
        "move": take.move,
        "engine": engine_name,
        "engine_rev": 2,
        "why": take.why[:300],
        "audit_passed": bool(take.report.passed),
        "fell_back": take.fell_back,
        "checks": checks_payload,
        "tried": take.tried[:8],
        "techniques": _techniques(take),
        "not_on_server": take.skipped,
        "seconds": round(take.rendered.seconds, 3),
        "checksum": artifact.checksum,
    }


def _techniques(take) -> list[str]:
    """What the seam used beyond its move, as the technique ledger counts it (its move, then what
    its script lists, `techniques.techniques_of`): the mix's later seams read it (C3)."""
    from selecta.planner_core.techniques import techniques_of

    meta = getattr(take.rendered.script, "meta", None)
    return list(techniques_of(str(take.move), meta if isinstance(meta, Mapping) else None))[:16]


def _variations(take) -> dict[str, Any]:
    """The variations the seam was made with, as its script records them (`variations.META_KEY`):
    the account's memory learns its ratings by them (`SeamMemory.learn`)."""
    from selecta.planner_core.variations import META_KEY

    meta = getattr(take.rendered.script, "meta", None)
    listed = meta.get(META_KEY) if isinstance(meta, Mapping) else None
    if not isinstance(listed, Mapping):
        return {}
    return {str(move): dict(entry) for move, entry in listed.items() if isinstance(entry, Mapping)}


def handlers(
    *, ffmpeg: str = "ffmpeg", analysers: Callable[[], Analysers] | None = None
) -> dict[str, Handler]:
    """The engine handlers; the analysers load once, on the first analysis job."""
    loaded: list[Analysers] = []

    def once() -> Analysers:
        if not loaded:
            loaded.append((analysers or default_analysers)())
        return loaded[0]

    return {
        "analyse.song": lambda job, ctx: analyse(job, ctx, analysers=once, ffmpeg=ffmpeg),
        "seam.render": lambda job, ctx: render_seam(job, ctx, ffmpeg=ffmpeg),
        "studio.session": lambda job, ctx: _studio_session(job, ctx, ffmpeg),
        # joins the parts the player plays (export_join): no engine, no ffmpeg
        "export.render": lambda job, ctx: render_export(job, ctx),
        # Spleeter on one window (stems_window, cloud.hosted_stems); the model loads on first use
        "stems.window": lambda job, ctx: _stems_window(job, ctx, ffmpeg),
    }


def _studio_session(job: Job, ctx: JobContext, ffmpeg: str) -> dict:
    from selecta.workers.engine_studio import prepare_studio

    return prepare_studio(job, ctx, ffmpeg=ffmpeg)


def _stems_window(job: Job, ctx: JobContext, ffmpeg: str) -> dict:
    from selecta.workers.stems_window import separate_window

    return separate_window(job, ctx, ffmpeg=ffmpeg)
