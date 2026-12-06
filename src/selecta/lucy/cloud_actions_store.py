"""Lucy's action rows (`lucy_cloud_actions`): kept, answered as the card's JSON, and told.

An action's JSON is the contract the page draws its card from (docs/engineering/
lucy-actions.md, section 5): `id` (the WeftAI approval request's id), `kind`, `status`, `title`,
`summary`, `preview`, `options`, `result`, `undo` (`{available, reason?}`), `error`,
`run_on_page`, `conversation_id`, `turn_id`, `created_at` and `updated_at` (seconds). Every
change of status is told to the conversation as `action.proposed` or `action.updated`, an event
whose payload is `{"action": <the JSON>}`, so every open device's card stays in step.

Each function takes the caller's workspace transaction, so PostgreSQL's row-level security holds
it to the workspace, and filters by `workspace_id` as well, as every Lucy table does.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.lucy import cloud_cards, policy
from selecta.lucy.cloud_action_schema import lucy_cloud_actions as actions
from selecta.persistence import db_now

STATUSES = ("pending", "applying", "applied", "declined", "stale", "replaced", "failed",
            "undone")
PROPOSED, UPDATED = "action.proposed", "action.updated"
SHOWN = 50
"""Actions a conversation's snapshot carries, newest last."""
MIX_KINDS = frozenset({"mix.apply", "mix.playNew", "mix.playNext", "mix.steer",
                       "mix.transition", "mix.lock"})
"""Kinds whose Undo is the mix's own: a later one applied ends an earlier one's Undo."""
TOLD_SINCE = ("applied", "declined", "undone", "failed", "stale")
"""What Lucy's next turn is told about (`since_words`)."""
TOLD_MOST = 6
STUCK_AFTER_S = 60.0
"""An action still applying this long after its claim was left by a process that stopped."""
STUCK_WORDS = "This stopped before it finished, so it may not have happened. Try again."
PAGE_RUN_KINDS = frozenset({"playback.moveTo"})
"""Kinds a page finishes (`cloud_actions.PAGE_KINDS`): applying while the page runs them."""


def _undo_view(undo: Any) -> dict[str, Any]:
    if not isinstance(undo, Mapping):
        return {"available": False}
    shown: dict[str, Any] = {"available": bool(undo.get("available"))}
    if undo.get("reason"):
        shown["reason"] = str(undo["reason"])
    return shown


def _result_view(result: Any) -> dict[str, Any] | None:
    if not isinstance(result, Mapping):
        return None
    shown: dict[str, Any] = {"message": str(result.get("message") or "")}
    if isinstance(result.get("next_up"), Mapping):
        shown["next_up"] = {"title": str(result["next_up"].get("title") or ""),
                            "artist": str(result["next_up"].get("artist") or "")}
    return shown


def action_json(row: Any) -> dict[str, Any]:
    """One action as the page's card reads it (module notes)."""
    return {
        "id": row.id,
        "kind": row.kind,
        "status": row.status,
        "title": row.title,
        "summary": row.summary or "",
        "preview": row.preview if isinstance(row.preview, Mapping) else None,
        "options": list(row.options or []),
        "result": _result_view(row.result),
        "undo": _undo_view(row.undo),
        "error": row.error,
        "run_on_page": row.run_on_page if isinstance(row.run_on_page, Mapping) else None,
        "conversation_id": row.conversation_id,
        "turn_id": row.turn_id,
        "created_at": float(row.created_at),
        "updated_at": float(row.updated_at),
    }


def load(conn: Connection, workspace_id: str, action_id: str) -> Any:
    return conn.execute(
        sa.select(actions).where(actions.c.workspace_id == workspace_id,
                                 actions.c.id == str(action_id)[:64])
    ).first()


def insert(conn: Connection, workspace_id: str, **values: Any) -> Any:
    """Keep a new action and return its row."""
    now = db_now(conn)
    row = {"workspace_id": workspace_id, "created_at": now, "updated_at": now,
           "summary": "", "target": "", **values}
    row["title"] = policy.clean_text(row.get("title"), 200)
    row["summary"] = policy.clean_text(row.get("summary"), 600)
    row["target"] = str(row.get("target") or "")[:200]
    if row.get("error"):
        row["error"] = policy.clean_text(row["error"], 400)
    conn.execute(actions.insert().values(**row))
    return load(conn, workspace_id, row["id"])


def update(conn: Connection, workspace_id: str, action_id: str, *,
           when_status: Iterable[str] | None = None, **values: Any) -> bool:
    """Change an action; with `when_status`, only while it has one of those statuses (a claim:
    the one caller that changes it wins). True when it changed."""
    if "error" in values and values["error"]:
        values["error"] = policy.clean_text(values["error"], 400)
    statement = actions.update().where(actions.c.workspace_id == workspace_id,
                                       actions.c.id == action_id)
    if when_status is not None:
        statement = statement.where(actions.c.status.in_(list(when_status)))
    done = conn.execute(statement.values(updated_at=db_now(conn), **values))
    return bool(done.rowcount)


def replace_older(conn: Connection, workspace_id: str, kind: str, target: str,
                  keep: str) -> list[Any]:
    """A newer action of the same kind and target replaces any older one still waiting.
    Returns the rows it replaced, to tell their conversations."""
    older = conn.execute(
        sa.select(actions.c.id).where(
            actions.c.workspace_id == workspace_id, actions.c.kind == kind,
            actions.c.target == str(target or "")[:200], actions.c.status == "pending",
            actions.c.id != keep)
    ).scalars().all()
    replaced = []
    for one in older:
        if update(conn, workspace_id, one, when_status=("pending",), status="replaced"):
            replaced.append(load(conn, workspace_id, one))
    return replaced


def end_earlier_undo(conn: Connection, workspace_id: str, kind: str, keep: str) -> list[Any]:
    """A mix change just applied: an earlier applied mix change can no longer be undone from
    its card (Undo lasts until the next change to the same thing). Returns those rows."""
    if kind not in MIX_KINDS:
        return []
    rows = conn.execute(
        sa.select(actions).where(
            actions.c.workspace_id == workspace_id, actions.c.kind.in_(sorted(MIX_KINDS)),
            actions.c.status == "applied", actions.c.id != keep)
    ).all()
    ended = []
    for row in rows:
        undo = dict(row.undo or {})
        if not undo.get("available"):
            continue
        undo.update(available=False, reason=cloud_cards.REPLACED_UNDO)
        update(conn, workspace_id, row.id, undo=undo)
        ended.append(load(conn, workspace_id, row.id))
    return ended


def sweep_stuck(conn: Connection, workspace_id: str, *, conversation_id: str | None = None,
                action_id: str | None = None) -> list[Any]:
    """Accept claims an action (applying) before it runs. A process that stops between the
    claim and the end would leave it applying for ever, so one applying for longer than
    `STUCK_AFTER_S` is marked failed with plain words, which Accept takes again (Try again).
    A kind a page finishes is left alone, and so is one handed to a page (`run_on_page`).
    Returns the rows it changed, told to their conversation."""
    found = sa.select(actions.c.id, actions.c.run_on_page).where(
        actions.c.workspace_id == workspace_id, actions.c.status == "applying",
        actions.c.kind.not_in(sorted(PAGE_RUN_KINDS)),
        actions.c.updated_at < db_now(conn) - STUCK_AFTER_S)
    if conversation_id is not None:
        found = found.where(actions.c.conversation_id == conversation_id)
    if action_id is not None:
        found = found.where(actions.c.id == str(action_id)[:64])
    swept = []
    for one, page in conn.execute(found).all():
        if page:
            continue
        if update(conn, workspace_id, one, when_status=("applying",), status="failed",
                  error=STUCK_WORDS):
            row = load(conn, workspace_id, one)
            tell(conn, workspace_id, row)
            swept.append(row)
    return swept


def for_conversation(conn: Connection, workspace_id: str,
                     conversation_id: str) -> list[dict[str, Any]]:
    """The conversation's actions for its snapshot, oldest first (the newest `SHOWN`). One
    stuck at applying is failed first (`sweep_stuck`), so its card offers Try again."""
    sweep_stuck(conn, workspace_id, conversation_id=conversation_id)
    rows = conn.execute(
        sa.select(actions).where(actions.c.workspace_id == workspace_id,
                                 actions.c.conversation_id == conversation_id)
        .order_by(actions.c.created_at.desc(), actions.c.id.desc()).limit(SHOWN)
    ).all()
    return [action_json(row) for row in reversed(rows)]


def tell(conn: Connection, workspace_id: str, row: Any, kind: str = UPDATED) -> None:
    """Tell the action's conversation, so every open device's card changes with it."""
    from selecta.lucy import cloud_store

    if row is None or not cloud_store.exists(conn, workspace_id, row.conversation_id):
        return
    cloud_store.append_event(conn, workspace_id, row.conversation_id, kind,
                             {"action": action_json(row)})


def since_words(conn: Connection, workspace_id: str, conversation_id: str,
                since: float) -> str:
    """What became of Lucy's actions in this conversation since `since`, for her next turn:
    what the person accepted, declined or undid, and what failed or was stale. Empty when
    nothing did."""
    rows = conn.execute(
        sa.select(actions).where(
            actions.c.workspace_id == workspace_id,
            actions.c.conversation_id == conversation_id,
            actions.c.updated_at >= since, actions.c.status.in_(TOLD_SINCE))
        .order_by(actions.c.updated_at.desc()).limit(TOLD_MOST)
    ).all()
    said = []
    for row in reversed(rows):
        if row.status == "applied" and row.accept_key is None:
            continue  # applied in its own turn, which already said so
        what = policy.clean_text(row.title, 120)
        result = row.result if isinstance(row.result, Mapping) else {}
        if row.status == "applied":
            said.append(f"the person accepted '{what}' ({row.kind}): "
                        f"{policy.clean_text(result.get('message'), 160)}")
        elif row.status == "declined":
            said.append(f"the person declined '{what}' ({row.kind}); nothing changed")
        elif row.status == "undone":
            said.append(f"the person accepted '{what}' ({row.kind}) and then undid it")
        elif row.status == "stale":
            said.append(f"'{what}' ({row.kind}) was refused as stale: "
                        f"{policy.clean_text(row.error, 160)}")
        else:
            said.append(f"'{what}' ({row.kind}) failed: {policy.clean_text(row.error, 160)}")
    if not said:
        return ""
    return ("Since your last answer, about the actions you asked for: " + "; ".join(said)
            + ". Say so if it matters; never repeat an action that was declined unless asked.")


__all__ = ["MIX_KINDS", "PROPOSED", "STATUSES", "UPDATED", "action_json", "end_earlier_undo",
           "for_conversation", "insert", "load", "replace_older", "since_words", "tell",
           "update"]
