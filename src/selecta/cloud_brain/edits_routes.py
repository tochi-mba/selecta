"""Song edits from the account's song facts (`planner.song_edits`): `POST /api/planning/edits`.

A browser playing a mix, in either Cloud mode, asks once the seam into a song is known and the
seam out of it is planned: the song (the account's song id), where the seam into it hands over
(`entered`, its `b_source_end`, 0 for the mix's first song), where the seam out starts (`leave`,
its `a_source_start`, the song's length for the last song) and how long the songs before it
played between their seams (`recent`, up to ten, oldest first). The answer is the planner's edit
(`planner_core.song_edits.plan_edits`) as source-second spans in the order they play, or
`edit: null` when the song plays straight. Nothing is heard or sent but numbers: on this device,
the browser schedules the spans from its own files (`web/src/engine/playMap.ts`); in the cloud
library, from the lossless copies it already plays.

The planner core runs on the API process like every planning route (`planning_routes`): a plain
`def` route, in the server's thread pool, under the stricter `planning` rate limit. It reads one
song. With `cloud.brain` off the account has no song facts to read, so it answers `flag_off` for
that flag as the other planning routes do; with `planner.song_edits` off the flag guard answers
for this route before it runs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.engine import Engine

from selecta import flags
from selecta.authz.roles import WorkspaceAction
from selecta.engine_store import EngineStore
from selecta.identity.tokens import Claims
from selecta.planner_core import song_edits
from selecta.storage.artifacts import ArtifactStore

FLAG = song_edits.FLAG
BRAIN = "cloud.brain"
MAX_SONG_SECONDS = 2 * 3600.0


class EditsRequest(BaseModel):
    """One song between its two seams, and how long the songs before it played."""

    model_config = ConfigDict(extra="forbid")

    song: int = Field(gt=0)
    entered: float = Field(ge=0, le=MAX_SONG_SECONDS)
    leave: float = Field(gt=0, le=MAX_SONG_SECONDS)
    recent: list[float] = Field(default_factory=list, max_length=song_edits.RECENT_MOST)

    @model_validator(mode="after")
    def in_order(self) -> EditsRequest:
        if self.leave <= self.entered:
            raise ValueError("a song leaves after it has come in")
        if any(not 0 <= value <= MAX_SONG_SECONDS for value in self.recent):
            raise ValueError("a song plays for between no time and two hours")
        return self


def answer(found: song_edits.PlayMap | None) -> dict[str, Any]:
    """The route's answer for a planned edit, or for none."""
    return {"edit": None if found is None else found.to_json()}


def install(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    artifacts: Callable[[], ArtifactStore],
) -> None:
    """Mount `POST /api/planning/edits`; it needs `library.read` in the caller's workspace."""

    @app.post("/api/planning/edits")
    def plan_song_edits(
        body: EditsRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """The edit of one song between its seams, as spans of its own seconds."""
        from selecta.engine_store.songs import load_songs

        if not flags.on(BRAIN):
            raise HTTPException(status_code=403, detail={"code": "flag_off", "flag": BRAIN})
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(WorkspaceAction.LIBRARY_READ):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        store = EngineStore(engine, principal.workspace.id)
        found, missing = load_songs(store, artifacts(), [body.song])
        if missing or not found:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "not_measured",
                    "message": "SelectaDJ hasn't measured this song yet.",
                    "not_measured": [body.song],
                },
            )
        return answer(song_edits.plan_edits(found[0], body.entered, body.leave, body.recent))


__all__ = ["FLAG", "EditsRequest", "answer", "install"]
