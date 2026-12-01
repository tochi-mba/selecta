"""Cloud HTTP routes for the Unified Taste Graph: favourites, what was played and skipped, the
switch that stops learning from it, the summary the member's pages read, and the house rules
Lucy keeps ("What Lucy remembers").

Every route reads and writes inside the caller's workspace (`transaction(engine, workspace_id)`,
which PostgreSQL's row-level security also holds to), and each is owned by a flag in
`flags/learning.json`.
"""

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
from selecta.taste.graph import LOOKBACK_DAYS, learning_on, load_taste, set_learning
from selecta.taste.schema import lucy_cloud_memory, song_favourites, workspace_listening_events

# The most events one batch may carry; the Cloud player sends a handful at a time.
MOST_EVENTS = 50
# The most house rules a workspace keeps for Lucy at once.
MOST_RULES = 50
RULE_WORDS = 300


class ListeningEventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    song_id: int = Field(ge=1)
    event: Literal["complete", "skip"]
    heard_seconds: float = Field(default=0.0, ge=0.0, le=86400.0)


class ListeningBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[ListeningEventBody] = Field(min_length=1, max_length=MOST_EVENTS)


class LearningBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learn_from_listening: bool


class RuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(min_length=1, max_length=RULE_WORDS)


def _rule_json(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "kind": str(row.kind),
        "words": f"{row.subject}: {row.value}" if row.subject else str(row.value),
        "created_at": float(row.created_at),
    }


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

    def songs_here(conn: sa.Connection, workspace_id: str, song_ids: set[int]) -> set[int]:
        """Which of these songs are this workspace's own, and not deleted."""
        if not song_ids:
            return set()
        return {
            int(found)
            for found in conn.execute(
                sa.select(local_songs.c.id).where(
                    local_songs.c.workspace_id == workspace_id,
                    local_songs.c.id.in_(sorted(song_ids)),
                    local_songs.c.deleted_at.is_(None),
                )
            ).scalars()
        }

    @app.get("/api/taste/summary")
    def taste_summary(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_READ)
        return load_taste(engine, workspace_id).to_summary()

    @app.put("/api/taste/favourites/{song_id}")
    def add_favourite(
        song_id: int,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        now = time.time()
        with transaction(engine, workspace_id) as conn:
            if not songs_here(conn, workspace_id, {song_id}):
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
    def record_listening_events(
        body: ListeningBatch,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """A small batch from the Cloud player: songs heard to the end, and songs skipped early.
        With "Learn from what I play and skip" off, nothing is kept; a song that is no longer in
        the library (deleted since it played) is dropped rather than failing the batch."""
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        now = time.time()
        with transaction(engine, workspace_id) as conn:
            if not learning_on(conn, workspace_id):
                return {"recorded": 0, "learning": False}
            known = songs_here(conn, workspace_id, {event.song_id for event in body.events})
            kept = [event for event in body.events if event.song_id in known]
            if kept:
                conn.execute(
                    sa.insert(workspace_listening_events),
                    [
                        {
                            "id": new_id(),
                            "workspace_id": workspace_id,
                            "song_id": event.song_id,
                            "event": event.event,
                            "heard_seconds": float(event.heard_seconds),
                            "created_at": now,
                        }
                        for event in kept
                    ],
                )
            # what is older than the snapshot ever reads is let go
            conn.execute(
                sa.delete(workspace_listening_events).where(
                    workspace_listening_events.c.workspace_id == workspace_id,
                    workspace_listening_events.c.created_at < now - LOOKBACK_DAYS * 86400.0,
                )
            )
        return {"recorded": len(kept), "learning": True}

    @app.get("/api/taste/settings")
    def taste_settings(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_READ)
        with transaction(engine, workspace_id) as conn:
            return {"learn_from_listening": learning_on(conn, workspace_id)}

    @app.put("/api/taste/settings")
    def save_taste_settings(
        body: LearningBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        with transaction(engine, workspace_id) as conn:
            set_learning(conn, workspace_id, body.learn_from_listening)
            return {"learn_from_listening": learning_on(conn, workspace_id)}

    @app.get("/api/taste/memory")
    def lucy_memory(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """What Lucy remembers for this workspace: the house rules it keeps, newest first."""
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_READ)
        with transaction(engine, workspace_id) as conn:
            rows = conn.execute(
                sa.select(
                    lucy_cloud_memory.c.id,
                    lucy_cloud_memory.c.kind,
                    lucy_cloud_memory.c.subject,
                    lucy_cloud_memory.c.value,
                    lucy_cloud_memory.c.created_at,
                )
                .where(
                    lucy_cloud_memory.c.workspace_id == workspace_id,
                    lucy_cloud_memory.c.forgotten.is_(False),
                )
                .order_by(lucy_cloud_memory.c.updated_at.desc(), lucy_cloud_memory.c.id)
                .limit(MOST_RULES)
            ).all()
        return {"rules": [_rule_json(row) for row in rows], "most": MOST_RULES}

    @app.post("/api/taste/memory", status_code=201)
    def remember(
        body: RuleBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """Add a house rule the member wrote themselves ("No explicit songs before 9pm")."""
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        words = " ".join(body.value.split())
        if not words:
            raise HTTPException(status_code=422, detail={"code": "empty_rule"})
        now = time.time()
        with transaction(engine, workspace_id) as conn:
            count = int(
                conn.execute(
                    sa.select(sa.func.count())
                    .select_from(lucy_cloud_memory)
                    .where(
                        lucy_cloud_memory.c.workspace_id == workspace_id,
                        lucy_cloud_memory.c.forgotten.is_(False),
                    )
                ).scalar_one()
            )
            if count >= MOST_RULES:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "too_many_rules",
                        "message": f"Lucy keeps up to {MOST_RULES} house rules. Forget one first.",
                    },
                )
            rule_id = new_id()
            conn.execute(
                sa.insert(lucy_cloud_memory).values(
                    id=rule_id,
                    workspace_id=workspace_id,
                    kind="explicit",
                    subject="",
                    value=words,
                    forgotten=False,
                    created_at=now,
                    updated_at=now,
                )
            )
        return {"id": rule_id, "kind": "explicit", "words": words, "created_at": now}

    @app.delete("/api/taste/memory/{memory_id}")
    def forget(
        memory_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """Forget one thing Lucy remembers. The row is removed, not hidden: forgotten means gone."""
        workspace_id = auth(request, claims, WorkspaceAction.LIBRARY_WRITE)
        with transaction(engine, workspace_id) as conn:
            gone = conn.execute(
                sa.delete(lucy_cloud_memory).where(
                    lucy_cloud_memory.c.workspace_id == workspace_id,
                    lucy_cloud_memory.c.id == memory_id,
                )
            ).rowcount
        if not gone:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return {"id": memory_id, "forgotten": True}


__all__ = ["ListeningBatch", "ListeningEventBody", "install"]
