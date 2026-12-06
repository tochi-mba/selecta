"""Cloud Stem Studio routes (Desktop parity for Cloud Storage mixes).

Mounts the four Studio routes owned by `stem_studio` and `stem_studio.auto_arrange`:
- `POST /api/mix/{position}/studio`: open or poll a content-addressed 8-stem session in R2
- `POST /api/mix/{position}/studio/tune`: auto-arrange or fine-tune a ready session's grid
- `GET /api/studio/{key}/{side}/{lane}`: stream one FLAC stem with tenant isolation
- `POST /api/mix/{position}/studio/use`: save the custom grid shape on the mix and queue render
"""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response

from selecta import hosted_pairs, hosted_render, hosted_studio, mix
from selecta.admin.state import DbWorkControls
from selecta.api_common import StudioShape, TuneRequest
from selecta.arrange import WontWork
from selecta.authz.roles import WorkspaceAction
from selecta.business.weight import business_policy
from selecta.cloud_brain.mixes_routes import FLAGS as MIX_FLAGS
from selecta.cloud_brain.mixes_routes import _check_order, _Open, cloud_state, payload
from selecta.engine_store import EngineStore
from selecta.identity.tokens import Claims
from selecta.persistence import transaction
from selecta.storage.artifacts import Buckets
from selecta.storage.objects import ObjectClient, R2Error
from selecta.studio import LANES, SIDES, clean_shape
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.store import JobStore

_KEY = re.compile(r"^[0-9a-f]{64}$")


def _pair_at(mixes, position: int, draft: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    items = mix.read_mix(mixes, None, draft, status=cloud_state)
    if not 1 <= position < len(items):
        raise HTTPException(404, "There's no seam there.")
    return items[position - 1], items[position]


def _seam_settings(item: dict[str, Any]) -> dict[str, Any]:
    seam = item.get("seam")
    settings = seam.get("settings") if isinstance(seam, dict) else None
    return settings if isinstance(settings, dict) else {}


def _bar_opt(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def install(
    app: FastAPI,
    *,
    engine: Any,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    object_client_factory: Callable[[], ObjectClient],
    buckets: Buckets,
    rules: Any = None,
    **_unused: Any,
) -> None:
    """Mount the Cloud Stem Studio routes."""
    work = hosted_render.Work(
        JobStore(
            engine,
            business_policy(),
            entitlements=CloudJobEntitlements(engine),
            controls=DbWorkControls(),
        )
    )

    def _principal(
        request: Request,
        claims: Claims,
        action: WorkspaceAction,
        extra_flags: tuple[str, ...] = ("stem_studio",),
    ):
        found = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not found.can(action):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        if rules is not None:
            from selecta.flags import cloud_gate

            with transaction(engine, found.workspace.id) as conn:
                for flag_id in (*MIX_FLAGS, *extra_flags):
                    cloud_gate.require(conn, found, flag_id, rules)
        return found

    def _read_object(key: str, destination: Path) -> Path:
        client = object_client_factory()
        try:
            client.get_object(buckets.derived, key, destination)
        finally:
            getattr(client, "close", lambda: None)()
        return destination

    @app.post("/api/mix/{position}/studio")
    def open_cloud_studio(
        position: int,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
        draft: int | None = Query(default=None, ge=1),  # noqa: B008
    ) -> dict:
        found = _principal(request, claims, WorkspaceAction.MIXES_EDIT)
        store = EngineStore(engine, found.workspace.id)
        with _Open(store, write=False) as mixes:
            prev_item, cur_item = _pair_at(mixes, position, draft)
        settings = _seam_settings(cur_item)
        exit_bar = _bar_opt(settings.get("exit_bar"))
        entry_bar = _bar_opt(settings.get("entry_bar"))
        saved_shape = settings.get("shape") if settings.get("move") == "stem_studio" else None
        client = object_client_factory()
        try:
            return hosted_studio.session_state(
                engine,
                work,
                found.workspace.id,
                int(prev_item["song_id"]),
                int(cur_item["song_id"]),
                exit_bar=exit_bar,
                entry_bar=entry_bar,
                client=client,
                buckets=buckets,
                created_by=found.user.id,
                read_object=_read_object,
                saved_shape=saved_shape,
            )
        except hosted_pairs.NoCloudCopy:
            raise HTTPException(
                400, "Both songs need a copy in your cloud library to open the Studio."
            ) from None
        except R2Error as error:
            raise HTTPException(
                503, detail={"code": "storage_temporarily_unavailable"}
            ) from error
        finally:
            getattr(client, "close", lambda: None)()

    @app.post("/api/mix/{position}/studio/tune")
    def tune_cloud_studio(
        position: int,
        body: TuneRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
        draft: int | None = Query(default=None, ge=1),  # noqa: B008
    ) -> dict:
        found = _principal(
            request,
            claims,
            WorkspaceAction.MIXES_EDIT,
            extra_flags=("stem_studio", "stem_studio.auto_arrange"),
        )
        store = EngineStore(engine, found.workspace.id)
        with _Open(store, write=False) as mixes:
            prev_item, cur_item = _pair_at(mixes, position, draft)
        settings = _seam_settings(cur_item)
        exit_bar = _bar_opt(settings.get("exit_bar"))
        entry_bar = _bar_opt(settings.get("entry_bar"))
        a_id, b_id = int(prev_item["song_id"]), int(cur_item["song_id"])
        assets_map = hosted_pairs.assets_of(engine, found.workspace.id, [a_id, b_id])
        if a_id not in assets_map or b_id not in assets_map:
            raise HTTPException(409, "The stems aren't ready yet.")
        with transaction(engine, found.workspace.id) as conn:
            songs = hosted_render._songs(
                conn, found.workspace.id, [assets_map[a_id], assets_map[b_id]]
            )
        if len(songs) < 2:
            raise HTTPException(409, "The stems aren't ready yet.")
        from selecta.workers.engine_studio import session_hash

        digest = session_hash(songs[0]["sha256"], songs[1]["sha256"], exit_bar, entry_bar)
        titles = {
            "a": str(prev_item.get("title") or "Song A"),
            "b": str(cur_item.get("title") or "Song B"),
        }
        client = object_client_factory()
        try:
            return hosted_studio.tune_session(
                engine,
                found.workspace.id,
                digest,
                client=client,
                buckets=buckets,
                titles=titles,
                shape=body.shape,
                read_object=_read_object,
            )
        except LookupError as problem:
            raise HTTPException(409, str(problem)) from None
        except WontWork as problem:
            raise HTTPException(400, str(problem)) from None
        except R2Error as error:
            raise HTTPException(
                503, detail={"code": "storage_temporarily_unavailable"}
            ) from error
        finally:
            getattr(client, "close", lambda: None)()

    @app.get("/api/studio/{key}/{side}/{lane}")
    def cloud_studio_stem(
        key: str,
        side: str,
        lane: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> Response:
        # The workspace is checked first, so naming another account's workspace is refused the
        # same way on every route (tests/test_cloud_tenant_isolation.py).
        found = _principal(request, claims, WorkspaceAction.MIXES_READ)
        if not _KEY.fullmatch(key) or side not in SIDES or lane not in LANES:
            raise HTTPException(404)
        client = object_client_factory()
        try:
            data = hosted_studio.read_stem_bytes(
                engine,
                found.workspace.id,
                key,
                side,
                lane,
                client=client,
                buckets=buckets,
                read_object=_read_object,
            )
        except R2Error as error:
            raise HTTPException(
                503, detail={"code": "storage_temporarily_unavailable"}
            ) from error
        finally:
            getattr(client, "close", lambda: None)()
        if data is None:
            raise HTTPException(404)
        return Response(
            content=data,
            media_type="audio/flac",
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @app.post("/api/mix/{position}/studio/use")
    def use_cloud_studio_shape(
        position: int,
        body: StudioShape,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
        draft: int | None = Query(default=None, ge=1),  # noqa: B008
    ) -> dict:
        found = _principal(request, claims, WorkspaceAction.MIXES_EDIT)
        cleaned = clean_shape(body.shape)
        shape_json = json.dumps(cleaned, sort_keys=True)
        store = EngineStore(engine, found.workspace.id)
        with _Open(store, write=True) as mixes:
            _check_order(mixes, request, draft)
            prev_item, cur_item = _pair_at(mixes, position, draft)
            settings = _seam_settings(cur_item)
            exit_bar = _bar_opt(settings.get("exit_bar"))
            entry_bar = _bar_opt(settings.get("entry_bar"))
            a_id, b_id = int(prev_item["song_id"]), int(cur_item["song_id"])
            mix.remember(mixes, "changing that seam", draft)
            mix.set_seam(
                mixes,
                position,
                {
                    "move": "stem_studio",
                    "shape": shape_json,
                    "exit_bar": exit_bar,
                    "entry_bar": entry_bar,
                },
                draft,
            )
            answer = payload(mixes, draft)
        client = object_client_factory()
        try:
            hosted_studio.enqueue_studio_seam(
                engine,
                work,
                found.workspace.id,
                a_id,
                b_id,
                cleaned,
                exit_bar=exit_bar,
                entry_bar=entry_bar,
                client=client,
                buckets=buckets,
                created_by=found.user.id,
                read_object=_read_object,
            )
        except (hosted_pairs.NoCloudCopy, LookupError):
            # Seam choice is saved; playback will re-request when stems are ready.
            pass
        except R2Error as error:
            raise HTTPException(
                503, detail={"code": "storage_temporarily_unavailable"}
            ) from error
        finally:
            getattr(client, "close", lambda: None)()
        return answer


__all__ = ["install"]
