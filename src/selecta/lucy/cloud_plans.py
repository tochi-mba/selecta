"""Cloud Lucy's kept plans and the card rerun that needs no model (ADR-0490 phase 5).

`TurnPlans` is WeftAI's plan store for one turn (`weftai.PlanStore`): plans are kept in memory
for a rerun inside the turn, and, with `lucy.reruns` on, each plan is also written to
`lucy_cloud_plans` with the ids of the songs its seeded names held.

`rerun` is what a step card's filter edit calls (`POST /api/lucy-cloud/plans/{plan}/rerun`):
the plan's read steps run again with the one step changed, through WeftAI's own rerun
(`build_rerun`), on a fresh runtime with writes refused. No model is asked and nothing is
proposed or saved: a proposal step of the plan is left out, and so is any step that reads one.
It answers with the new card of every step that ran, in the person's words (`cloud_cards`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from weftai import create_memory_plan_store, create_memory_store

from selecta.lucy import cloud_cards, cloud_ops, cloud_port, cloud_store
from selecta.lucy.cloud_plan_schema import lucy_cloud_plans as kept_plans
from selecta.persistence import db_now, transaction

log = logging.getLogger("selecta.lucy.cloud")

FLAG = "lucy.reruns"
KEEP_DAYS = 14
KEEP_PER_CONVERSATION = 50
RERUN_SESSION = "rerun"
FIELD_NAMES = {"skip list": "never_play", "location": "where", "tempo": "bpm",
               "length": "minutes"}
"""A card's filter field (`cloud_ops._FIELD_LABELS`) back to the field it names."""
_NAMES = re.compile(r'"\$([A-Za-z_][A-Za-z0-9_]*)')
KEPT_TYPES = (cloud_ops.Tracks.name, cloud_ops.MixSongs.name)


class RerunRefused(Exception):
    """A rerun that cannot run as asked: `code` and one plain sentence."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def names_read(steps: list[dict[str, Any]]) -> set[str]:
    """Names a plan's steps refer to that are not its own steps (seeded or kept names)."""
    own = {str(step.get("id")) for step in steps}
    found = set()
    for step in steps:
        found |= set(_NAMES.findall(json.dumps(step.get("input"), default=str)))
    return found - own


class TurnPlans:
    """One turn's plan store: memory for the turn, `lucy_cloud_plans` when `keep` (module notes).
    The turn sets `next_plan` to its own plan id before each plan runs."""

    def __init__(self, engine: Any, workspace_id: str, conversation_id: str, turn_id: str, *,
                 keep: bool) -> None:
        self.engine, self.workspace_id = engine, workspace_id
        self.conversation_id, self.turn_id = conversation_id, turn_id
        self.keep = keep
        self.next_plan: str | None = None
        self.results: Any = None
        """The runtime's result store, for the songs a plan's seeded names held."""
        self._memory = create_memory_plan_store()

    def get(self, session_id: str, step_id: str) -> Any:
        return self._memory.get(session_id, step_id)

    def ids(self, session_id: str) -> list[str]:
        return self._memory.ids(session_id)

    def clear(self, session_id: str) -> None:
        self._memory.clear(session_id)

    def set(self, session_id: str, record: Any) -> None:
        self._memory.set(session_id, record)
        plan_id, self.next_plan = self.next_plan, None
        if self.keep and plan_id:
            self._write(plan_id, session_id, record)

    def _seeds(self, session_id: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        seeds: dict[str, Any] = {}
        for name in sorted(names_read(steps)):
            held = self.results.get(session_id, name) if self.results is not None else None
            if not held or held.get("kind") != "collection" or held.get("type") not in KEPT_TYPES:
                continue
            field = "id" if held["type"] == cloud_ops.Tracks.name else "song_id"
            seeds[name] = {"type": held["type"], "ids": [
                int(getattr(item, field)) for item in (held.get("items") or ())[:200]]}
        return seeds

    def _write(self, plan_id: str, session_id: str, record: Any) -> None:
        try:
            steps = json.loads(json.dumps(record["steps"], default=str))
            with transaction(self.engine, self.workspace_id) as conn:
                now = db_now(conn)
                conn.execute(kept_plans.insert().values(
                    workspace_id=self.workspace_id, id=plan_id,
                    conversation_id=self.conversation_id, turn_id=self.turn_id, steps=steps,
                    outcome=dict(record["outcome"]), seeds=self._seeds(session_id, steps),
                    created_at=now))
                _trim(conn, self.workspace_id, self.conversation_id, now)
        except Exception:  # noqa: BLE001 - a turn never fails because a plan was not kept
            log.exception("Cloud Lucy: a plan could not be kept for reruns")


def _trim(conn: Any, workspace_id: str, conversation_id: str, now: float) -> None:
    table = kept_plans
    conn.execute(table.delete().where(table.c.workspace_id == workspace_id,
                                      table.c.created_at < now - KEEP_DAYS * 86_400))
    old = conn.execute(
        sa.select(table.c.id).where(table.c.workspace_id == workspace_id,
                                    table.c.conversation_id == conversation_id)
        .order_by(table.c.created_at.desc(), table.c.id.desc()).offset(KEEP_PER_CONVERSATION)
    ).scalars().all()
    if old:
        conn.execute(table.delete().where(table.c.workspace_id == workspace_id,
                                          table.c.id.in_(old)))


# The rerun -------------------------------------------------------------------------------------


class RerunCtx:
    """What the hooks and operations ask of a turn, for one rerun: its cards are collected."""

    def __init__(self, data: cloud_port.CloudData) -> None:
        self.data, self.bundle = data, cloud_ops.bundle()
        self.steps_run, self.finished_steps, self.attempt = 0, set(), 1
        self.job = None
        self.said: dict[str, list[str]] = {}
        self.refusals: dict[str, str] = {}
        self.cards: dict[str, dict[str, Any]] = {}

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        if step is None or type == "step.started" or not type.startswith("step."):
            return
        self.cards[step] = cloud_cards.for_person(payload, refusal=self.refusals.get(step),
                                                  notices=self.said.get(step, ()))


def editable(operation: str) -> bool:
    """Steps a card's filter edit may change: a search, or a filter."""
    return operation == "tracks.search" or operation.endswith(".filter")


def edited_input(step: Mapping[str, Any], filters: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The step's input with the card's filters in place of its own."""
    given = dict(step.get("input") or {})
    if step.get("op") == "tracks.search":
        words = [str(one.get("value")).strip() for one in filters
                 if one.get("field") == "search" and str(one.get("value") or "").strip()]
        given.pop("text", None)
        given.pop("queries", None)
        if len(words) == 1:
            given["text"] = words[0]
        elif words:
            given["queries"] = words[:cloud_port.MAX_QUERIES]
        return given
    given["filters"] = [
        {"field": FIELD_NAMES.get(str(one.get("field")), str(one.get("field")).replace(" ", "_")),
         "op": str(one.get("op") or "eq"), "value": one.get("value")}
        for one in filters if one.get("field") and one.get("field") != "search"]
    return given


def read_only(steps: list[dict[str, Any]], available: set[str]) -> list[dict[str, Any]]:
    """The plan's read steps that can run with writes refused, in order: a write, and any step
    that reads a step that is not kept or a name that is not available, is left out."""
    bundle = cloud_ops.bundle()
    kept: list[dict[str, Any]] = []
    known = set(available)
    for step in steps:
        if bundle.tier_of(str(step.get("op"))) != "read":
            continue
        reads = set(_NAMES.findall(json.dumps(step.get("input"), default=str)))
        if reads - known:
            continue
        kept.append(step)
        known.add(str(step.get("id")))
    return kept


def _reseed(store: Any, data: cloud_port.CloudData, seeds: Mapping[str, Any]) -> set[str]:
    mix = data.current_mix()
    in_mix = {song.song_id: song for song in (mix.songs if mix is not None else ())}
    done = set()
    for name, entry in seeds.items():
        ids = [one for one in (entry or {}).get("ids") or [] if isinstance(one, int)]
        if entry.get("type") == cloud_ops.Tracks.name:
            items = tuple(data.tracks_by_id(ids))
        elif entry.get("type") == cloud_ops.MixSongs.name:
            items = tuple(in_mix[one] for one in ids if one in in_mix)
        else:
            continue
        store.set(RERUN_SESSION, {
            "id": name, "operation": "seed", "kind": "collection", "type": entry["type"],
            "data": items, "items": items, "count": len(items), "notices": (),
            "storedAt": time.time() * 1000})
        done.add(name)
    return done


def rerun(engine: Any, workspace_id: str, user_id: str, plan_id: str, step_id: str,
          filters: list[Mapping[str, Any]], *, measured: Any = None, tags: bool = False,
          trace: bool = False) -> dict[str, Any]:
    """Run a kept plan's read steps again with one step's filters changed (module notes)."""
    started = time.perf_counter()
    with transaction(engine, workspace_id) as conn:
        row = conn.execute(sa.select(kept_plans).where(
            kept_plans.c.workspace_id == workspace_id, kept_plans.c.id == plan_id)).first()
        if row is None:
            raise RerunRefused(404, "not_found", "That plan isn't kept any more.")
        try:
            cloud_store.conversation_row(conn, workspace_id, user_id, row.conversation_id)
        except cloud_store.NotFound as missing:
            raise RerunRefused(404, "not_found", "That plan isn't kept any more.") from missing
    steps = list(row.steps or [])
    target = next((step for step in steps if step.get("id") == step_id), None)
    if target is None:
        raise RerunRefused(404, "not_found", "That step isn't in the plan.")
    if not editable(str(target.get("op"))):
        raise RerunRefused(422, "not_editable", "Only a search or a filter can be changed here.")
    changed = {**target, "input": edited_input(target, filters)}
    from selecta.lucy.cloud_tools import CloudCtx

    data = cloud_port.CloudData(
        CloudCtx(engine=engine, workspace_id=workspace_id, user_id=user_id,
                 conversation_id=row.conversation_id, turn_id=row.turn_id,
                 proposals_on=False), measured=measured, tags=tags)
    store = create_memory_store()
    cloud_ops.seed(store, RERUN_SESSION, data)
    available = {cloud_ops.SEEDED_MIX} | _reseed(store, data, row.seeds or {})
    record_steps = read_only(steps, available)
    if step_id not in {str(step.get("id")) for step in record_steps}:
        raise RerunRefused(422, "not_editable", "That step can't run again on its own.")
    plans = create_memory_plan_store()
    plans.set(RERUN_SESSION, {"steps": record_steps, "outcome": dict(row.outcome or {}),
                              "storedAt": time.time() * 1000})
    runtime = cloud_ops.bundle().runtime(store=store, plans=plans, limits={
        "maxParallel": 1, "maxSteps": 30, "stepTimeoutMs": 5_000, "planTimeoutMs": 10_000})
    ctx = RerunCtx(data)
    result = asyncio.run(runtime.execute({"rerun": step_id, "steps": [changed]}, {
        "ctx": ctx, "session": {"id": RERUN_SESSION}, "allowWrites": False}))
    if result.get("issues"):
        raise RerunRefused(422, "invalid_filters", _issue_words(result["issues"]))
    from selecta.lucy.core import cards

    for step in result["steps"]:
        if step["id"] not in ctx.finished_steps:
            # WeftAI's after hook fires only for a step that succeeded
            payload = cards.card_payload(ctx.bundle, None, step, ctx.attempt)
            ctx.emit(f"step.{payload['status']}", payload, step=step["id"])
    with transaction(engine, workspace_id) as conn:
        conn.execute(kept_plans.update().where(
            kept_plans.c.workspace_id == workspace_id, kept_plans.c.id == plan_id).values(
            steps=[changed if step.get("id") == step_id else step for step in steps]))
    if trace:
        from selecta.lucy import cloud_trace

        cloud_trace.write(engine, workspace_id, turn_id=row.turn_id, trace=result["trace"],
                          known_ops=[op.name for op in cloud_ops.bundle().operations],
                          kind="rerun", plan_id=plan_id)
    ran = (result.get("rerun") or {}).get("ran") or [step["id"] for step in result["steps"]]
    return {"plan": plan_id, "step": step_id, "ok": bool(result["ok"]),
            "cards": {step: ctx.cards[step] for step in ran if step in ctx.cards},
            "ran": ran, "ms": round((time.perf_counter() - started) * 1000, 1)}


def _issue_words(issues: list[Mapping[str, Any]]) -> str:
    first = issues[0] if issues else {}
    words = str(first.get("message") or "Those filters can't be used.")
    return words[:300]


__all__ = ["FLAG", "FIELD_NAMES", "RerunRefused", "TurnPlans", "editable", "edited_input",
           "names_read", "read_only", "rerun"]
