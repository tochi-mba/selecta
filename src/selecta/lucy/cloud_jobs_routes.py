"""Lucy's phase 5 routes in Cloud (ADR-0490): page hooks, card reruns and the staff trace.

- `POST /api/lucy-cloud/hooks` (flag `lucy.page_hooks`): which "Ask Lucy here" hooks the page
  shows, by id (`hooks.shown`). Needs `mixes.read`.
- `POST /api/lucy-cloud/plans/{plan}/rerun` (flag `lucy.reruns`): a step card's filter edit,
  run again with no model (`cloud_plans.rerun`). Needs `mixes.read`; the plan must be in one of
  the person's own conversations, else it answers like a made-up id (404).
- `GET /api/admin/lucy/traces/{turn}` (flag `lucy.staff_trace`): one turn's plans for staff,
  zero PII (`cloud_trace`), through the console's staff session; needs
  `support.diagnostics.read`, which is audited.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine

from selecta.authz.roles import WorkspaceAction
from selecta.identity.tokens import Claims
from selecta.lucy import cloud_plans, cloud_trace, hooks
from selecta.lucy.page_context import PageContext

TRACE_PERMISSION = "support.diagnostics.read"


class HooksBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_context: PageContext | None = None


class CardFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, max_length=40)
    op: str = Field(default="eq", max_length=16)
    value: str | int | float | bool | None = None


class RerunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str = Field(min_length=1, max_length=64)
    filters: list[CardFilter] = Field(default_factory=list, max_length=12)


def install(app: FastAPI, *, engine: Engine, current_claims: Callable[..., Claims],
            principal_for: Callable[..., Any]) -> None:
    def who(request: Request, claims: Claims):
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(WorkspaceAction.MIXES_READ):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        return principal

    def decided(principal: Any, flag_id: str) -> bool:
        from selecta.lucy.cloud_weft import flag_on
        from selecta.persistence import transaction

        with transaction(engine, principal.workspace.id) as conn:
            return flag_on(conn, principal.workspace.id, getattr(app.state, "flag_rules", None),
                           flag_id)

    @app.post("/api/lucy-cloud/hooks")
    def page_hooks(body: HooksBody, request: Request,
                   claims: Claims = Depends(current_claims)):  # noqa: B008
        who(request, claims)
        return {"hooks": hooks.shown(body.page_context)}

    @app.post("/api/lucy-cloud/plans/{plan}/rerun")
    def rerun(plan: str, body: RerunBody, request: Request,
              claims: Claims = Depends(current_claims)):  # noqa: B008
        principal = who(request, claims)
        from selecta.lucy import cloud_cansee

        ws = principal.workspace.id
        try:
            return cloud_plans.rerun(
                engine, ws, principal.user.id, plan, body.step,
                [one.model_dump() for one in body.filters],
                measured=cloud_cansee.measured_for(
                    engine, ws, lambda flag_id: decided(principal, flag_id)),
                tags=cloud_cansee.tags_for(lambda flag_id: decided(principal, flag_id)),
                trace=decided(principal, cloud_trace.FLAG))
        except cloud_plans.RerunRefused as refused:
            raise HTTPException(status_code=refused.status, detail={
                "code": refused.code, "message": refused.message}) from refused

    @app.get("/api/admin/lucy/traces/{turn}")
    def staff_trace(turn: str, request: Request,
                    claims: Claims = Depends(current_claims)):  # noqa: B008
        from selecta.admin import http
        from selecta.authz.check import authorize

        actor = http.staff_actor(engine, request, claims)

        def read(conn: Any) -> dict[str, Any]:
            authorize(conn, actor, TRACE_PERMISSION)
            return {"turn": turn, "plans": cloud_trace.for_turn(conn, turn[:64])}

        return http.run(engine, actor, read)


__all__ = ["CardFilter", "HooksBody", "RerunBody", "TRACE_PERMISSION", "install"]
