"""`POST /api/uploads/preview`: what a batch of uploads would do, before anything is sent.

A dry run (`storage.upload_identity`): it creates no upload session, reserves no storage and
writes nothing. For each file, in the order given:

- `in_cloud_library`: the song already has a live upload under one of its file hashes (or this
  very file is one), so nothing needs sending;
- `refused`, with a `reason`: `song_mismatch` (the named song isn't this file, or isn't this
  workspace's), `format` (a kind of file uploads don't take, such as WMA), `too_large` or
  `too_long` (over the plan's per-file limits), or `quota` (no storage left for it, counting
  the files before it);
- `ok`: it would upload. A song over the server-mix length (`hosted_limits.MAX_SONG_S`) is
  still `ok`, with the note `long_for_server_mixes`.

The totals say how many bytes the files need and how many are left, how many fit, and, when the
plan's daily analysis cap applies (`hosted_caps`), how many days measuring them takes.

The route answers only the caller's own workspace, behind the same account gate as uploads.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.engine import Connection, Engine

from selecta import hosted_caps, hosted_limits
from selecta.identity.tokens import Claims
from selecta.local_media import versions
from selecta.persistence import transaction
from selecta.storage import upload_identity
from selecta.storage.catalogue_link import UNKNOWN_ARTIST, title_and_artist
from selecta.storage.names import display_name, sha256_hex
from selecta.storage.parts import MAX_FILE_BYTES
from selecta.storage.ports import PlanLimits, PlanLimitsPort
from selecta.storage.schema import assets
from selecta.storage.uploads import MAX_BATCH, _is_lossless_name
from selecta.usage import quota

OK, IN_CLOUD, REFUSED = "ok", "in_cloud_library", "refused"
LONG_FOR_SERVER_MIXES = "long_for_server_mixes"
# The file kinds the upload check takes (`audio_check.KINDS`), by name; WMA is not one.
TAKEN = frozenset({"mp3", "flac", "wav", "wave", "aif", "aiff", "aifc", "m4a", "mp4", "aac",
                   "ogg", "oga", "opus"})


class PreviewFile(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    size: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-fA-F]{64}$")
    song_id: int | None = Field(default=None, gt=0)
    duration: float | None = Field(default=None, gt=0)
    audio_id: str | None = Field(default=None, max_length=67)
    title: str | None = Field(default=None, max_length=512)
    artist: str | None = Field(default=None, max_length=512)


class PreviewRequest(BaseModel):
    files: list[PreviewFile] = Field(max_length=MAX_BATCH)


def _extension(name: str) -> str:
    stem, dot, extension = name.rpartition(".")
    return extension.lower() if dot and stem else ""


def _uploaded_files(conn: Connection, workspace_id: str, hashes: list[str]) -> set[str]:
    """Which of these file hashes this workspace already holds as a live upload of its own."""
    import sqlalchemy as sa

    if not hashes:
        return set()
    return set(conn.execute(sa.select(assets.c.sha256).where(
        assets.c.workspace_id == workspace_id, assets.c.sha256.in_(sorted(set(hashes))),
        assets.c.deleted_at.is_(None), assets.c.venue_id.is_(None))).scalars())


def _refusal(item: PreviewFile, limits: PlanLimits) -> str | None:
    if _extension(item.name) not in TAKEN:
        return "format"
    if item.size > min(limits.max_file_bytes, MAX_FILE_BYTES):
        return "too_large"
    if (item.duration is not None and limits.max_duration_s is not None
            and item.duration > limits.max_duration_s):
        return "too_long"
    return None


def measure_days(conn: Connection, workspace_id: str, songs: int) -> int | None:
    """Days, today included, to measure `songs` new uploads under the plan's daily analysis cap,
    or None when no cap applies."""
    if not hosted_caps.enabled():
        return None
    allowance = hosted_caps.left(conn, workspace_id, hosted_caps.ANALYSIS)
    if allowance.limit is None or allowance.limit <= 0:
        return None
    if songs <= 0:
        return 0
    today = allowance.remaining or 0.0
    if songs <= today:
        return 1
    return 1 + math.ceil((songs - today) / allowance.limit)


def _preview_meta(item: PreviewFile) -> tuple[str, str, bool]:
    fn_title, fn_artist = title_and_artist(item.name)
    raw_title = (item.title or "").strip() or fn_title
    raw_artist = (item.artist or "").strip()
    if not raw_artist or versions.is_placeholder_artist(raw_artist):
        raw_artist = fn_artist
    if raw_artist == UNKNOWN_ARTIST:
        raw_artist = ""
    return raw_title, raw_artist, versions.is_mixed(raw_title, file_name=item.name)


def _resolve_in_cloud_flags(
    conn: Connection,
    workspace_id: str,
    files: list[PreviewFile],
    found: list[tuple[str, int | None, str | None]],
    metas: list[tuple[str, str, bool]],
) -> list[bool]:
    group_copies = versions.cloud_group_copies(
        conn, workspace_id, [song for _sha, song, _r in found if song]
    )
    uploaded = _uploaded_files(conn, workspace_id, [sha for sha, song, _r in found if not song])
    song_candidates = [
        (idx, metas[idx][0], metas[idx][1], item.duration, item.name)
        for idx, (item, (_sha, song_id, reason)) in enumerate(zip(files, found, strict=True))
        if reason is None and not (song_id is not None and song_id in group_copies)
    ]
    song_dupes = (
        versions.find_cloud_song_duplicates(conn, workspace_id, song_candidates)
        if song_candidates
        else {}
    )
    flags: list[bool] = []
    for index, (sha, song_id, reason) in enumerate(found):
        if reason is not None:
            flags.append(False)
        elif song_id is not None and song_id in group_copies:
            flags.append(group_copies[song_id] or metas[index][2])
        else:
            flags.append((song_id is None and sha in uploaded) or index in song_dupes)
    return flags


def _dedupe_preview_batch(
    files: list[PreviewFile],
    found: list[tuple[str, int | None, str | None]],
    metas: list[tuple[str, str, bool]],
    in_cloud_flags: list[bool],
    limits: PlanLimits,
) -> None:
    eligible = [
        (idx, metas[idx][0], metas[idx][1], item.duration, item.name, metas[idx][2])
        for idx, item in enumerate(files)
        if found[idx][2] is None
        and not in_cloud_flags[idx]
        and _refusal(item, limits) is None
        and versions.title_key(metas[idx][0], metas[idx][1])
        and versions.artist_tokens(metas[idx][1], metas[idx][0])
    ]
    n = len(eligible)
    if n < 2:
        return
    visited = [False] * n
    for i in range(n):
        if visited[i]:
            continue
        comp = _collect_preview_component(eligible, visited, i)
        if len(comp) < 2:
            continue
        comp.sort(
            key=lambda c: (
                1 if c[5] else 0,
                0 if _is_lossless_name(c[4]) else 1,
                -files[c[0]].size,
                c[0],
            )
        )
        for loser in comp[1:]:
            in_cloud_flags[loser[0]] = True


def _collect_preview_component(
    eligible: list[tuple[int, str, str, float | None, str, bool]],
    visited: list[bool],
    start: int,
) -> list[tuple[int, str, str, float | None, str, bool]]:
    comp = [eligible[start]]
    stack = [start]
    visited[start] = True
    while stack:
        _, t1, a1, d1, fn1, _ = eligible[stack.pop()]
        for j, cand in enumerate(eligible):
            if visited[j]:
                continue
            if versions.same_song(
                t1, a1, d1, cand[1], cand[2], cand[3], file_name_a=fn1, file_name_b=cand[4]
            ):
                visited[j] = True
                stack.append(j)
                comp.append(cand)
    return comp


def _resolve_found(
    conn: Connection, workspace_id: str, files: list[PreviewFile]
) -> list[tuple[str, int | None, str | None]]:
    found: list[tuple[str, int | None, str | None]] = []
    for item in files:
        sha = sha256_hex(item.sha256)
        if item.song_id is None:
            found.append((sha, upload_identity.song_of(conn, workspace_id, sha), None))
            continue
        song_id = upload_identity.plan_song(conn, workspace_id, item.song_id, sha,
                                            upload_identity.clean_audio_id(item.audio_id))
        found.append((sha, song_id, None if song_id is not None else upload_identity.MISMATCH))
    return found


def preview(conn: Connection, workspace_id: str, files: list[PreviewFile],
            limits: PlanLimits) -> dict[str, Any]:
    """The answer for these files in this workspace. Reads only."""
    usage = quota.usage(conn, workspace_id)
    left = 0 if usage.read_only else usage.available_bytes
    room = left
    answers: list[dict[str, Any]] = []
    needed = fit = 0
    full = False  # like the upload queue, the first file that won't fit stops the rest
    found = _resolve_found(conn, workspace_id, files)
    metas = [_preview_meta(item) for item in files]
    in_cloud_flags = _resolve_in_cloud_flags(conn, workspace_id, files, found, metas)
    _dedupe_preview_batch(files, found, metas, in_cloud_flags, limits)

    for index, (item, (_sha, song_id, reason)) in enumerate(zip(files, found, strict=True)):
        answer: dict[str, Any] = {"index": index, "name": display_name(item.name),
                                  "song_id": song_id, "status": OK, "reason": None, "notes": []}
        answers.append(answer)
        if reason is None and in_cloud_flags[index]:
            answer["status"] = IN_CLOUD
            continue
        reason = reason or _refusal(item, limits)
        if reason is None:
            needed += item.size
            if full or item.size > room:
                reason, full = "quota", True
            else:
                room -= item.size
                fit += 1
        if reason is not None:
            answer.update(status=REFUSED, reason=reason)
        elif hosted_limits.too_long(item.duration):
            answer["notes"].append(LONG_FOR_SERVER_MIXES)
    statuses = [answer["status"] for answer in answers]
    return {
        "files": answers,
        "totals": {
            "files": len(answers),
            "ok": statuses.count(OK),
            "in_cloud_library": statuses.count(IN_CLOUD),
            "refused": statuses.count(REFUSED),
            "bytes_needed": needed,
            "bytes_left": left,
            "fit": fit,
            "measure_days": measure_days(conn, workspace_id, fit),
        },
    }


def install(app: FastAPI, *, engine: Engine, current_claims: Callable[..., Claims],
            workspace: Callable[[Request, Claims], str],
            refuse_if_restricted: Callable[[str], None], limits: PlanLimitsPort) -> None:
    """Add the preview route beside the upload routes (`storage.api.install_routes`)."""

    @app.post("/api/uploads/preview")
    def preview_uploads(
        body: PreviewRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        """A dry run of an upload batch: each file would upload, is already in the cloud
        library, or is refused and why, with the bytes needed and left and the days measuring
        takes. Creates and reserves nothing."""
        if not upload_identity.on():
            raise HTTPException(status_code=403, detail={
                "code": "flag_off", "flag": upload_identity.FLAG,
                "message": "This isn't available on this account right now."})
        workspace_id = workspace(request, claims)
        refuse_if_restricted(workspace_id)
        with transaction(engine, workspace_id) as conn:
            return preview(conn, workspace_id, body.files, limits.limits(conn, workspace_id))


__all__ = ["IN_CLOUD", "LONG_FOR_SERVER_MIXES", "OK", "REFUSED", "install", "measure_days",
           "preview"]
