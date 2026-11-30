"""Zero-PII staff traces of Cloud Lucy's plans (ADR-0490 LR-0490-09, flag `lucy.staff_trace`).

Staff can see, for one turn, the plan the model wrote, each step's result and what the turn
cost, and nothing a person wrote. A trace starts from `weftai.build_trace`, which already holds
no item data, and `scrub` takes out the rest:

- step ids are the model's own words (a model may name a step after an artist), so each step
  is `s1`, `s2` ... in plan order, and references and dependencies follow;
- a reference keeps its kind: a step (`s2`), a name the page seeded (`$mix`, `$playing` ...),
  or `$kept` for a name an earlier answer kept; an index (`[2]`) and the count stay;
- every string a step was given is `<text>` unless it is a field or option name of the bundle
  (`title`, `bpm`, `gte`, `lift` ...), so a search for a song, a mix name or a summary never
  appears; numbers and true or false stay;
- notices are counted, an error and a skip reason are only flagged, a note is dropped, and an
  issue keeps only its code.

Writing a trace never fails a turn: a trace that cannot be written is logged and dropped.
Traces are kept for `KEEP_DAYS`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

import sqlalchemy as sa
from weftai import FILTER_OPS

from selecta.lucy.cloud_plan_schema import lucy_cloud_traces as traces
from selecta.persistence import db_now, new_id, transaction

log = logging.getLogger("selecta.lucy.cloud")

FLAG = "lucy.staff_trace"
KEEP_DAYS = 30
TEXT = "<text>"
SEEDS = frozenset({"mix", "playing", "nextSeam", "selected", "selectedSeam", "requests",
                   "taste"})
"""Names a turn is seeded with (`cloud_ops.SEEDED_MIX`, `cloud_seeds.NAMES`): product names."""
_REF = re.compile(r"^\$([A-Za-z_][A-Za-z0-9_]*)((?:\[[0-9]+\])*)$")
WORDS = frozenset({
    "title", "artist", "album", "minutes", "never_play", "where", "bpm", "key", "position",
    "song_id", "votes", "status", "name", "songs", "current", "device", "cloud", "waiting",
    "accepted", "lift", "hold", "calm", "not_music", "nowhere", "asc", "desc", "field",
    "fields", "search", *FILTER_OPS,
})
"""Strings a trace keeps: the bundle's own field and option names, never a person's words."""


def _ref(raw: str, steps: Mapping[str, str]) -> str:
    found = _REF.match(raw)
    if not found:
        return TEXT
    name, index = found.group(1), found.group(2)
    if name in steps:
        return steps[name] + index
    return ("$" + name if name in SEEDS else "$kept") + index


def _shape(value: Any, steps: Mapping[str, str]) -> Any:
    """A step's input with every person's word taken out (module notes)."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float):
        return value
    if isinstance(value, str):
        if value.startswith("$"):
            return _ref(value, steps)
        return value if value in WORDS else TEXT
    if isinstance(value, Mapping):
        if "ref" in value and isinstance(value.get("ref"), str):
            count = value.get("count")
            return {"ref": _ref(value["ref"], steps),
                    "count": count if isinstance(count, int) else None}
        return {(key if key in WORDS or key.isidentifier() and len(key) <= 24 else TEXT):
                _shape(item, steps) for key, item in value.items() if isinstance(key, str)}
    if isinstance(value, Iterable):
        return [_shape(item, steps) for item in list(value)[:50]]
    return TEXT


def scrub(trace: Mapping[str, Any], known_ops: Iterable[str]) -> dict[str, Any]:
    """`weftai.build_trace`'s record with nothing a person wrote in it (module notes)."""
    known = set(known_ops)
    raw_steps = list(trace.get("steps") or [])
    order = {str(step.get("id")): f"s{at}" for at, step in enumerate(raw_steps, 1)}
    first = min((int(step.get("startedAt") or 0) for step in raw_steps), default=0)
    steps = []
    for step in raw_steps:
        output = step.get("output") or None
        steps.append({
            "id": order[str(step.get("id"))],
            "operation": step.get("operation") if step.get("operation") in known else "unknown",
            "status": step.get("status"),
            "dependencies": [order.get(str(one), "?") for one in step.get("dependencies") or []],
            "input": _shape(step.get("input"), order),
            "output": None if not output else {
                "kind": output.get("kind"), "type": output.get("type"),
                "count": output.get("count")},
            "notices": len(step.get("notices") or []),
            "error": bool(step.get("error")),
            "skipped": bool(step.get("skippedBecause")),
            "reused": bool(step.get("reused")),
            "started_ms": max(0, int(step.get("startedAt") or 0) - first),
            "duration_ms": int(step.get("durationMs") or 0),
        })
    issues = [{"code": str(issue.get("code") or "unknown")[:64]}
              for issue in (trace.get("issues") or []) if isinstance(issue, Mapping)]
    return {"ok": bool(trace.get("ok")), "duration_ms": int(trace.get("durationMs") or 0),
            "steps": steps, "issues": issues}


def write(engine: Any, workspace_id: str, *, turn_id: str, trace: Mapping[str, Any],
          known_ops: Iterable[str], kind: str = "plan", run_id: str | None = None,
          plan_id: str | None = None, deployment: str | None = None, tier: str | None = None,
          request_class: str | None = None, slice: str = "", tokens_in: int = 0,
          tokens_out: int = 0, cost_usd: float = 0.0) -> None:
    """Keep one plan's scrubbed trace. Never raises: a trace is for staff, not for the turn."""
    try:
        clean = scrub(trace, known_ops)
        with transaction(engine, workspace_id) as conn:
            now = db_now(conn)
            conn.execute(traces.insert().values(
                workspace_id=workspace_id, id=new_id(), turn_id=turn_id, run_id=run_id,
                plan_id=plan_id, kind=kind, deployment=(deployment or None) and deployment[:64],
                tier=(tier or None) and tier[:16],
                request_class=(request_class or None) and request_class[:24],
                slice=(slice or "")[:24], ok=clean["ok"], duration_ms=clean["duration_ms"],
                tokens_in=max(0, int(tokens_in)), tokens_out=max(0, int(tokens_out)),
                cost_usd=max(0.0, float(cost_usd)), steps=clean["steps"],
                issues=clean["issues"], created_at=now))
            conn.execute(traces.delete().where(
                traces.c.workspace_id == workspace_id,
                traces.c.created_at < now - KEEP_DAYS * 86_400))
    except Exception:  # noqa: BLE001 - a turn never fails on its staff trace
        log.exception("Cloud Lucy: a staff trace could not be kept")


def for_turn(conn: Any, turn_id: str) -> list[dict[str, Any]]:
    """Every trace of one turn, oldest first, for the staff console (`cloud_jobs_routes`)."""
    rows = conn.execute(
        sa.select(traces).where(traces.c.turn_id == turn_id)
        .order_by(traces.c.created_at, traces.c.id).limit(40)
    ).mappings().all()
    return [{
        "plan": index, "kind": row["kind"], "run_id": row["run_id"],
        "deployment": row["deployment"], "tier": row["tier"],
        "request_class": row["request_class"], "slice": row["slice"], "ok": row["ok"],
        "duration_ms": row["duration_ms"], "tokens_in": row["tokens_in"],
        "tokens_out": row["tokens_out"], "cost_usd": round(float(row["cost_usd"]), 6),
        "steps": row["steps"], "issues": row["issues"], "created_at": row["created_at"],
    } for index, row in enumerate(rows, 1)]


__all__ = ["FLAG", "KEEP_DAYS", "SEEDS", "TEXT", "WORDS", "for_turn", "scrub", "write"]
