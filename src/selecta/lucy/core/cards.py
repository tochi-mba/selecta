"""Activity cards: what a step's card says, and the runtime hooks that emit it.

A card shows what really ran, so its state comes from the runtime's own hooks and results, never
from what a model says happened. The payload has the same shape local Lucy has always emitted
(`selecta.lucy.tools.card_payload`); the title and the family come from the bundle, and the
`visual` part comes from the bundle's own callback when it has one.

The hooks never raise. WeftAI calls `afterStep` after the operation has run and its result is
stored, and treats an exception from the hook as the step failing
(`weftai/executor/runtime.py`, `_run_step`). A model that reads "failed" for a write that in
fact happened will try the write again. So a hook that cannot emit logs the problem and returns;
the step keeps its real result, and the host emits the final card after the plan returns for any
step the hook could not report (see `TurnCtx.finished_steps`).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from selecta.lucy import policy

if TYPE_CHECKING:
    from selecta.lucy.core.bundle import Bundle

log = logging.getLogger("selecta.lucy.core")

PREVIEW = 30
"""How many items of a previewed result the model is shown; a card says the same number."""


def status_of(result: dict) -> str:
    """A WeftAI step result as a card status: completed, waiting, failed, skipped or cancelled.

    A write waiting for the person's approval (ADR-0016) has not happened and has not failed:
    its card says it is waiting for them."""
    if result["status"] == "ok":
        return "completed"
    if result["status"] == "waiting":
        return "waiting"
    if result["status"] == "skipped":
        reason = (result.get("skippedBecause") or "").casefold()
        return "cancelled" if "cancel" in reason or "abort" in reason else "skipped"
    return "failed"


def _visual(bundle: Bundle, operation: str, step: Any, result: dict) -> dict:
    """The card's mini view, from the bundle's callback. No callback, or one that fails: none."""
    if bundle.visual is None:
        return {}
    try:
        drawn = bundle.visual(operation, getattr(step, "input", None), result)
    except Exception:
        log.exception("Lucy %s: the card visual for %s failed", bundle.name, operation)
        return {}
    return drawn if isinstance(drawn, dict) else {}


def started_payload(bundle: Bundle, operation: str, attempt: int = 1,
                    note: str | None = None) -> dict:
    """The card for a step that has just started running."""
    return {
        "op": operation, "family": bundle.family_of(operation),
        "title": bundle.title_of(operation), "status": "running", "attempt": attempt,
        "note": note, "notices": [], "visual": {}, "progress": None,
    }


def card_payload(bundle: Bundle, step: Any, result: dict, attempt: int = 1) -> dict:
    """The card for a step that has ended, from the runtime's own result for it.

    `step` is the validated step when a hook calls this, and may be None when the host reports a
    step after the plan returned; it is only used to hand the step's input to the visual."""
    operation = result["operation"]
    count = result.get("count")
    shown = count if result.get("present") == "full" or count is None else min(count, PREVIEW)
    asked = result.get("approval")
    extra = {"approval": asked["id"]} if isinstance(asked, dict) and asked.get("id") else {}
    return {
        **extra,
        "op": operation,
        "family": bundle.family_of(operation),
        "title": bundle.title_of(operation),
        "status": status_of(result),
        "attempt": attempt,
        "count": count,
        "returned": shown,
        "capped": count is not None and shown is not None and shown < count,
        "notices": [policy.clean_text(n, 300) for n in result.get("notices") or ()],
        "error": policy.clean_text(result.get("error"), 400) if result.get("error") else None,
        "skipped_because": result.get("skippedBecause"),
        "duration_ms": result.get("durationMs"),
        "note": result.get("note"),
        "progress": None,
        "visual": _visual(bundle, operation, step, result),
    }


def hooks(bundle: Bundle) -> dict:
    """The `beforeStep`, `afterStep` and `onStepWaiting` hooks for a runtime of this bundle.

    Before: count the step and emit `step.started`. After: emit `step.<status>` with the card,
    then mark the step finished. Waiting: emit `step.waiting` for a write that waits for the
    person (its card carries the approval id), then mark it finished. None ever raises (see the
    module note)."""

    async def before(args: dict) -> None:
        try:
            ctx = args["ctx"]
            step = args["step"]
            ctx.steps_run += 1
            name = step.operation.name
            ctx.emit("step.started", started_payload(bundle, name, ctx.attempt, step.note),
                     step=step.id)
        except Exception:
            log.exception("Lucy %s: could not report a step starting", bundle.name)

    async def after(args: dict) -> None:
        try:
            result = args.get("result")
            if result is None:
                return
            ctx = args["ctx"]
            step = args["step"]
            payload = card_payload(bundle, step, result, ctx.attempt)
            ctx.emit(f"step.{payload['status']}", payload, step=step.id)
            ctx.finished_steps.add(step.id)
        except Exception:
            log.exception("Lucy %s: could not report a step ending", bundle.name)

    async def waiting(args: dict) -> None:
        try:
            result = args.get("result")
            if result is None:
                return
            ctx = args["ctx"]
            step = args["step"]
            payload = card_payload(bundle, step, result, ctx.attempt)
            ctx.emit("step.waiting", payload, step=step.id)
            ctx.finished_steps.add(step.id)
        except Exception:
            log.exception("Lucy %s: could not report a step waiting", bundle.name)

    return {"beforeStep": before, "afterStep": after, "onStepWaiting": waiting}
