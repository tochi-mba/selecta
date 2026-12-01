"""Cloud Stem Studio orchestration (`stem_studio` for Cloud Storage mixes).

Manages content-addressed `studio_session` + `studio_stem` R2 artifacts, enqueues
`studio.session` jobs on `Lane.INTERACTIVE`, streams individual stems with tenant isolation,
runs server-side auto-arrange / fine-tune (`selecta.arrange`), and submits `seam.render`
jobs for custom `stem_studio` shapes reusing the already-separated stems.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from selecta import arrange, hosted_pairs, hosted_render, hosted_status, studio
from selecta.persistence import transaction
from selecta.scheduling.policy import Lane
from selecta.storage.keys import Bucket, original_key, validate_key, workspace_of
from selecta.work.enqueue import JobSpec
from selecta.workers import engine_studio


def _side_ref(workspace_id: str, song: dict[str, Any]) -> dict[str, Any]:
    name = song.get("display_name") or "Untitled"
    artist, _, title = name.rpartition(" - ")
    built: dict[str, Any] = {
        "source_key": original_key(workspace_id, song["id"]),
        "source_sha256": song["sha256"],
        "analysis_key": song["analysis_key"],
        "title": Path(title or name).stem[:120],
        "artist": artist or None,
    }
    if isinstance(song.get("genre"), str) and song["genre"].strip():
        built["genre"] = song["genre"].strip()
    return built


def _read_json(client, buckets, key: str, workspace_id: str,
               read_object: Callable[[str, Path], Path] | None = None) -> dict[str, Any]:
    if validate_key(key) is not Bucket.DERIVED or workspace_of(key) != workspace_id:
        raise LookupError("Studio session artifact is outside this workspace.")
    with tempfile.TemporaryDirectory(prefix="selecta-studio-meta-") as temp:
        target = Path(temp) / "session.json"
        if read_object is not None:
            read_object(key, target)
        else:
            client.get_object(buckets.derived, key, target)
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise LookupError("Studio session metadata is invalid.")
        return data


def _studio_spec(
    workspace_id: str,
    a: dict[str, Any],
    b: dict[str, Any],
    digest: str,
    exit_bar: int | None,
    entry_bar: int | None,
    created_by: str | None,
) -> JobSpec:
    sa_, sb = _side_ref(workspace_id, a), _side_ref(workspace_id, b)
    outputs = {
        engine_studio.SESSION_NAME: hosted_render._output(engine_studio.SESSION_KIND, digest),
        **{
            name: hosted_render._output(
                engine_studio.STEM_KIND, engine_studio.stem_hash(digest, name)
            )
            for name in engine_studio.STEM_NAMES
        },
    }
    input_ref: dict[str, Any] = {
        "session": digest,
        "exit_bar": exit_bar,
        "entry_bar": entry_bar,
        "a": sa_,
        "b": sb,
        "objects": hosted_render._objects(
            sa_["source_key"], sa_["analysis_key"], sb["source_key"], sb["analysis_key"]
        ),
        "output": hosted_render._output(engine_studio.SESSION_KIND, digest),
        "outputs": outputs,
    }
    return JobSpec(
        workspace_id=workspace_id,
        type=engine_studio.STUDIO_JOB,
        lane=Lane.INTERACTIVE,
        created_by=created_by,
        idempotency_key=f"hosted-studio:{digest}",
        input_ref=input_ref,
    )


def session_state(
    engine: Engine,
    work: hosted_render.Work,
    workspace_id: str,
    a_song_id: int,
    b_song_id: int,
    *,
    exit_bar: int | None = None,
    entry_bar: int | None = None,
    client,
    buckets,
    created_by: str | None = None,
    retry: bool = False,
    read_object: Callable[[str, Path], Path] | None = None,
    saved_shape: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Open or poll a Cloud Stem Studio session for `(a_song_id, b_song_id)`.

    Returns the same shape Desktop's `POST /api/mix/{position}/studio` answers, plus
    `urls` (signed R2 GET links for all 8 stems) when `status == "ready"`.
    """
    found = hosted_pairs.assets_of(engine, workspace_id, [a_song_id, b_song_id])
    missing = [
        side for side, song_id in (("a", a_song_id), ("b", b_song_id)) if song_id not in found
    ]
    if missing:
        raise hosted_pairs.NoCloudCopy(missing)
    ids = [found[a_song_id], found[b_song_id]]
    _brain, playback = hosted_pairs.prepared(
        engine, work, workspace_id, ids, retry=retry, created_by=created_by
    )
    with transaction(engine, workspace_id) as conn:
        songs, _analysed = hosted_pairs.read_songs(conn, workspace_id, ids, playback, read_object)
        if len(songs) < 2:
            have = {song["id"] for song in songs}
            raise hosted_pairs.NoCloudCopy(
                [side for side, i in zip("ab", ids, strict=True) if i not in have]
            )
        a, b = songs[0], songs[1]
        digest = engine_studio.session_hash(a["sha256"], b["sha256"], exit_bar, entry_bar)
        row = hosted_render._artifact(conn, workspace_id, engine_studio.SESSION_KIND, digest)
        job = hosted_render._latest_job(
            conn, workspace_id, engine_studio.STUDIO_JOB, f"hosted-studio:{digest}"
        )
    if row is not None:
        meta_key = hosted_render._first_key(row["keys"])
        if not meta_key:
            raise LookupError("Studio session metadata key is missing.")
        meta = _read_json(client, buckets, meta_key, workspace_id, read_object)
        stems = meta.get("stems") if isinstance(meta.get("stems"), dict) else {}
        urls: dict[str, str] = {}
        for side in engine_studio.SIDES:
            for lane in engine_studio.LANES:
                stem_key = stems.get(f"{side}_{lane}.flac")
                if isinstance(stem_key, str):
                    signed = hosted_render._sign(client, buckets, stem_key, workspace_id)
                    if signed:
                        urls[f"{side}_{lane}"] = signed
        chosen = studio.clean_shape(saved_shape) if saved_shape else None
        return {
            "status": "ready",
            "key": digest,
            "bars": int(meta.get("bars", 8)),
            "cells": int(meta.get("cells", engine_studio.CELLS)),
            "seconds": float(meta.get("seconds", 16.0)),
            "start_shape": meta.get("start_shape") or studio.START_SHAPE,
            "shape": chosen,
            "urls": urls,
        }

    if not (a.get("analysis_key") and b.get("analysis_key")):
        return {
            "status": "queued",
            "key": digest,
            "eta": {"seconds": 60, "low": 30, "high": 120},
        }

    why_new = hosted_status.needs_new(
        False,
        job,
        hosted_render._output(engine_studio.SESSION_KIND, digest),
        retry=retry,
    )
    if why_new is not None:
        spec = _studio_spec(workspace_id, a, b, digest, exit_bar, entry_bar, created_by)
        _job_id, refused = hosted_render._make(work, spec, job)
        if refused:
            return {"status": "failed", "key": digest, "error": refused}
        return {
            "status": "queued",
            "key": digest,
            "eta": {"seconds": 45, "low": 20, "high": 90},
        }

    state_info = hosted_render._state(None, job)
    raw_state = state_info["state"]
    if raw_state == "running":
        return {
            "status": "rendering",
            "key": digest,
            "eta": {"seconds": 35, "low": 15, "high": 75},
        }
    if raw_state == "failed":
        return {
            "status": "failed",
            "key": digest,
            "error": state_info.get("why") or "Could not prepare stems for this transition.",
        }
    return {
        "status": "queued",
        "key": digest,
        "eta": {"seconds": 45, "low": 20, "high": 90},
    }


def read_stem_bytes(
    engine: Engine,
    workspace_id: str,
    key: str,
    side: str,
    lane: str,
    *,
    client,
    buckets,
    read_object: Callable[[str, Path], Path] | None = None,
) -> bytes | None:
    """Return the raw FLAC bytes for one stem of a workspace's studio session, or None."""
    if side not in engine_studio.SIDES or lane not in engine_studio.LANES:
        return None
    with transaction(engine, workspace_id) as conn:
        row = hosted_render._artifact(conn, workspace_id, engine_studio.SESSION_KIND, key)
    if row is None:
        return None
    meta_key = hosted_render._first_key(row["keys"])
    if not meta_key:
        return None
    meta = _read_json(client, buckets, meta_key, workspace_id, read_object)
    stems = meta.get("stems") if isinstance(meta.get("stems"), dict) else {}
    stem_key = stems.get(f"{side}_{lane}.flac")
    if not isinstance(stem_key, str):
        return None
    if validate_key(stem_key) is not Bucket.DERIVED or workspace_of(stem_key) != workspace_id:
        return None
    with tempfile.TemporaryDirectory(prefix="selecta-studio-stem-") as temp:
        target = Path(temp) / f"{side}_{lane}.flac"
        if read_object is not None:
            read_object(stem_key, target)
        else:
            client.get_object(buckets.derived, stem_key, target)
        return target.read_bytes()


def tune_session(
    engine: Engine,
    workspace_id: str,
    key: str,
    *,
    client,
    buckets,
    titles: dict[str, str],
    shape: dict[str, Any] | None = None,
    read_object: Callable[[str, Path], Path] | None = None,
) -> dict[str, Any]:
    """Auto-arrange or fine-tune a ready Cloud Studio session using `selecta.arrange`."""
    with transaction(engine, workspace_id) as conn:
        row = hosted_render._artifact(conn, workspace_id, engine_studio.SESSION_KIND, key)
    if row is None:
        raise LookupError("The stems aren't ready yet.")
    meta_key = hosted_render._first_key(row["keys"])
    if not meta_key:
        raise LookupError("The stems aren't ready yet.")
    meta = _read_json(client, buckets, meta_key, workspace_id, read_object)
    stems = meta.get("stems") if isinstance(meta.get("stems"), dict) else {}
    seconds = float(meta.get("seconds", 16.0))
    with tempfile.TemporaryDirectory(prefix="selecta-studio-tune-") as temp:
        folder = Path(temp)
        for name in engine_studio.STEM_NAMES:
            stem_key = stems.get(name)
            if (
                not isinstance(stem_key, str)
                or validate_key(stem_key) is not Bucket.DERIVED
                or workspace_of(stem_key) != workspace_id
            ):
                raise LookupError("The stems have been cleared. Open this again.")
            target = folder / name
            if read_object is not None:
                read_object(stem_key, target)
            else:
                client.get_object(buckets.derived, stem_key, target)
        hearing = arrange.listen(folder, seconds)
    known = arrange.Taste()
    if shape is None:
        made = arrange.arrangements(hearing, known)[0]
        return {"shape": made, "changes": []}
    before = studio.clean_shape(shape)
    known.anchor = arrange.as_array(before)
    after = arrange.as_shape(arrange.tune(arrange.as_array(before), hearing, known))
    return {"shape": after, "changes": arrange.what_changed(before, after, hearing, titles)}


def studio_seam_spec(
    engine: Engine,
    workspace_id: str,
    a: dict[str, Any],
    b: dict[str, Any],
    shape: dict[str, Any],
    *,
    exit_bar: int | None = None,
    entry_bar: int | None = None,
    lane: Lane = Lane.INTERACTIVE,
    created_by: str | None = None,
    client,
    buckets,
    read_object: Callable[[str, Path], Path] | None = None,
) -> tuple[JobSpec, str]:
    """Build a `seam.render` JobSpec for a `stem_studio` shape using the cached studio stems."""
    cleaned = studio.clean_shape(shape)
    session_id = engine_studio.session_hash(a["sha256"], b["sha256"], exit_bar, entry_bar)
    with transaction(engine, workspace_id) as conn:
        row = hosted_render._artifact(conn, workspace_id, engine_studio.SESSION_KIND, session_id)
    if row is None:
        raise LookupError("The stems aren't ready yet.")
    session_key = hosted_render._first_key(row["keys"])
    if not session_key:
        raise LookupError("The stems aren't ready yet.")
    meta = _read_json(client, buckets, session_key, workspace_id, read_object)
    stems = meta.get("stems") if isinstance(meta.get("stems"), dict) else {}
    if set(stems) != set(engine_studio.STEM_NAMES):
        raise LookupError("The stems have been cleared. Open this again.")
    for stem_key in stems.values():
        if (
            not isinstance(stem_key, str)
            or validate_key(stem_key) is not Bucket.DERIVED
            or workspace_of(stem_key) != workspace_id
        ):
            raise LookupError("The stems have been cleared. Open this again.")
    sa_, sb = _side_ref(workspace_id, a), _side_ref(workspace_id, b)
    core = engine_studio.shape_part(cleaned, session_id)
    digest = hosted_render.seam_hash(a["sha256"], b["sha256"], engine_studio.STUDIO_STYLE, core)
    input_ref: dict[str, Any] = {
        "style": engine_studio.STUDIO_STYLE,
        "shape": cleaned,
        "studio": {
            "session": session_id,
            "session_key": session_key,
            "stems": stems,
            "exit_bar": exit_bar,
            "entry_bar": entry_bar,
        },
        "a": sa_,
        "b": sb,
        "objects": hosted_render._objects(
            sa_["source_key"],
            sa_["analysis_key"],
            sb["source_key"],
            sb["analysis_key"],
            session_key,
            *stems.values(),
        ),
        "output": hosted_render._output("seam", digest),
    }
    return (
        JobSpec(
            workspace_id=workspace_id,
            type=hosted_render.SEAM,
            lane=lane,
            created_by=created_by,
            idempotency_key=f"hosted-seam:{digest}",
            input_ref=input_ref,
        ),
        digest,
    )


def enqueue_studio_seam(
    engine: Engine,
    work: hosted_render.Work,
    workspace_id: str,
    a_song_id: int,
    b_song_id: int,
    shape: dict[str, Any],
    *,
    exit_bar: int | None = None,
    entry_bar: int | None = None,
    client,
    buckets,
    created_by: str | None = None,
    read_object: Callable[[str, Path], Path] | None = None,
) -> dict[str, Any]:
    """Queue (or reuse) a `seam.render` job for a custom Studio grid shape."""
    from selecta.engine_store.hosted_seams import worker_seam_key

    found = hosted_pairs.assets_of(engine, workspace_id, [a_song_id, b_song_id])
    missing = [
        side for side, song_id in (("a", a_song_id), ("b", b_song_id)) if song_id not in found
    ]
    if missing:
        raise hosted_pairs.NoCloudCopy(missing)
    ids = [found[a_song_id], found[b_song_id]]
    _brain, playback = hosted_pairs.prepared(
        engine, work, workspace_id, ids, created_by=created_by
    )
    with transaction(engine, workspace_id) as conn:
        songs, _analysed = hosted_pairs.read_songs(conn, workspace_id, ids, playback, read_object)
        if len(songs) < 2:
            have = {song["id"] for song in songs}
            raise hosted_pairs.NoCloudCopy(
                [side for side, i in zip("ab", ids, strict=True) if i not in have]
            )
        a, b = songs[0], songs[1]
    spec, digest = studio_seam_spec(
        engine,
        workspace_id,
        a,
        b,
        shape,
        exit_bar=exit_bar,
        entry_bar=entry_bar,
        lane=Lane.INTERACTIVE,
        created_by=created_by,
        client=client,
        buckets=buckets,
        read_object=read_object,
    )
    with transaction(engine, workspace_id) as conn:
        existing = hosted_render._artifact(conn, workspace_id, "seam", digest)
        job = hosted_render._latest_job(
            conn, workspace_id, hosted_render.SEAM, f"hosted-seam:{digest}"
        )
    if existing is None:
        hosted_render._make(work, spec, job)
    return {"seam_key": worker_seam_key(digest), "digest": digest, "ready": existing is not None}


__all__ = [
    "enqueue_studio_seam",
    "read_stem_bytes",
    "session_state",
    "studio_seam_spec",
    "tune_session",
]
