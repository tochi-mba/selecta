"""Cloud HTTP routes for the Unified Taste Graph (favourites, listening affinity, summary)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine

from selecta.authz.roles import WorkspaceAction
from selecta.identity.tokens import Claims
from selecta.local_media.schema import local_songs
from selecta.persistence import new_id, transaction
from selecta.taste.graph import load_taste
from selecta.taste.schema import song_favourites, workspace_listening_events


class ListeningEventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    song_id: int = Field(ge=1)
    event: Literal["complete", "skip"]
    heard_seconds: float = Field(default=0.0, ge=0.0, le=86400.0)


def install(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    rules: Any = None,
) -> None:
    """Mount workspace taste routes (favourites, Cloud listening events, taste summary)."""

    def auth(request: Request, claims: Claims, action: WorkspaceAction) -> str:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(action):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        return str(principal.workspace.id)

    def song_exists(conn: sa.Connection, workspace_id: str, song_id: int) -> bool:
        return (
            conn.execute(
                sa.select(local_songs.c.id).where(
                    local_songs.c.workspace_id == workspace_id,
                    local_songs.c.id == song_id,
                    local_songs.c.deleted_at.is_(None),
                )
            ).first()
            is not None
        )

    @app.get("/api/taste/summary")
    def taste_summary(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_READ)
        return load_taste(engine, workspace_id).to_lucy_seed()

    @app.put("/api/taste/favourites/{song_id}")
    def add_favourite(
        song_id: int,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        now = time.time()
        with transaction(engine, workspace_id) as conn:
            if not song_exists(conn, workspace_id, song_id):
                raise HTTPException(status_code=404, detail={"code": "not_found"})
            exists = conn.execute(
                sa.select(song_favourites.c.song_id).where(
                    song_favourites.c.workspace_id == workspace_id,
                    song_favourites.c.song_id == song_id,
                )
            ).first()
            if exists is None:
                conn.execute(
                    sa.insert(song_favourites).values(
                        workspace_id=workspace_id,
                        song_id=song_id,
                        created_at=now,
                    )
                )
        return {"song_id": song_id, "favourite": True}

    @app.delete("/api/taste/favourites/{song_id}")
    def remove_favourite(
        song_id: int,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        with transaction(engine, workspace_id) as conn:
            conn.execute(
                sa.delete(song_favourites).where(
                    song_favourites.c.workspace_id == workspace_id,
                    song_favourites.c.song_id == song_id,
                )
            )
        return {"song_id": song_id, "favourite": False}

    @app.post("/api/taste/listening-events")
    def record_listening_event(
        body: ListeningEventBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        now = time.time()
        with transaction(engine, workspace_id) as conn:
            if not song_exists(conn, workspace_id, body.song_id):
                raise HTTPException(status_code=404, detail={"code": "not_found"})
            event_id = new_id()
            conn.execute(
                sa.insert(workspace_listening_events).values(
                    id=event_id,
                    workspace_id=workspace_id,
                    song_id=body.song_id,
                    event=body.event,
                    heard_seconds=float(body.heard_seconds),
                    created_at=now,
                )
            )
        return {"id": event_id, "song_id": body.song_id, "event": body.event}


__all__ = ["ListeningEventBody", "install"]
