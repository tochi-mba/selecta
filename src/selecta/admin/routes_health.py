"""The Service health page's route, the browsers' connection reports, and the request timer.

- `GET /api/admin/health?window=hour|day` (flag `admin.service_health`, which needs
  `admin.console`): the page in one read (`admin.service_health.status`), through the console's
  staff session and permission checks like every admin read.
- `POST /api/account/connection-report` (flag `cloud.connection_reports`): a signed-in member's
  browser says how its connection to SelectaDJ went (`web/src/cloud/connectionReports.ts`): up to
  `MAX_EPISODES` episodes, each its kind (`unreachable`: the network was there but SelectaDJ's
  service didn't answer; `offline`: the browser had no network), how long it lasted, whether it
  ended with the service back or with the page closing, and how many seconds ago it ended. No
  URL, no device, no person: the workspace the request already names is all that is stored.
  Rate limited per account (`ratelimit`, bucket `connection_report`). 204 on success.
- `ServiceHealthMiddleware` (`observability.service_health_flush`), added last so it is the
  outermost middleware and times every answer.

No `from __future__ import annotations` here: FastAPI must resolve the local `SignedIn` alias.
"""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine

from selecta.admin import http, service_health
from selecta.identity.tokens import Claims

MAX_EPISODES = 20
LONGEST_MS = 7 * 86_400_000


class Episode(BaseModel):
    kind: Literal["unreachable", "offline"]
    lasted_ms: int = Field(ge=0, le=LONGEST_MS)
    ended: Literal["back", "open"]
    ago_s: int = Field(default=0, ge=0, le=86_400)


class ConnectionReport(BaseModel):
    episodes: list[Episode] = Field(min_length=1, max_length=MAX_EPISODES)


def install(app: FastAPI, *, engine: Engine, current_claims: Callable[..., Claims]) -> None:
    from selecta.observability.service_health_flush import ServiceHealthMiddleware

    SignedIn = Annotated[Claims, Depends(current_claims)]
    app.add_middleware(ServiceHealthMiddleware, engine=engine)

    @app.get("/api/admin/health")
    def admin_service_health(request: Request, claims: SignedIn,
                             window: str = Query(default="hour", pattern="^(hour|day)$")):
        actor = http.staff_actor(engine, request, claims)
        return http.run(engine, actor, lambda conn: service_health.status(conn, actor, window))

    @app.post("/api/account/connection-report", status_code=204)
    def connection_report(body: ConnectionReport, request: Request, claims: SignedIn):
        from selecta.identity.routes import principal_or_refusal
        from selecta.observability.health_schema import connection_episodes
        from selecta.persistence import db_now, new_id, transaction

        principal = principal_or_refusal(engine, claims, request.headers.get("x-workspace-id"),
                                         allow_suspended=True)
        workspace_id = principal.workspace.id
        with transaction(engine, workspace_id) as conn:
            now = db_now(conn)
            conn.execute(connection_episodes.insert(), [
                {"id": new_id(), "workspace_id": workspace_id, "kind": episode.kind,
                 "lasted_ms": episode.lasted_ms, "ended": episode.ended,
                 "ended_at": now - episode.ago_s}
                for episode in body.episodes])


__all__ = ["ConnectionReport", "Episode", "MAX_EPISODES", "install"]
