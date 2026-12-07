"""The must-have survey's routes (`survey.must_have` holds the rules).

For a signed-in member, owned by `account.must_have_survey` and decided per account by the Cloud
app's flag middleware (build, mode, plan, rules, kill switch), so a member the flag is off for is
answered `flag_off` before any of this runs:

- `GET /api/account/survey`: whether to ask this member now (`ask`), and where they stand.
- `POST /api/account/survey`: their answers. The first question is required; the other three
  are optional, at most `MAX_TEXT` characters each, and unknown fields are refused. A member who
  has not really used SelectaDJ yet is refused (409 `survey_not_open`), so the tally holds only
  people who have. Answering twice keeps the first answers and says `already`.
- `POST /api/account/survey/dismiss`: "Not now".

Each names the caller's workspace first (`principal_for`), reads and writes only the caller's own
row inside that workspace's transaction, and is held by its own rate limit (`ratelimit.STRICT`).
A press sent twice with the same Idempotency-Key gets the first answer back (`replay`).

For staff, owned by `admin.must_have_survey` (which needs `admin.console`), with a live admin
session (`admin.http`), read only:

- `GET /api/admin/survey/must-have`: counts per answer, for everyone and by plan, with the share
  against the 40% bar. Counts only, so it needs `platform.dashboard.read`.
- `GET /api/admin/survey/must-have/answers`: what members wrote, for one answer to the first
  question, newest first, at most 50 a page. Members' own words, so it needs
  `accounts.read_metadata`, whose every use is written to the audit log. No account is named.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Connection, Engine

from selecta.admin import http
from selecta.authz.check import Actor, authorize
from selecta.billing import plans, stripe_sync
from selecta.identity.route_access import principal_of
from selecta.identity.routes import principal_or_refusal
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, transaction
from selecta.survey import must_have
from selecta.survey.schema import FEELINGS, MAX_TEXT

Feeling = Literal["very_disappointed", "somewhat_disappointed", "not_disappointed", "no_longer_use"]
NOT_OPEN = "This survey opens once you have listened to SelectaDJ for a while."


class Answers(BaseModel):
    """The four answers, as `POST /api/account/survey` takes them."""

    model_config = ConfigDict(extra="forbid")

    feeling: Feeling
    who_benefits: str = Field(default="", max_length=MAX_TEXT)
    main_benefit: str = Field(default="", max_length=MAX_TEXT)
    improve: str = Field(default="", max_length=MAX_TEXT)


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any] = principal_or_refusal,
) -> None:
    @app.get("/api/account/survey")
    def survey_standing(
        request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        who = principal_of(principal_for, engine, request, claims)
        with transaction(engine, who.workspace.id) as conn:
            return must_have.standing(conn, who, db_now(conn))

    @app.post("/api/account/survey")
    def survey_answer(
        body: Answers, request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        who = principal_of(principal_for, engine, request, claims)
        with transaction(engine, who.workspace.id) as conn:
            if not must_have.used_enough(conn, who):
                raise HTTPException(
                    status_code=409, detail={"code": "survey_not_open", "message": NOT_OPEN}
                )
            entitlement = stripe_sync.effective_entitlement(conn, who.workspace.id)
            plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
            kept = must_have.answer(
                conn,
                workspace_id=who.workspace.id,
                user_id=who.user.id,
                plan_id=plan.id,
                feeling=body.feeling,
                who_benefits=body.who_benefits,
                main_benefit=body.main_benefit,
                improve=body.improve,
                now=db_now(conn),
            )
        return {"recorded": True, "already": not kept}

    @app.post("/api/account/survey/dismiss")
    def survey_dismiss(
        request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        who = principal_of(principal_for, engine, request, claims)
        with transaction(engine, who.workspace.id) as conn:
            count = must_have.dismiss(
                conn, workspace_id=who.workspace.id, user_id=who.user.id, now=db_now(conn)
            )
        return {"dismissals": count, "ask_again": count < must_have.MAX_DISMISSALS}

    def staff(request: Request, claims: Claims, read: Callable[[Connection, Actor], Any]) -> Any:
        actor = http.staff_actor(engine, request, claims)
        return http.run(engine, actor, lambda conn: read(conn, actor))

    @app.get("/api/admin/survey/must-have")
    def admin_survey_tally(
        request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        def read(conn: Connection, actor: Actor) -> dict[str, Any]:
            authorize(conn, actor, "platform.dashboard.read")
            found = must_have.tally(conn, db_now(conn))
            for plan_id, summary in found["plans"].items():
                summary["label"] = _plan_label(plan_id)
            return found

        return {"tally": staff(request, claims, read)}

    @app.get("/api/admin/survey/must-have/answers")
    def admin_survey_answers(
        request: Request,
        feeling: str,
        plan: str | None = Query(default=None, max_length=32),
        limit: int = Query(default=25, ge=1, le=must_have.PAGE_CAP),
        offset: int = Query(default=0, ge=0, le=1_000_000),
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        def read(conn: Connection, actor: Actor) -> dict[str, Any]:
            # members' own words: a sensitive read, so each one is in the audit log. The
            # permission comes before the answer asked for is looked at (SC-0401-01), so staff
            # without it are refused the same way whatever answer they named.
            authorize(conn, actor, "accounts.read_metadata")
            if feeling not in FEELINGS:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "bad_feeling", "message": "That is not one of the answers."},
                )
            return must_have.answers(
                conn, feeling=feeling, plan=plan or None, limit=limit, offset=offset
            )

        return {"page": staff(request, claims, read)}


def _plan_label(plan_id: str) -> str:
    """The plan's name as members see it, or the id itself for one the catalogue has dropped."""
    known = {plan.id: plan.label for plan in plans.current_plans()}
    return known.get(plan_id, plan_id.replace("_", " ").capitalize())


__all__ = ["Answers", "install_routes"]
