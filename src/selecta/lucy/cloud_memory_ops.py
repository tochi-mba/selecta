"""What Lucy remembers in Cloud, as two operations over `lucy_cloud_memory` (ADR-0490 phase 5).

- `memory.facts` (read): the workspace's house rules, newest first, in the member's own words.
- `memory.remember` (save): keep one rule, only when the message itself asks Lucy to remember
  something ("remember", "from now on", "keep in mind", "house rule"). A model can never decide
  on its own to keep something; a rule the person did not ask for is refused in one sentence.

These rows are the ones Settings shows under "What Lucy remembers" (`selecta.taste.routes`,
flag `learning.lucy_memory`), where the person reads and forgets each one. So both operations
are offered only while that card is on (`cloud_jobs.memory_on`): Lucy never keeps something
the person cannot see and remove.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import sqlalchemy as sa
from weftai import value
from weftai.schema.spec import any_schema, object_schema, string_schema

from selecta.lucy import policy
from selecta.lucy.cloud_port import Refused, Said
from selecta.persistence import new_id, transaction

ASKED = re.compile(r"\b(remember|from now on|keep in mind|house rules?|don't forget)\b", re.I)
"""Words in the person's own message that ask Lucy to keep something."""
RULE_CHARS = 300
SHOWN = 30
"""Rules `memory.facts` reads, newest first (`TasteSnapshot` reads as many)."""


def most_rules() -> int:
    from selecta.taste.routes import MOST_RULES

    return MOST_RULES


def _ctx(run: Any) -> Any:
    return run.ctx.data.ctx


def _tell(run: Any, said: str) -> None:
    """Tell the model, and keep the person's words for the step's card (`cloud_ops`)."""
    from selecta.lucy.cloud_ops import _notice

    _notice(run, said)


def _facts(run: Any) -> list[dict[str, Any]]:
    from selecta.taste.schema import lucy_cloud_memory as memory

    ctx = _ctx(run)
    with transaction(ctx.engine, ctx.workspace_id) as conn:
        rows = conn.execute(
            sa.select(memory.c.subject, memory.c.value)
            .where(memory.c.workspace_id == ctx.workspace_id, memory.c.forgotten.is_(False))
            .order_by(memory.c.updated_at.desc(), memory.c.id).limit(SHOWN)
        ).all()
    if not rows:
        _tell(run, Said("Nothing is remembered yet.", "Lucy remembers nothing yet."))
    else:
        _tell(run, Said("These are the person's own house rules; keep to them unless they ask "
                        "otherwise.", None))
    return [{"rule": policy.clean_text(f"{row.subject}: {row.value}" if row.subject
                                       else row.value, RULE_CHARS)} for row in rows]


def asked_to_remember(text: str | None) -> bool:
    return bool(ASKED.search(text or ""))


def _remember(run: Any) -> dict[str, Any]:
    from selecta.taste.schema import lucy_cloud_memory as memory

    job = getattr(run.ctx, "job", None)
    if not asked_to_remember(getattr(job, "text", None)):
        raise Refused("Only keep a rule when the person's message asks you to remember it.",
                      person="Lucy keeps a rule only when you ask her to remember it.")
    words = policy.clean_text(run.input["rule"], RULE_CHARS)
    if not words:
        raise Refused("Give the rule in the person's own words.",
                      person="There was no rule to remember.")
    ctx = _ctx(run)
    now = time.time()
    with transaction(ctx.engine, ctx.workspace_id) as conn:
        active = memory.c.workspace_id == ctx.workspace_id, memory.c.forgotten.is_(False)
        same = conn.execute(sa.select(memory.c.id).where(*active, memory.c.value == words)
                            .limit(1)).first()
        if same is not None:
            _tell(run, Said("That rule was already kept.", "Lucy already keeps that rule."))
            return {"remembered": words, "new": False}
        count = int(conn.execute(sa.select(sa.func.count()).select_from(memory)
                                 .where(*active)).scalar_one())
        if count >= most_rules():
            raise Refused(f"Lucy keeps up to {most_rules()} house rules and has that many; "
                          "nothing was kept. The person can forget one in Settings.",
                          person=f"Lucy keeps up to {most_rules()} house rules. Forget one in "
                                 "Settings first.")
        conn.execute(sa.insert(memory).values(
            id=new_id(), workspace_id=ctx.workspace_id, kind="explicit", subject="",
            value=words, forgotten=False, created_at=now, updated_at=now))
    _tell(run, Said("Kept. The person can see and forget it in Settings, What Lucy remembers.",
                    "Kept. You can see it and forget it in Settings, under What Lucy "
                    "remembers."))
    return {"remembered": words, "new": True}


MEMORY_OPS = frozenset({"memory.facts", "memory.remember"})


def register(builder: Any, guarded: Callable[[Any], Any]) -> None:
    """Add the two memory operations to a bundle that is being built."""
    builder.define(
        "memory.facts",
        "The house rules the person asked Lucy to keep, in their words, newest first.",
        object_schema({}), value(any_schema()), guarded(_facts),
        title="Reading what Lucy remembers", family="history",
    )
    builder.define(
        "memory.remember",
        "Keep one house rule the person asked you to remember in this message, in their "
        "words. Never on your own.",
        object_schema({"rule": string_schema()}), value(any_schema()), guarded(_remember),
        tier="save", title="Remembering what you said", family="history",
        examples=[{"input": {"rule": "No explicit songs before 9pm"}}],
    )


__all__ = ["ASKED", "MEMORY_OPS", "asked_to_remember", "most_rules", "register"]
