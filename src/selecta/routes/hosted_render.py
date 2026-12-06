"""HTTP routes for hosted Cloud processing (`selecta.hosted_render`), Cloud app only.

Every route belongs to `cloud.hosted_render` (flags/cloud.json), which requires the
`cloud.hosted_media` grant, so a browser-first account never reaches them, except
`GET /api/stored/exports`: a customer's finished exports are theirs, so that list belongs to
`cloud.stored_media` and stays open when the grant is switched off, and `POST /api/hosted/seams`
(one hand-off by catalogue song ids), owned by `cloud.studio_seams`, which requires
`cloud.hosted_render`. Reading needs
`mixes.read`; asking for work needs `mixes.edit`. A mix is named by its songs in order (and
the planned move into each), so the same songs always mean the same rendered seams.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from sqlalchemy.engine import Engine

from selecta import hosted_export as exports
from selecta import hosted_pairs, hosted_render
from selecta.admin.state import DbWorkControls
from selecta.authz.roles import WorkspaceAction
from selecta.business.weight import business_policy
from selecta.hosted_context import RECENT_MOVES
from selecta.identity.tokens import Claims
from selecta.scheduling.policy import Lane
from selecta.storage.artifacts import Buckets, R2ArtifactStore
from selecta.storage.objects import ObjectClient, R2Error
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.store import JobStore

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MAX_MIX_SONGS = 60
MAX_MIX_SECONDS = MAX_MIX_SONGS * 2 * 3600.0


def _order(body: dict[str, Any]) -> list[dict[str, Any]]:
    raw = body.get("songs")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_MIX_SONGS:
        raise HTTPException(400, detail={"code": "invalid_songs"})
    order = []
    for item in raw:
        if not isinstance(item, dict) or not _ID.fullmatch(str(item.get("asset_id", ""))):
            raise HTTPException(400, detail={"code": "invalid_songs"})
        move = item.get("move")
        if move is not None and (not isinstance(move, str) or not _ID.fullmatch(move)):
            raise HTTPException(400, detail={"code": "invalid_move"})
        order.append({"asset_id": item["asset_id"], "move": move})
    return order


def _mix_variety(body: dict[str, Any]) -> tuple[dict[str, int] | None, list[str] | None]:
    raw_used = body.get("used_moves")
    used_moves: dict[str, int] | None = None
    if isinstance(raw_used, dict):
        cleaned = {
            k: min(int(v), 20)
            for k, v in raw_used.items()
            if isinstance(k, str) and _ID.fullmatch(k)
            and isinstance(v, int) and not isinstance(v, bool) and v > 0
        }
        if cleaned:
            used_moves = dict(list(cleaned.items())[:16])
    raw_recent = body.get("recent_moves")
    recent_moves: list[str] | None = None
    if isinstance(raw_recent, list):
        cleaned_recent = [
            m for m in raw_recent
            if isinstance(m, str) and _ID.fullmatch(m)
        ][-RECENT_MOVES:]
        if cleaned_recent:
            recent_moves = cleaned_recent
    return used_moves, recent_moves


def _second(value: Any) -> float | None:
    """A second of a song or a mix, or None when it isn't one."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if 0.0 <= float(value) <= MAX_MIX_SECONDS else None


def _mix_so_far(body: dict[str, Any]) -> dict[str, Any]:
    """What a `POST /api/hosted/seams` body says of the mix around the hand-off
    (`hosted_pairs.pair_state`): `leave_after`, the second the seam into song `a` hands over
    (C1), and `played` and `at`, the transitions so far and the second this one plays at, as the
    technique ledger keeps them (`hosted_context.seam_context`). Anything malformed is left out."""
    played = []
    raw = body.get("played")
    for one in raw[-RECENT_MOVES:] if isinstance(raw, list) else []:
        if not isinstance(one, dict) or not _ID.fullmatch(str(one.get("move", ""))):
            continue
        names = one.get("techniques")
        played.append({
            "move": one["move"],
            "techniques": [name for name in names if isinstance(name, str) and _ID.fullmatch(name)
                           ][:16] if isinstance(names, list) else [one["move"]],
            "at": _second(one.get("at")),
        })
    return {"leave_after": _second(body.get("leave_after")), "played": played or None,
            "at": _second(body.get("at"))}


def _pair(body: dict[str, Any]):
    """(a, b, move, lane) of a `POST /api/hosted/seams` body: two catalogue song ids."""
    a, b, move = body.get("a"), body.get("b"), body.get("move")
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 < v < 2**31 for v in (a, b)):
        raise HTTPException(400, detail={"code": "invalid_songs"})
    if a == b:
        raise HTTPException(400, detail={"code": "invalid_songs"})
    if move is not None and (not isinstance(move, str) or not _ID.fullmatch(move)):
        raise HTTPException(400, detail={"code": "invalid_move"})
    lane = body.get("lane", "standard")
    if lane not in hosted_pairs.LANES:
        raise HTTPException(400, detail={"code": "invalid_lane"})
    return a, b, move, Lane(lane)


def install_routes(
    app: FastAPI, *, engine: Engine, current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any], object_client_factory: Callable[[], ObjectClient],
    buckets: Buckets,
) -> None:
    work = hosted_render.Work(JobStore(
        engine, business_policy(), entitlements=CloudJobEntitlements(engine),
        controls=DbWorkControls(),
    ))

    def principal(request: Request, claims: Claims, action: WorkspaceAction):
        found = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not found.can(action):
            raise HTTPException(403, detail={"code": "not_allowed"})
        return found

    def read_object(key: str, destination: Path) -> Path:
        client = object_client_factory()
        try:
            client.get_object(buckets.derived, key, destination)
        finally:
            getattr(client, "close", lambda: None)()
        return destination

    @app.get("/api/hosted/songs")
    def hosted_songs(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        found = principal(request, claims, WorkspaceAction.MIXES_READ)
        return hosted_render.songs_status(engine, found.workspace.id)

    @app.post("/api/hosted/songs/prepare")
    def hosted_prepare(request: Request, body: dict = Body(default={}),  # noqa: B008
                       claims: Claims = Depends(current_claims)):  # noqa: B008
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        made = hosted_render.prepare_songs(engine, work, found.workspace.id,
                                           retry=body.get("retry") is True,
                                           created_by=found.user.id)
        return {"made": made, **hosted_render.songs_status(engine, found.workspace.id)}

    @app.post("/api/hosted/songs/ready")
    def hosted_songs_ready(request: Request, body: dict = Body(default={}),  # noqa: B008
                           claims: Claims = Depends(current_claims)):  # noqa: B008
        """Which of the named uploads are ready to mix, for Upload music (`hosted_ready`, owned
        by `cloud.upload_pipeline`). Only the caller's own workspace is read: another account's
        upload id is left out of the answer exactly as a made-up one is. Without the cloud
        studio nothing is ever analysed, so there is nothing to answer (404)."""
        from selecta import flags, hosted_ready

        found = principal(request, claims, WorkspaceAction.MIXES_READ)
        if not flags.on(hosted_render.FLAG):
            raise HTTPException(404, detail={"code": "not_found"})
        ids = body.get("ids")
        if (not isinstance(ids, list) or len(ids) > hosted_ready.MOST
                or any(not isinstance(one, str) or not _ID.fullmatch(one) for one in ids)):
            raise HTTPException(400, detail={"code": "invalid_ids"})
        return hosted_ready.songs_ready(engine, found.workspace.id, ids)

    @app.post("/api/hosted/songs/{asset_id}/retry")
    def hosted_retry_song(asset_id: str, request: Request,
                          claims: Claims = Depends(current_claims)):  # noqa: B008
        """Try again for one song: a fresh analysis job in place of a failed or stuck one (never
        a second live job). Only the caller's own workspace's songs: another account's song id
        answers exactly as a made-up one does. Answers `{"made", "song"}`, the song in the
        `GET /api/hosted/songs` entry shape."""
        if not _ID.fullmatch(asset_id):
            raise HTTPException(404, detail={"code": "song_not_found"})
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        if hosted_render.song_status(engine, found.workspace.id, asset_id) is None:
            raise HTTPException(404, detail={"code": "song_not_found"})
        made = hosted_render.prepare_songs(engine, work, found.workspace.id, [asset_id],
                                           retry=True, created_by=found.user.id)
        return {"made": made,
                "song": hosted_render.song_status(engine, found.workspace.id, asset_id)}

    @app.post("/api/hosted/mixes/plan")
    def hosted_plan(request: Request, body: dict = Body(default={}),  # noqa: B008
                    claims: Claims = Depends(current_claims)):  # noqa: B008
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        count = body.get("count", 12)
        if isinstance(count, bool) or not isinstance(count, int) or not 2 <= count <= 60:
            raise HTTPException(400, detail={"code": "invalid_count"})
        pool: dict[str, int] = {}
        client = object_client_factory()
        try:
            # the engine store's artifacts: song facts kept from each analysis (hosted_facts)
            songs = hosted_render.plan_mix(engine, found.workspace.id, read_object, count=count,
                                           pool=pool, artifacts=R2ArtifactStore(client, buckets))
        except R2Error as error:
            raise HTTPException(503, detail={"code": "storage_temporarily_unavailable"}) from error
        finally:
            getattr(client, "close", lambda: None)()
        # `considered` of `analysed`: a library over 60 recordings is sampled for each plan
        return {"songs": songs, **pool}

    @app.post("/api/hosted/mixes/render")
    def hosted_render_mix(request: Request, body: dict = Body(...),  # noqa: B008
                          claims: Claims = Depends(current_claims)):  # noqa: B008
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        client = object_client_factory()
        try:
            return hosted_render.mix_state(
                engine, work, found.workspace.id, _order(body), client=client, buckets=buckets,
                created_by=found.user.id, retry=body.get("retry") is True,
                read_object=read_object)
        except R2Error as error:
            raise HTTPException(503, detail={"code": "storage_temporarily_unavailable"}) from error
        finally:
            getattr(client, "close", lambda: None)()

    @app.post("/api/hosted/seams")
    def hosted_seam(request: Request, body: dict = Body(...),  # noqa: B008
                    claims: Claims = Depends(current_claims)):  # noqa: B008
        """One hand-off between two catalogue songs, rendered by the cloud studio
        (`hosted_pairs.pair_state`, owned by `cloud.studio_seams`). A side with no cloud copy,
        or not a song of this workspace, is 404 `no_cloud_copy` naming it. `lite: true` also
        names each file's compressed copy for a phone plan (`cloud.data_saver`, hosted_lite)."""
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        a, b, move, lane = _pair(body)
        used_moves, recent_moves = _mix_variety(body)
        shape = body.get("shape") if isinstance(body.get("shape"), (dict, str)) else None
        client = object_client_factory()
        try:
            return hosted_pairs.pair_state(
                engine, work, found.workspace.id, a, b, move, lane, client=client,
                buckets=buckets, created_by=found.user.id, retry=body.get("retry") is True,
                read_object=read_object, used_moves=used_moves, recent_moves=recent_moves,
                shape=shape, lite=body.get("lite") is True, **_mix_so_far(body))
        except hosted_pairs.NoCloudCopy as missing:
            raise HTTPException(404, detail={"code": "no_cloud_copy",
                                             "sides": missing.sides}) from None
        except R2Error as error:
            raise HTTPException(503, detail={"code": "storage_temporarily_unavailable"}) from error
        finally:
            getattr(client, "close", lambda: None)()

    @app.post("/api/hosted/mixes/export", status_code=202)
    def hosted_export(request: Request, body: dict = Body(...),  # noqa: B008
                      claims: Claims = Depends(current_claims)):  # noqa: B008
        """One export of the mix exactly as it plays (`hosted_export`): the same order and
        moves as `/api/hosted/mixes/render`, or (`cloud.one_mixer`) songs by catalogue id."""
        found = principal(request, claims, WorkspaceAction.MIXES_EDIT)
        try:
            by_song = exports.songs_named(body.get("songs"))
        except ValueError as error:
            raise HTTPException(400, detail={"code": str(error)}) from error
        order = _order(body) if by_song is None else []
        client = object_client_factory()
        try:
            if by_song is not None:
                return exports.request_song_export(
                    engine, work, found.workspace.id, by_song, client=client, buckets=buckets,
                    created_by=found.user.id, read_object=read_object)
            return exports.request_export(
                engine, work, found.workspace.id, order, client=client, buckets=buckets,
                created_by=found.user.id, read_object=read_object)
        except R2Error as error:
            raise HTTPException(503, detail={"code": "storage_temporarily_unavailable"}) from error
        finally:
            getattr(client, "close", lambda: None)()

    @app.get("/api/hosted/exports/{job_id}")
    def hosted_export_status(job_id: str, request: Request,
                             claims: Claims = Depends(current_claims)):  # noqa: B008
        if not _ID.fullmatch(job_id):
            raise HTTPException(404, detail={"code": "export_not_found"})
        found = principal(request, claims, WorkspaceAction.MIXES_READ)
        client = object_client_factory()
        try:
            state = exports.export_status(engine, found.workspace.id, job_id,
                                          client=client, buckets=buckets)
        finally:
            getattr(client, "close", lambda: None)()
        if state is None:
            raise HTTPException(404, detail={"code": "export_not_found"})
        return state

    @app.get("/api/stored/exports")
    def stored_exports(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        """The caller's workspace's finished hosted exports, with download links. Owned by
        `cloud.stored_media`, so they stay reachable when the hosted grant is switched off
        (`hosted_export.stored_exports`)."""
        found = principal(request, claims, WorkspaceAction.MIXES_READ)
        client = object_client_factory()
        try:
            return exports.stored_exports(engine, found.workspace.id, client=client,
                                          buckets=buckets)
        except R2Error as error:
            raise HTTPException(503, detail={"code": "storage_temporarily_unavailable"}) from error
        finally:
            getattr(client, "close", lambda: None)()


__all__ = ["install_routes"]
