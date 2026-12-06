"""Compressed copies to play on a phone plan (`cloud.data_saver`, T-20261125-5dc9).

A song next to a cloud seam plays from its lossless playback file (`hosted_pairs`: 24-bit FLAC at
44.1 kHz, about 12 MB a minute), so an hour's mix is about 700 MB on a phone plan.
When the player asks for a hand-off with `lite` (web/src/cloud/dataSaver.ts: mobile data, a slow
connection, or the member's choice), each song and, once made, the clip also get a compressed copy:
Opus at 160 kb/s in Ogg, about 1.2 MB a minute, made by one short cpu-light `play.lite` job each,
beside `play.proxy`. The answer names each copy beside its lossless file (`lite`: its signed link
and SHA-256, or null while it is being made), and the player plays a copy wherever it has one.

An Ogg Opus file records its encoder delay (the OpusHead pre-skip) and its exact length (the last
page's granule position). A decoder that honours both gives back the source's samples at the same
positions (at 48 kHz, Opus's own rate), so a song's copy meets its clip's copy at the same second
as the lossless files do (tests/test_hosted_lite.py decodes a copy back to check). A browser that
does not is found by the player's probe (web/src/cloud/liteProbe.ts) and plays lossless.

Copies are derived artifacts of kind `playback_lite`, keyed by their source's SHA-256 (a song's
original, or a clip), and are deleted unused after the same idle days as playback files
(`storage.derived_gc`). Exports never read them: an export joins the lossless files.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from selecta import flags
from selecta.hosted_limits import proxy_run_s
from selecta.scheduling.policy import DEFAULT_URGENCY, Lane
from selecta.storage.keys import workspace_of
from selecta.work import provenance
from selecta.work.enqueue import JobSpec

FLAG = "cloud.data_saver"
JOB = "play.lite"
KIND = "playback_lite"
NAME = "playback.opus"
VERSION = 1
BITRATE = 160_000
RATE = 48_000
"""Opus codes at 48 kHz whatever its source's rate."""


def on() -> bool:
    return flags.on(FLAG)


def settings() -> dict[str, Any]:
    return {"codec": "opus", "container": "ogg", "bitrate": BITRATE, "sample_rate": RATE}


def identity(source_sha256: str) -> tuple[dict[str, Any], str]:
    """A copy's provenance and its input hash, as `play.lite` computes them."""
    hashed = {"source_sha256": source_sha256, "lite_version": VERSION, **settings()}
    digest = hashlib.sha256(json.dumps(hashed, sort_keys=True).encode()).hexdigest()
    made = provenance.build(inputs={"source": source_sha256}, versions={"lite": VERSION},
                            settings=settings())
    return made, digest


@dataclass(frozen=True)
class Source:
    """A stored file to make a copy of (a song's original, or a clip), by its SHA-256."""

    key: str
    sha256: str
    seconds: float | None = None


def copies(work, workspace_id: str, sources: Iterable[Source], *, lane: Lane,
           created_by: str | None) -> dict[str, Any]:
    """Each source's copy (its artifact: keys and checksum) by source SHA-256, or None while it is
    being made: a `play.lite` job is asked for each one not made yet (one per source, its
    idempotency key the copy's input hash). A job admission refuses leaves it None, and the
    player plays the lossless file."""
    found: dict[str, Any] = {}
    for source in sources:
        if source.sha256 in found:
            continue
        _, digest = identity(source.sha256)
        made = work.store.find_artifact(workspace_id, KIND, digest)
        found[source.sha256] = made
        if made is not None:
            continue
        work.submit(JobSpec(
            workspace_id=workspace_id, type=JOB, idempotency_key=digest, lane=lane,
            urgency=DEFAULT_URGENCY[lane], created_by=created_by,
            max_run_s=proxy_run_s(source.seconds),
            input_ref={"objects": [source.key], "source_sha256": source.sha256,
                       "output": {"kind": KIND, "input_hash": digest}}))
    return found


def _own(key: Any, workspace_id: str) -> bool:
    try:
        return isinstance(key, str) and workspace_of(key) == workspace_id
    except ValueError:  # not a key at all (storage.keys.UnsafeKey)
        return False


def add(answer: dict[str, Any], songs: Sequence[Mapping[str, Any]], row, *, work,
        workspace_id: str, lane: Lane, created_by: str | None, client, buckets) -> None:
    """Name each copy beside its lossless file in a `hosted_pairs` answer, asking for the ones not
    made yet (module notes): `files.a.lite`, `files.b.lite` and, with a clip, `clip.lite`, each
    `{url, sha256}` or null. Copies of both songs are asked for at once, before their lossless
    files are made, so neither waits on the other."""
    from selecta import hosted_render

    sources: dict[str, Source] = {}
    for side, song in zip("ab", songs, strict=True):
        if _own(song.get("original_key"), workspace_id) and song.get("sha256"):
            sources[side] = Source(str(song["original_key"]), str(song["sha256"]).lower(),
                                   song.get("duration_s"))
    clip = answer.get("clip")
    key = hosted_render._first_key(row["keys"]) if clip is not None and row is not None else None
    if _own(key, workspace_id) and row["checksum"]:
        sources["clip"] = Source(str(key), str(row["checksum"]).lower(), clip.get("seconds"))
    made = copies(work, workspace_id, sources.values(), lane=lane, created_by=created_by)

    def link(side: str) -> dict[str, str] | None:
        found = made.get(sources[side].sha256) if side in sources else None
        key = hosted_render._first_key(found.keys) if found is not None else None
        url = hosted_render._sign(client, buckets, key, workspace_id) if key else None
        return {"url": url, "sha256": str(found.checksum)} if url else None

    files = answer.get("files") or {}
    for side in "ab":
        if files.get(side) is not None:
            files[side]["lite"] = link(side)
    if clip is not None:
        clip["lite"] = link("clip")


__all__ = ["BITRATE", "FLAG", "JOB", "KIND", "NAME", "RATE", "VERSION", "Source", "add", "copies",
           "identity", "on", "settings"]
