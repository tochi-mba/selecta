"""HTTP routes for workspace music storage mode and multi-device migration coordination."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine

from selecta.flags import cloud_gate
from selecta.identity import music_storage
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, transaction
from selecta.storage import personal_rights


class SwitchStorageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["device", "cloud"]
    expected_revision: int | None = Field(default=None, ge=1)
    # Optional combined personal rights confirmation when switching Device -> Cloud in one step.
    rights_wording_sha256: str | None = Field(default=None, min_length=64, max_length=64)


class LeaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_revision: int = Field(ge=1)
    device_id: str = Field(min_length=1, max_length=64)
    song_ids: list[int] | None = Field(default=None, max_length=1000)
    limit: int = Field(default=25, ge=1, le=100)


class ReportItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_revision: int = Field(ge=1)
    song_id: int = Field(gt=0)
    state: Literal[
        "pending", "leased", "uploading", "downloading", "verified", "failed", "waiting_device"
    ]
    device_id: str | None = Field(default=None, max_length=64)
    asset_id: str | None = Field(default=None, max_length=64)
    error_code: str | None = Field(default=None, max_length=64)


def _as_http(error: music_storage.StorageModeError) -> HTTPException:
    return HTTPException(
        status_code=error.status,
        detail={"code": error.code, "message": error.message},
    )


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    rule_cache: Any,
) -> None:
    @app.get("/api/account/music-storage")
    def get_music_storage(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        with transaction(engine, principal.workspace.id) as conn:
            granted = cloud_gate.decide(conn, principal, "cloud.hosted_media", rule_cache).on
            return music_storage.describe(
                conn, principal.workspace.id, hosted_media_granted=granted
            )

    @app.put("/api/account/music-storage")
    def put_music_storage(
        body: SwitchStorageBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        with transaction(engine, principal.workspace.id) as conn:
            granted = cloud_gate.decide(conn, principal, "cloud.hosted_media", rule_cache).on
            if (
                body.mode == music_storage.CLOUD
                and granted
                and personal_rights.applies(principal.workspace.kind)
                and body.rights_wording_sha256
            ):
                if body.rights_wording_sha256 != personal_rights.WORDING_SHA256:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "rights_changed",
                            "message": (
                                "The upload rights statement was updated. "
                                "Review and confirm it again."
                            ),
                        },
                    )
                # the current wording, whose hash was just checked (until 2026-12-06 this call
                # passed the version and hash as arguments record() does not take, so the
                # one-step switch failed with a server error: T-20261129-911d)
                personal_rights.record(
                    conn, principal.workspace.id, principal.user.id, now=float(db_now(conn))
                )
            try:
                return music_storage.switch_mode(
                    conn,
                    principal.workspace.id,
                    target_mode=body.mode,
                    actor_user_id=principal.user.id,
                    workspace_kind=principal.workspace.kind,
                    workspace_role=principal.workspace_role.value,
                    hosted_media_granted=granted,
                    expected_revision=body.expected_revision,
                )
            except music_storage.StorageModeError as error:
                raise _as_http(error) from error

    @app.get("/api/account/music-storage/migration")
    def get_migration(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        with transaction(engine, principal.workspace.id) as conn:
            granted = cloud_gate.decide(conn, principal, "cloud.hosted_media", rule_cache).on
            return music_storage.describe(
                conn, principal.workspace.id, hosted_media_granted=granted
            )

    @app.post("/api/account/music-storage/migration/lease")
    def lease_migration(
        body: LeaseBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        with transaction(engine, principal.workspace.id) as conn:
            try:
                items = music_storage.lease_items(
                    conn,
                    principal.workspace.id,
                    mode_revision=body.mode_revision,
                    device_id=body.device_id,
                    song_ids=body.song_ids,
                    limit=body.limit,
                )
            except music_storage.StorageModeError as error:
                raise _as_http(error) from error
        return {"items": items}

    @app.post("/api/account/music-storage/migration/item")
    def report_migration_item(
        body: ReportItemBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        with transaction(engine, principal.workspace.id) as conn:
            try:
                summary = music_storage.report_item(
                    conn,
                    principal.workspace.id,
                    mode_revision=body.mode_revision,
                    song_id=body.song_id,
                    state=body.state,
                    device_id=body.device_id,
                    asset_id=body.asset_id,
                    error_code=body.error_code,
                )
            except music_storage.StorageModeError as error:
                raise _as_http(error) from error
        return {"migration": summary}


__all__ = ["install_routes"]
