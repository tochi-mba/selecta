"""One Lucy turn in browser-first Cloud (ADR-0476), from admission to the last event.

`admit` asks the AI gateway (`selecta.ai.gateway.plan_turn`) before anything else: it takes the
account's run slot, routes the turn down never up, counts it against the month's allowance and
checks the dollar ceilings. A refusal (the slot is busy, Lucy is paused) is answered at once and
nothing is counted. `Runner` then runs the turn on its own thread: with a model, a bounded loop
of model calls and tool calls under the plan's ceilings (cycles, seconds, output tokens, the
turn's cost cap); without one (allowance used, ceiling reached, no model reachable) the built-in
answer, which says plainly why and still searches the library. Either way `finish_turn` settles
the run with the real tokens, and a failed or stopped turn is given back.

Everything the page sees is an event in the conversation's log, in the local page's shapes:
`run.state`, `message.started`, batched `message.delta`, `message.completed`, a card per tool
call, `run.usage`, `run.limit`, `error`.

The turn is in three files: this one admits it, runs it on its own thread and settles it;
`cloud_turns` is the model's loop; `cloud_words` is what Lucy says and notes around it.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.engine import Engine

from selecta import flags
from selecta.ai import gateway, registry, usage_units
from selecta.ai.registry import Provider, Tier
from selecta.ai.runs import Outcome
from selecta.ai.usage_mode import Rules
from selecta.billing import plans, stripe_sync
from selecta.lucy import (
    cloud_actions,
    cloud_health,
    cloud_jobs,
    cloud_limits,
    cloud_prompt,
    cloud_route,
    cloud_store,
    cloud_tools,
    cloud_weft,
)
from selecta.lucy.cloud_turns import (
    HISTORY_CHARS,
    HISTORY_MESSAGES,
    Attempts,
    Stopped,
    _model_history,
    _model_loop,
    _model_turns,
    _one_model,
    _step_down_plans,
)
from selecta.lucy.cloud_words import (
    ASKED_HOURS,
    ASKED_MINUTES,
    BUSY_WORDS,
    CUT_OFF,
    DEEP_PLAN_MINUTES,
    DOWN_WORDS,
    LAST_ROUND,
    LONG_EVENT,
    NOTE_CHARS,
    PLANNING,
    QUESTION,
    QUICK_WORDS,
    TURN_CAP_WORDS,
    _count_of,
    _error_of,
    _lighter_notice,
    _note,
    _plan_change,
    _reset_words,
    _resets_words,
    _right_now,
    _songs_in,
    _tell,
    asked_minutes,
    builtin_words,
    follow_ups,
    request_class,
    tier_words,
)
from selecta.lucy.page_context import PageContext
from selecta.lucy.providers import (
    AnthropicProvider,
    OpenAICompatibleProvider,
    ProviderError,
)
from selecta.persistence import db_now, new_id, transaction
from selecta.work import outbox

STOP_CHECK_SECONDS = 1.0
FLUSH_CHARS = 80
FLUSH_SECONDS = 0.15
ProviderFactory = Callable[[gateway.ProviderSettings, gateway.TurnPlan], Any]


def tier_of(conn, workspace_id: str) -> Tier:
    entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
    plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    try:
        return Tier(plan.id)
    except ValueError:
        return Tier.FREE


_SEEDED: set[int] = set()


def _seed_once(conn) -> None:
    """The model registry's starting deployments and routing, once per database per process:
    without them every turn would go to the built-in planner. Safe on every start."""
    key = id(conn.engine)
    if key in _SEEDED:
        return
    registry.seed_defaults(conn)
    _SEEDED.add(key)


def admit(
    conn, workspace_id: str, conversation_id: str, text: str, *, timezone: str | None,
    tier: Tier | None = None, rules: Rules | None = None, proposals_on: bool | None = None,
    page: PageContext | None = None,
) -> gateway.TurnPlan:
    """Plan the turn inside the caller's workspace transaction. Raises `gateway.TurnRefused`.

    Which path the turn takes is decided here, once, and pinned on the run: with
    `lucy.cloud_plans` on for the account, the tool schema version is the hash of the one plan
    tool's text (`cloud_weft.versions`), else the plain tools' version. `run_turn` reads the
    path from that pin. `proposals_on` is the person's own setting, which decides the tool's
    operations; left out, it is read for the conversation's owner. `page` is what the page
    said it shows: routing reads only its surface, for the page's own operations
    (`cloud_route`), and the request class the routing map serves (`lucy.hybrid_routing`)."""
    _seed_once(conn)
    route, asked = cloud_route.route(conn, workspace_id, rules, text, page)
    prompt_version, tool_version = cloud_prompt.PROMPT_VERSION, cloud_tools.TOOL_SCHEMA_VERSION
    if cloud_weft.plans_on(conn, workspace_id, rules):
        jobs = cloud_jobs.jobs_on(conn, workspace_id, rules)
        prompt_version, tool_version = cloud_weft.versions(
            conn, workspace_id, conversation_id, proposals_on, slice=route.slice, jobs=jobs,
            memory=jobs and cloud_jobs.memory_on(conn, workspace_id, rules),
            actions=cloud_actions.on_for(conn, workspace_id, rules),
            account=cloud_actions.account_on(conn, workspace_id, rules))
    return gateway.plan_turn(
        conn, workspace_id=workspace_id, tier=tier or tier_of(conn, workspace_id),
        request_class=asked, prompt_version=prompt_version,
        tool_schema_version=tool_version, conversation_id=conversation_id,
        timezone=timezone or "UTC", rules=rules,
    )


CALL_SECONDS = 25.0
"""One model call's own limit, so a stalled request is retried once well inside the turn's
limit (Free's is 60 s) instead of using all of it."""


def default_provider(settings: gateway.ProviderSettings, plan: gateway.TurnPlan) -> Any:
    if settings.provider["kind"] == Provider.OPENAI.value:
        return OpenAICompatibleProvider(**settings.provider_args())
    provider = AnthropicProvider(**settings.provider_args())
    provider.client = provider.client.with_options(timeout=CALL_SECONDS, max_retries=1)
    return provider


@dataclass
class Job:
    engine: Engine
    workspace_id: str
    user_id: str
    conversation_id: str
    turn_id: str
    text: str
    plan: gateway.TurnPlan
    timezone: str | None
    proposals_on: bool = True
    rules: Rules | None = None
    """The flag rules, so the facts Lucy is told are decided as the account's pages are."""
    provider_factory: ProviderFactory = default_provider
    device_id: str | None = None
    page: PageContext | None = None
    """What the page said the person is looking at: unchecked until `cloud_seeds` checks it."""
    selection: dict[str, Any] | None = None
    """A song or a transition picked in the proposal `expected_revision` (the page's word)."""
    expected_revision: str | None = None
    """The proposal revision on screen, already checked to be this conversation's own."""
    stop: threading.Event = field(default_factory=threading.Event)
    result: dict[str, Any] = field(default_factory=dict)
    capped: bool = False
    """This message reached the most work one message may do (the per-turn cap)."""


class Runner:
    """Runs turns on their own threads; the API never waits on a model."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}
        self.threads: list[threading.Thread] = []

    def start(self, job: Job) -> None:
        with self.lock:
            self.jobs[job.conversation_id] = job
        thread = threading.Thread(target=flags.carry(self._run), args=(job,), daemon=True,
                                  name=f"lucy-cloud-{job.turn_id}")
        self.threads = [t for t in self.threads if t.is_alive()] + [thread]
        thread.start()

    def _run(self, job: Job) -> None:
        try:
            asyncio.run(run_turn(job))
        finally:
            with self.lock:
                if self.jobs.get(job.conversation_id) is job:
                    del self.jobs[job.conversation_id]

    def alive_turns(self) -> set[str]:
        with self.lock:
            return {job.turn_id for job in self.jobs.values()}

    def stop(self, conversation_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(conversation_id)
        if job is None:
            return False
        job.stop.set()
        return True

    def wait(self, timeout: float = 60.0) -> None:
        deadline = time.monotonic() + timeout
        for thread in list(self.threads):
            thread.join(max(0.0, deadline - time.monotonic()))


class Events:
    """Writes one turn's events, each in its own short transaction, so every device can read
    them while the turn is still going. A conversation deleted meanwhile (from any device)
    takes no more events: nothing a running turn writes can bring it back."""

    def __init__(self, job: Job, run: str) -> None:
        self.job, self.run = job, run
        self.gone = False

    def emit(self, kind: str, payload: dict, *, plan: str | None = None,
             step: str | None = None) -> None:
        job = self.job
        if self.gone:
            return
        with transaction(job.engine, job.workspace_id) as conn:
            if not cloud_store.exists(conn, job.workspace_id, job.conversation_id):
                self.gone = True
                job.stop.set()
                return
            cloud_store.append_event(conn, job.workspace_id, job.conversation_id, kind, payload,
                                     turn=job.turn_id, run=self.run, plan=plan, step=step)

    def state(self, state: str, cycles: int = 0, steps: int = 0, error: str | None = None):
        payload: dict[str, Any] = {"state": state, "cycles": cycles, "steps": steps}
        if error:
            payload["error"] = error
        self.emit("run.state", payload)



class Writer:
    """The reply's text as it arrives, batched so a reply is a handful of rows, not hundreds."""

    def __init__(self, events: Events, message: str, stopped: Callable[[], bool]) -> None:
        self.events, self.message, self.stopped = events, message, stopped
        self.content, self.buffer = "", ""
        self.flushed_at = time.monotonic()

    async def write(self, text: str) -> None:
        if self.stopped():
            raise Stopped()
        if not text:
            return
        self.buffer += text
        if len(self.buffer) >= FLUSH_CHARS or time.monotonic() - self.flushed_at >= FLUSH_SECONDS:
            self.flush()
        await asyncio.sleep(0)

    def flush(self) -> None:
        if not self.buffer:
            return
        self.events.emit("message.delta", {"message": self.message, "text": self.buffer})
        self.content += self.buffer
        self.buffer = ""
        self.flushed_at = time.monotonic()

    def text(self) -> str:
        return self.content + self.buffer

    async def paragraph(self, words: str) -> None:
        """Words of the host's as a paragraph of their own: after a blank line when the reply
        has text, with nothing before them when it has none (a reply never opens with blank
        lines)."""
        await self.write(("\n\n" if self.text().strip() else "") + words)


async def run_turn(job: Job) -> None:
    plan = job.plan
    events = Events(job, plan.run_id)
    with transaction(job.engine, job.workspace_id) as conn:
        message = cloud_store.add_assistant_message(
            conn, job.workspace_id, job.conversation_id, job.turn_id, plan.run_id
        )
        cloud_store.set_turn(conn, job.workspace_id, job.turn_id, status="running",
                             run_id=plan.run_id)
    events.emit("message.started", {"message": message["id"], "role": "assistant",
                                    "seq": message["seq"]})
    changed = _plan_change(job)
    if changed:
        events.emit("run.limit", {"limit": "plan", "text": changed})
    limit_note = plan.limited if plan.limited in {"session", "week"} else None
    if plan.limited == "spend" and plan.enforced and plan.is_builtin:
        limit_note = "backstop"
    if plan.limited == "lighter" and (notice := _lighter_notice(job)):
        events.emit("run.limit", {"limit": "lighter", "text": notice})
        limit_note = "lighter"
    ctx = cloud_tools.CloudCtx(job.engine, job.workspace_id, job.user_id, job.conversation_id,
                               job.turn_id, proposals_on=job.proposals_on)

    checked = {"at": 0.0}

    def stopped() -> bool:
        """Stop pressed on any device: this process hears it at once; another server
        running the turn reads the turn's `stopping` mark within a second."""
        if job.stop.is_set():
            return True
        now = time.monotonic()
        if now - checked["at"] >= STOP_CHECK_SECONDS:
            checked["at"] = now
            with transaction(job.engine, job.workspace_id) as conn:
                row = cloud_store.turn_row(conn, job.workspace_id, job.turn_id)
            if row is None or row.status == "stopping":
                job.stop.set()
        return job.stop.is_set()

    writer = Writer(events, message["id"], stopped)
    # one attempt's tokens: a step down the model chain starts the count again
    usage = {"tokens_in": 0, "tokens_out": 0, "cache_read": 0, "cache_write": 0}
    attempts = Attempts(plan)
    notes: list[str] = []
    outcome, error_code, final, error = Outcome.COMPLETED, None, "completed", None
    cycles = steps = 0
    weft: cloud_weft.PlanTurn | None = None
    try:
        events.state("interpreting")
        if cloud_weft.pinned(plan):
            # admitted on the plan path (`lucy.cloud_plans`): one data port, runtime and
            # result store for this turn, shared by every model of the step-down chain
            weft = cloud_weft.start(job, ctx, events, stopped, notes)
        if plan.is_builtin:
            events.state("streaming")
            if weft is not None:
                await weft.builtin(writer)
                steps = weft.steps_run
            else:
                await writer.write(builtin_words(job, ctx))
        else:
            cycles, steps = await _model_loop(job, ctx, events, writer, usage, notes, attempts,
                                              weft)
            if not writer.text().strip():
                # never a blank bubble
                await writer.write("I don't have an answer for that. Could you say it another "
                                   "way?")
    except Stopped:
        outcome, final, error_code = Outcome.CANCELLED, "cancelled", "stopped"
        done = ("I had already proposed a change, which is in the Your mix pane; nothing was "
                "saved." if ctx.proposed else "Nothing was changed.")
        await _say(writer, f"(Stopped. {done})")
    except gateway.GatewayError as problem:
        outcome, final, error_code, error = Outcome.FAILED, "failed", problem.code, problem.message
        cloud_health.log.warning(
            "lucy gateway failure conversation=%s turn=%s tier=%s deployment=%s code=%s",
            job.conversation_id, job.turn_id, plan.tier.value, plan.deployment.id, problem.code)
        if problem.code == "secret_missing":
            cloud_health.raise_once(
                job.engine, f"Lucy can't reach Anthropic: no API key is set for "
                f"{plan.deployment.id}. Fix: set {plan.deployment.secret_ref}.",
                {"deployment": plan.deployment.id, "tier": plan.tier.value})
        events.emit("error", {"code": problem.code, "message": "Lucy couldn't start.",
                              "recoverable": True})
        await _say(writer, "Lucy couldn't start this one. Your mixes and music are safe; "
                           "try again in a moment.")
    except ProviderError as problem:
        said = bool(writer.text())
        outcome = Outcome.INCOMPLETE if said else Outcome.FAILED
        final, error_code, error = "failed", problem.code, str(problem)
        words = BUSY_WORDS if problem.recoverable else DOWN_WORDS
        events.emit("error", {"code": problem.code, "message": words,
                              "recoverable": problem.recoverable})
        await _say(writer, words)
    except TimeoutError:
        outcome, final, error_code = Outcome.INCOMPLETE, "interrupted", "timeout"
        await _say(writer, "(I ran out of time for this message. Say \"continue\" to go on.)")
    except Exception:  # noqa: BLE001 - a turn must always end truthfully and give its slot back
        cloud_health.log.exception("lucy turn failed conversation=%s turn=%s",
                                   job.conversation_id, job.turn_id)
        outcome, final, error_code = Outcome.FAILED, "failed", "internal"
        events.emit("error", {"code": "internal", "message": "Something went wrong inside "
                              "Lucy.", "recoverable": True})
        await _say(writer, "Something went wrong inside Lucy. Your mixes and music are safe; "
                           "try again.")
    finally:
        writer.flush()
        status = {"completed": "complete", "cancelled": "cancelled",
                  "interrupted": "interrupted"}.get(final, "failed")
        revision = ctx.proposed[-1] if ctx.proposed else None
        followups = [] if final != "completed" else (
            follow_ups(ctx, notes) if weft is None else weft.follow_ups())
        meta: dict[str, Any] = {"note": " | ".join(notes)[-NOTE_CHARS:]} if notes else {}
        if followups:
            meta["followups"] = followups
        if weft is not None:
            # named results that hold songs, kept for the next turn of this conversation
            kept = weft.remembered()
            if kept:
                meta[cloud_weft.KEPT_KEY] = kept
            weft.close()
        with transaction(job.engine, job.workspace_id) as conn:
            if job.capped and plan.enforced and not limit_note:
                limit_note = "turn"
            if limit_note in {"backstop", "turn"}:
                month = cloud_limits.month_line(plan.month, job.timezone, db_now(conn))
                meta["limit"] = cloud_limits.signal(limit_note, {"month": month},
                                                    plan_id=plan.tier.value)
            elif limit_note:
                # what the page needs to offer the next step under these words (ADR-0483)
                meter = usage_units.read_model(conn, job.workspace_id, now=db_now(conn))
                off = cloud_limits.switched_off(conn, job.workspace_id, now=db_now(conn))
                meta["limit"] = cloud_limits.signal(
                    "off" if off else limit_note, meter, plan_id=plan.tier.value,
                    extra_available=plan.extra_offered)
            cloud_store.finish_message(
                conn, job.workspace_id, message["id"], writer.content, status, revision, meta,
            )
            cloud_store.set_turn(conn, job.workspace_id, job.turn_id, status=final)
            # every device's Lucy settings card reads its turns again (ADR-0476 item 31)
            outbox.emit(conn, "lucy.turns", job.workspace_id, {"run": plan.run_id},
                        db_now(conn))
            summary = gateway.finish_turn(
                conn, plan, outcome=outcome, tokens_in=usage["tokens_in"],
                tokens_out=usage["tokens_out"], cache_read_tokens=usage["cache_read"],
                cache_write_tokens=usage["cache_write"], error_code=error_code,
                answered_by=attempts.plan.deployment, earlier_cost_usd=attempts.earlier_usd,
            )
        events.emit("message.completed", {"message": message["id"], "status": status,
                                          "content": writer.content,
                                          "meta": {"followups": followups, **(
                                              {"limit": meta["limit"]} if "limit" in meta
                                              else {})}})
        events.state(final, cycles, steps, error)
        with transaction(job.engine, job.workspace_id) as conn:
            cloud_store.prune_deltas(conn, job.workspace_id, job.conversation_id, plan.run_id)
        job.result.update(
            outcome=outcome.value, text=writer.content, cost_usd=summary.cost_usd, **usage,
            proposals=list(ctx.proposed), tools=list(notes), cycles=cycles,
            deployment=plan.deployment.id, model=plan.deployment.model_id,
            limited=plan.limited, answered_deployment=summary.answered_deployment_id,
            account_cost_usd=summary.account_cost_usd,
        )


async def _say(writer: Writer, words: str) -> None:
    writer.stopped = lambda: False
    await writer.write(("\n\n" if writer.text() else "") + words)


RUNNER = Runner()

__all__ = [
    "ASKED_HOURS", "ASKED_MINUTES", "BUSY_WORDS", "CUT_OFF", "DEEP_PLAN_MINUTES", "DOWN_WORDS",
    "HISTORY_CHARS", "HISTORY_MESSAGES", "LAST_ROUND", "LONG_EVENT", "NOTE_CHARS", "PLANNING",
    "QUESTION", "QUICK_WORDS", "RUNNER", "TURN_CAP_WORDS", "Attempts", "Events", "Job",
    "Runner", "Stopped", "Writer", "_count_of", "_error_of", "_lighter_notice",
    "_model_history", "_model_loop", "_model_turns", "_note", "_one_model", "_plan_change",
    "_reset_words", "_resets_words", "_right_now", "_songs_in", "_step_down_plans", "_tell",
    "admit", "asked_minutes", "builtin_words", "default_provider", "follow_ups", "new_id",
    "request_class", "run_turn", "tier_of", "tier_words",
]
