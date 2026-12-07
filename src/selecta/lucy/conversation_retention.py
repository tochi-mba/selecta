"""Lucy conversations unused for 24 months are removed (T-20261129-ef04).

docs/saas/12-security-privacy-legal.md section 12.4 keeps a Lucy conversation until the member
deletes it, or until it has gone 24 months without use. "Use" is the conversation's
`updated_at`, which every message, rename and archive moves (`cloud_store.touch`). A removed
conversation goes the way the member's own Delete takes it (`cloud_store.delete_conversation`):
the conversation and everything said in it; mixes saved from it stay.

The maintenance leader runs it once a day (`maintain_hosted`, task `lucy_retention`), at most
`BATCH` conversations a run. It deletes only while `lucy.conversation_retention` is on, which
ships off: off, the run is dry and only counts what it would remove, so the owner can read the
count in the maintenance log before switching it on.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta import flags
from selecta.lucy import cloud_store
from selecta.lucy.cloud_schema import lucy_cloud_conversations as conversations
from selecta.persistence import db_now, transaction

log = logging.getLogger(__name__)

FLAG = "lucy.conversation_retention"
TASK_NAME = "lucy_retention"
EVERY_S = 86_400.0
IDLE_S = 730 * 86_400.0  # 24 months
BATCH = 500


def idle(engine: Engine, now: float | None = None,
         limit: int = BATCH) -> list[tuple[str, str, str]]:
    """(workspace, member, conversation) for conversations unused for 24 months, oldest first."""
    with transaction(engine) as conn:
        moment = db_now(conn) if now is None else now
        rows = conn.execute(
            sa.select(conversations.c.workspace_id, conversations.c.user_id, conversations.c.id)
            .where(conversations.c.updated_at < moment - IDLE_S)
            .order_by(conversations.c.updated_at, conversations.c.id).limit(limit)).all()
    return [(row.workspace_id, row.user_id, row.id) for row in rows]


def expire(engine: Engine, *, now: float | None = None,
           dry_run: Callable[[], bool] | None = None) -> dict[str, int | bool]:
    """Remove (or, dry, count) one batch of idle conversations."""
    dry = (not flags.on_if_known(FLAG)) if dry_run is None else dry_run()
    found = idle(engine, now)
    removed = 0
    if not dry:
        for workspace_id, user_id, conversation_id in found:
            with transaction(engine, workspace_id) as conn:
                try:
                    cloud_store.delete_conversation(conn, workspace_id, user_id, conversation_id)
                except LookupError:
                    continue  # the member deleted it meanwhile: nothing left to remove
            removed += 1
    if found:
        log.info("Lucy conversations unused for 24 months: %d found, %d removed%s.", len(found),
                 removed, " (dry run: lucy.conversation_retention is off)" if dry else "")
    return {"found": len(found), "removed": removed, "dry_run": dry}


def task(engine: Engine):
    """The maintenance leader's `lucy_retention` task."""
    from selecta.work.maintenance import Task

    return Task(TASK_NAME, EVERY_S, lambda _fence: expire(engine))


__all__ = ["BATCH", "FLAG", "IDLE_S", "TASK_NAME", "expire", "idle", "task"]
