"""Verified fingerprint-backed hosted analysis reuse (ADR-0469).

Rules enforced here:
1. Shared binary ``.npz`` files live under tenant-free content-addressed R2 keys
   (``shared/analysis/{spec_version}/{sha256}.npz``) — never workspace object keys.
2. Postgres ``shared_derivations`` rows contain zero workspace/tenant IDs and zero
   user-entered keys, and reads are strictly possession-gated via live server-hashed
   ``assets`` rows in the requesting workspace.
3. Re-tagged files matching by ``audio_id`` must prove decoded timing compatibility
   (duration within ``TIMING_TOLERANCE_S``) before reusing timing-sensitive beat/bar data.
4. Corrupt or missing shared blobs transparently return ``None`` so workers recompute.
5. In ``device`` mode, cache misses never upload audio — this module serves hosted Cloud only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Connection

from selecta.config import ANALYSIS_VERSION, FEATURES_REVISION
from selecta.storage import shared_derivations
from selecta.storage.artifacts import DEFAULT_BUCKETS, Buckets
from selecta.storage.keys import Bucket, shared_analysis_key
from selecta.storage.objects import ObjectClient, R2Error, R2NotFound

KIND_EXACT = "hosted_analysis_npz"
KIND_AUDIO_ID = "hosted_analysis_audio_id"
TIMING_TOLERANCE_S = 0.05


def spec_version(
    *,
    beats_checkpoint: str = "small0",
    key_model: str = "chroma",
    rhythm_fit: bool = False,
    decoder: str = "ffmpeg-1",
) -> str:
    """Deterministic version tag covering every analysis input that can change outputs."""
    payload = json.dumps(
        {
            "analysis": ANALYSIS_VERSION,
            # the bar features a copy holds, so a copy made before the tone bars is never reused
            # for an analysis that should have them
            "features": FEATURES_REVISION,
            "beats": beats_checkpoint,
            "key": key_model,
            "rhythm_fit": bool(rhythm_fit),
            "decoder": decoder,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"v{ANALYSIS_VERSION}_{digest}"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _audio_digest(audio_id: str | None) -> str | None:
    if not audio_id or not isinstance(audio_id, str):
        return None
    if audio_id.startswith("a1:") and len(audio_id) == 67:
        return audio_id[3:].lower()
    return None


def publish_verified_analysis(
    conn: Connection,
    objects: ObjectClient,
    *,
    workspace_id: str,
    asset_id: str,
    source_sha256: str,
    spec: str,
    local_npz_path: Path,
    summary: Mapping[str, Any],
    audio_id: str | None = None,
    buckets: Buckets = DEFAULT_BUCKETS,
) -> dict[str, Any] | None:
    """Publish a server-computed analysis blob to the tenant-free shared prefix and index it."""
    if not local_npz_path.is_file():
        return None
    blob_bytes = local_npz_path.read_bytes()
    blob_sha = hashlib.sha256(blob_bytes).hexdigest()
    key = shared_analysis_key(spec, source_sha256.lower())
    bucket_name = buckets.name(Bucket.DERIVED)
    try:
        objects.put_object(bucket_name, key, blob_bytes)
    except R2Error:
        return None
    entry: dict[str, Any] = {
        "shared_key": key,
        "blob_sha256": blob_sha,
        "byte_size": len(blob_bytes),
        "duration": float(summary.get("duration") or 0.0),
        "bpm": summary.get("bpm"),
        "camelot": summary.get("camelot"),
        "lufs": summary.get("lufs"),
        "peak_db": summary.get("peak_db"),
        "energy": summary.get("energy"),
        "audio_id": audio_id,
    }
    written = shared_derivations.write_shared(
        conn,
        workspace_id=workspace_id,
        asset_id=asset_id,
        sha256=source_sha256.lower(),
        kind=KIND_EXACT,
        analysis_version=spec,
        payload=entry,
        source="server",
    )
    if not written:
        return None
    return entry


def lookup_verified_analysis(
    conn: Connection,
    *,
    workspace_id: str,
    source_sha256: str,
    spec: str,
    audio_id: str | None = None,
    decoded_duration_s: float | None = None,
) -> dict[str, Any] | None:
    """Return verified shared analysis metadata if the workspace proves possession of the original.

    Exact whole-file SHA-256 is checked first. If a re-tagged file matches by ``audio_id``,
    decoded duration must match within ``TIMING_TOLERANCE_S`` before timing-sensitive data
    can be reused.
    """
    exact = shared_derivations.read_shared(
        conn,
        workspace_id=workspace_id,
        sha256=source_sha256.lower(),
        kind=KIND_EXACT,
        analysis_version=spec,
    )
    if isinstance(exact, dict) and exact.get("shared_key") and exact.get("blob_sha256"):
        return {**exact, "match": "exact_sha256"}

    # Re-tagged candidate lookup: requires verified possession of requesting workspace's own asset
    # AND verified audio_id + timing match against another verified entry with identical audio_id.
    if audio_id and decoded_duration_s is not None and decoded_duration_s > 0:
        if not shared_derivations.possession_proven(conn, workspace_id, source_sha256.lower()):
            return None
        import sqlalchemy as sa

        from selecta.storage.schema import shared_derivations as sd_table

        rows = conn.execute(
            sa.select(sd_table.c.payload).where(
                sd_table.c.kind == KIND_EXACT,
                sd_table.c.analysis_version == spec,
            )
        ).scalars()
        for payload in rows:
            if not isinstance(payload, dict):
                continue
            if payload.get("audio_id") != audio_id:
                continue
            cand_dur = payload.get("duration")
            if not isinstance(cand_dur, (int, float)) or cand_dur <= 0:
                continue
            if abs(float(cand_dur) - float(decoded_duration_s)) <= TIMING_TOLERANCE_S:
                if payload.get("shared_key") and payload.get("blob_sha256"):
                    return {**payload, "match": "verified_audio_id"}
    return None


def materialize_in_worker(
    objects: ObjectClient,
    entry: Mapping[str, Any],
    dest: Path,
    *,
    buckets: Buckets = DEFAULT_BUCKETS,
) -> Path | None:
    """Download and checksum-verify a shared analysis blob inside a worker (never the web API).

    Returns ``None`` on missing or corrupt blobs so the worker falls back to fresh analysis.
    """
    key = entry.get("shared_key")
    expected_sha = entry.get("blob_sha256")
    if not isinstance(key, str) or not isinstance(expected_sha, str):
        return None
    try:
        objects.get_object(buckets.name(Bucket.DERIVED), key, dest)
    except (R2NotFound, R2Error, OSError):
        dest.unlink(missing_ok=True)
        return None
    if not dest.is_file() or _file_sha256(dest) != expected_sha:
        dest.unlink(missing_ok=True)
        return None
    return dest


__all__ = [
    "KIND_EXACT",
    "TIMING_TOLERANCE_S",
    "lookup_verified_analysis",
    "materialize_in_worker",
    "publish_verified_analysis",
    "spec_version",
]
