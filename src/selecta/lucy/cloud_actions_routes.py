"""The routes of Lucy's action cards (flag `lucy.actions`), under `/api/lucy-cloud`.

- `POST /actions/{action}/accept` `{idempotency_key, option?}`: the person's click. It resumes
  the waiting step with WeftAI's rerun and the decision "approve" (`cloud_actions.resume`);
  the step re-checks what it changes and refuses a stale one in words. A failed action may be
  accepted again ("Try again").
- `POST /actions/{action}/decline`: "Not now". It resumes the step with "decline": nothing runs.
- `POST /actions/{action}/undo` `{idempotency_key}`: runs the action's inverse
  (`cloud_actions_run.UNDO`) while it can still be undone, else refuses with the reason.
- `POST /actions/{action}/done` `{outcome, message?}`: the page says how an action it carried out
  went (`run_on_page`, `playback.moveTo`).

Each answers the action's JSON (`cloud_actions_store.action_json`) and tells the conversation
(`action.updated`), so every open device's card changes with it. The same idempotency key
again answers the first answer and does nothing twice; one accept wins when two arrive at once
(the row is claimed before anything runs). Refusals: 404 `not_found` for an action that is not
the person's own (exactly as for a made-up id); 403 `not_allowed` without the workspace
permission the kind needs, `flag_off` with `lucy.actions` off for the account, `lucy_off` with
Lucy, or saving, off in their settings; 409 `stale`, `not_waiting` or `expired`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine

from selecta.authz.roles import WorkspaceAction
from selecta.identity.tokens import Claims
from selecta.lucy import cloud_actions, cloud_cards, cloud_settings
from selecta.lucy import cloud_actions_run as run
from selecta.lucy import cloud_actions_store as kept
from selecta.lucy.cloud_action_schema import lucy_cloud_actions as actions
from selecta.persistence import transaction

log = logging.getLogger("selecta.lucy.cloud")

OPTIONS = ("apply", "after_this_song", "now", "save", "accept")
ANSWERED = "This was already answered, on this or another device."


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=1, max_length=64)
    option: Literal["apply", "after_this_song", "now", "save", "accept"] | None = None


class UndoBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=1, max_length=64)


class DoneBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["applied", "failed"]
    message: str | None = Field(default=None, max_length=300)


def _refused(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _missing() -> HTTPException:
    return _refused(404, "not_found", "That action isn't here.")


def install(app: FastAPI, *, engine: Engine, current_claims: Callable[..., Claims],
            principal_for: Callable[..., Any]) -> None:
    def rules() -> Any:
        return getattr(app.state, "flag_rules", None)

    def decided(workspace_id: str, flag_id: str) -> bool:
        from selecta.lucy.cloud_weft import flag_on

        with transaction(engine, workspace_id) as conn:
            return flag_on(conn, workspace_id, rules(), flag_id)

    def opened(request: Request, claims: Claims, action_id: str) -> tuple[Any, Any]:
        """The person, and their own action: the workspace named first, then their settings
        and the flag, then the row (another person's answers exactly like a made-up id),
        then the permission its kind needs."""
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(WorkspaceAction.MIXES_READ):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        ws = principal.workspace.id
        with transaction(engine, ws) as conn:
            choices = cloud_settings.choices(conn, principal.user.id)
            if not choices["enabled"] or not choices["phases"]["chat"]:
                raise _refused(403, "lucy_off", "Lucy is turned off in your settings.")
            from selecta.lucy.cloud_weft import flag_on

            if not flag_on(conn, ws, rules(), cloud_actions.FLAG):
                raise _refused(403, "flag_off", "Lucy's actions are turned off here.")
            kept.sweep_stuck(conn, ws, action_id=action_id)  # a stopped claim is Try again
            row = kept.load(conn, ws, action_id)
        if row is None or row.user_id != principal.user.id:
            raise _missing()
        if not principal.can(cloud_actions.PERMISSIONS.get(row.kind, WorkspaceAction.MIXES_EDIT)):
            raise _refused(403, "not_allowed", "Only someone who can change this account's "
                                               "music can do this.")
        if row.kind.startswith("mix.") and not choices["phases"]["commit"]:
            raise _refused(403, "lucy_off", "Saving is turned off in Lucy's settings.")
        return principal, row

    def answer(ws: str, action_id: str) -> dict[str, Any]:
        with transaction(engine, ws) as conn:
            return kept.action_json(kept.load(conn, ws, action_id))

    def ctx_for(principal: Any, row: Any, option: str | None) -> cloud_actions.ActionCtx:
        from selecta.lucy import cloud_cansee, cloud_port
        from selecta.lucy.cloud_tools import CloudCtx

        ws = principal.workspace.id
        cloud = CloudCtx(engine=engine, workspace_id=ws, user_id=principal.user.id,
                         conversation_id=row.conversation_id, turn_id=row.turn_id,
                         proposals_on=False)
        cloud.account = all(decided(ws, flag_id) for flag_id in cloud_actions.ACCOUNT_FLAGS)
        data = cloud_port.CloudData(
            cloud, measured=cloud_cansee.measured_for(engine, ws,
                                                      lambda flag_id: decided(ws, flag_id)),
            tags=cloud_cansee.tags_for(lambda flag_id: decided(ws, flag_id)))
        return cloud_actions.ActionCtx(
            data=data, action_id=row.id, action_base=row.base, action_option=option,
            rooms=lambda: getattr(app.state, "rooms", None), principal=principal, rules=rules())

    def option_of(row: Any, asked: str | None) -> str | None:
        offered = [one.get("id") for one in row.options or [] if isinstance(one, dict)]
        if asked in offered:
            return asked
        return offered[0] if offered else None

    @app.post("/api/lucy-cloud/actions/{action}/accept")
    def accept(action: str, body: AcceptBody, request: Request,
               claims: Claims = Depends(current_claims)):  # noqa: B008
        principal, row = opened(request, claims, action)
        ws = principal.workspace.id
        if row.accept_key == body.idempotency_key:
            return kept.action_json(row)  # the same press again: the first answer
        if row.status == "stale":
            raise _refused(409, "stale", row.error or cloud_cards.STALE_WORDS)
        if row.status not in ("pending", "failed"):
            raise _refused(409, "not_waiting", ANSWERED)
        if row.kind.startswith("mix.") and not all(
                decided(ws, flag_id) for flag_id in cloud_actions.ACCOUNT_FLAGS):
            # the mix that plays is the browser's recipe again: this change was for another mix
            with transaction(engine, ws) as conn:
                kept.update(conn, ws, row.id, when_status=("pending", "failed"),
                            status="stale", error=cloud_cards.STALE_WORDS)
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
            raise _refused(409, "stale", cloud_cards.STALE_WORDS)
        option = option_of(row, body.option)
        with transaction(engine, ws) as conn:
            claimed = kept.update(conn, ws, row.id, when_status=("pending", "failed"),
                                  status="applying", accept_key=body.idempotency_key,
                                  error=None)
            if claimed:
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
        if not claimed:
            now = answer(ws, row.id)
            with transaction(engine, ws) as conn:
                again = kept.load(conn, ws, row.id)
            if again.accept_key == body.idempotency_key:
                return now
            raise _refused(409, "not_waiting", ANSWERED)
        try:
            ended = cloud_actions.resume(ctx_for(principal, row, option), row, "approve")
        except Exception:  # noqa: BLE001 - the card always ends truthfully
            log.exception("Cloud Lucy: the action %s could not run", row.kind)
            ended = cloud_actions.Resumed("failed", error=cloud_actions.NOT_DONE)
        status = ended.status if ended.code is None else "stale"
        values: dict[str, Any] = {"status": status, "error": ended.error}
        if ended.result is not None:
            values["result"] = ended.result
        if ended.undo is not None:
            values["undo"] = ended.undo
        if ended.run_on_page is not None:
            values["run_on_page"] = ended.run_on_page
        with transaction(engine, ws) as conn:
            kept.update(conn, ws, row.id, **values)
            others = (kept.end_earlier_undo(conn, ws, row.kind, row.id)
                      if status == "applied" else [])
            for one in [kept.load(conn, ws, row.id), *others]:
                kept.tell(conn, ws, one)
        if ended.code is not None:
            raise _refused(409, ended.code, ended.error or ANSWERED)
        if status == "stale":
            raise _refused(409, "stale", ended.error or cloud_cards.STALE_WORDS)
        return answer(ws, row.id)

    @app.post("/api/lucy-cloud/actions/{action}/decline")
    def decline(action: str, request: Request,
                claims: Claims = Depends(current_claims)):  # noqa: B008
        principal, row = opened(request, claims, action)
        ws = principal.workspace.id
        if row.status == "declined":
            return kept.action_json(row)
        with transaction(engine, ws) as conn:
            claimed = kept.update(conn, ws, row.id, when_status=("pending",), status="declined")
            if claimed:
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
        if not claimed:
            now = answer(ws, row.id)
            if now["status"] == "declined":
                return now
            raise _refused(409, "not_waiting", ANSWERED)
        try:
            # WeftAI records the decision; a declined write is skipped and nothing runs
            cloud_actions.resume(ctx_for(principal, row, None), row, "decline")
        except Exception:  # noqa: BLE001 - declining needs nothing more to happen
            log.exception("Cloud Lucy: a declined action could not be recorded")
        return answer(ws, row.id)

    @app.post("/api/lucy-cloud/actions/{action}/undo")
    def undo(action: str, body: UndoBody, request: Request,
             claims: Claims = Depends(current_claims)):  # noqa: B008
        principal, row = opened(request, claims, action)
        ws = principal.workspace.id
        if row.undo_key == body.idempotency_key:
            return kept.action_json(row)
        if row.status != "applied":
            raise _refused(409, "not_waiting", "Only an applied change can be undone.")
        held = row.undo if isinstance(row.undo, dict) else {}
        undoing = run.UNDO.get(row.kind)
        if not held.get("available") or undoing is None:
            raise _refused(409, "stale", held.get("reason") or cloud_cards.NO_UNDO.get(
                row.kind, "This can't be undone."))
        with transaction(engine, ws) as conn:
            claimed = conn.execute(
                actions.update().where(actions.c.workspace_id == ws, actions.c.id == row.id,
                                       actions.c.status == "applied",
                                       actions.c.undo_key.is_(None))
                .values(undo_key=body.idempotency_key)).rowcount
        if not claimed:
            now = answer(ws, row.id)
            with transaction(engine, ws) as conn:
                again = kept.load(conn, ws, row.id)
            if again.undo_key == body.idempotency_key:
                return now
            raise _refused(409, "not_waiting", ANSWERED)
        env = run.env_of(ctx_for(principal, row, None))
        try:
            done = undoing(env, held.get("data") or {})
        except (run.Refusal, sa.exc.SQLAlchemyError) as refused:
            words = (refused.message if isinstance(refused, run.Refusal)
                     else cloud_actions.NOT_DONE)
            with transaction(engine, ws) as conn:
                kept.update(conn, ws, row.id, undo_key=None,
                            undo={**held, "available": False, "reason": words})
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
            raise _refused(409, "stale", words) from None
        result = {"message": done["message"]}
        if done.get("next_up"):
            result["next_up"] = done["next_up"]
        if isinstance(done.get("run_on_page"), dict):
            # the page carries the Undo out (a move back) and says how it went through /done
            with transaction(engine, ws) as conn:
                kept.update(conn, ws, row.id, status="applying", result=result,
                            run_on_page=done["run_on_page"],
                            undo={**held, "available": False, "reason": done["message"]})
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
            return answer(ws, row.id)
        with transaction(engine, ws) as conn:
            kept.update(conn, ws, row.id, status="undone", result=result,
                        undo={"available": False, "reason": "Undone.", "data": None})
            kept.tell(conn, ws, kept.load(conn, ws, row.id))
        return answer(ws, row.id)

    @app.post("/api/lucy-cloud/actions/{action}/done")
    def done(action: str, body: DoneBody, request: Request,
             claims: Claims = Depends(current_claims)):  # noqa: B008
        principal, row = opened(request, claims, action)
        ws = principal.workspace.id
        if row.kind not in cloud_actions.PAGE_KINDS:
            raise _refused(409, "not_waiting", "The page doesn't carry this one out.")
        back = (row.undo or {}) if isinstance(row.undo, dict) else {}
        if row.run_on_page is None and (row.status == body.outcome or (
                row.status == "undone" and body.outcome == "applied")):
            return kept.action_json(row)
        if row.status != "applying":
            raise _refused(409, "not_waiting", ANSWERED)
        said = (row.result or {}).get("message") if isinstance(row.result, dict) else None
        page = row.run_on_page if isinstance(row.run_on_page, dict) else {}
        values: dict[str, Any] = {"status": body.outcome, "run_on_page": None}
        if (page.get("args") or {}).get("undo"):
            # the move back of an Undo: done, or the music stays where it went
            if body.outcome == "applied":
                values.update(status="undone", result={"message": body.message or said or "Done."},
                              undo={"available": False, "reason": "Undone.", "data": None})
            else:
                values.update(status="applied", error=None, undo={
                    **back, "available": False,
                    "reason": body.message or "The device didn't take the music back."})
        elif body.outcome == "applied":
            values["result"] = {"message": body.message or said or "Done."}
        else:
            values["error"] = body.message or "The device didn't take the music."
        with transaction(engine, ws) as conn:
            claimed = kept.update(conn, ws, row.id, when_status=("applying",), **values)
            if claimed:
                kept.tell(conn, ws, kept.load(conn, ws, row.id))
        if not claimed:
            raise _refused(409, "not_waiting", ANSWERED)
        return answer(ws, row.id)


__all__ = ["AcceptBody", "DoneBody", "OPTIONS", "UndoBody", "install"]
