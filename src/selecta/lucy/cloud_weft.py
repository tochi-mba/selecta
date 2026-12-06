"""Cloud Lucy's plan path: one WeftAI tool in place of her six plain tools (ADR-0490).

With `lucy.cloud_plans` on for the account when a turn is admitted, the model is given one tool,
`selecta`, and writes a plan of steps over the Cloud bundle (`cloud_ops`). The flag is on by
default since 2026-11-29, for every plan, by the owner's decision. This module is the host side
of that:

- `plans_on` and `versions` are admission's: whether the account is on the plan path, and the
  prompt and tool versions to pin. The tool version is the hash of the exact tool text, so it
  also says which dialect and which operations the turn was admitted with.
- `start` makes one `PlanTurn` per TURN: one `CloudData` holding the turn's product facts
  (and its measured tempo and key when `lucy.cloud_measured` is on), one fresh runtime with its
  own result store, `$mix` seeded, and the results the conversation's last answer kept seeded
  again under their names. A step down the model chain reuses it; nothing is shared between turns or
  workspaces, and `close` clears the store.
- `PlanTurn.run_plan` checks and runs one plan and writes its cards; `PlanTurn.model_turns` is
  the loop of model calls for one model of the chain; `PlanTurn.builtin` is the answer with no
  model.
- Every card is written through `PlanTurn.emit`, which puts the person's words on it
  (`cloud_cards.for_person`): a step's result is written for the model, a card for a person.

Off, none of this runs: `cloud_agent` and `cloud_turns` take their old path unchanged, which is
the way back for one release (to-do T-20261129-91b0).
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection
from weftai.adapter.bind import format_invalid_plan
from weftai.plan.types import PlanSchema

from selecta import flags
from selecta.ai import gateway
from selecta.ai.registry import Tier
from selecta.ai.usage_mode import Rules
from selecta.billing import plans, stripe_sync
from selecta.flags import targeting
from selecta.flags.matching import Context
from selecta.flags.rules import RulesCache, user_preferences
from selecta.identity.schema import users, workspaces
from selecta.lucy import (
    cloud_actions,
    cloud_builtin,
    cloud_cansee,
    cloud_cards,
    cloud_facts,
    cloud_jobs,
    cloud_limits,
    cloud_ops,
    cloud_plans,
    cloud_port,
    cloud_prompt,
    cloud_seeds,
    cloud_settings,
    cloud_store,
    cloud_tools,
    cloud_trace,
    policy,
)
from selecta.lucy.cloud_schema import lucy_cloud_conversations
from selecta.lucy.cloud_turns import Round, Stopped, _model_history
from selecta.lucy.cloud_words import (
    CUT_OFF,
    LAST_ROUND,
    StepDone,
    _right_now,
    _tell,
    builtin_why,
    cap_words,
    plan_already_ran,
    plan_follow_ups,
    plan_host_words,
    plan_note,
)
from selecta.lucy.core import AbortController, BoundText, cards
from selecta.persistence import db_now, new_id, transaction

if TYPE_CHECKING:
    from selecta.lucy.cloud_agent import Events, Job, Writer

log = logging.getLogger("selecta.lucy.cloud")

FLAG = "lucy.cloud_plans"
TOOL_NAME = "selecta"
VERSION_PREFIX = "plans-"
"""A turn whose pinned tool schema version starts with this runs on the plan path."""

DIALECT_ENV = "SELECTA_LUCY_PLAN_DIALECT"
OPS_ENV = "SELECTA_LUCY_PLAN_OPS"
DIALECTS = ("loose", "anthropic")
"""The schema dialects a turn may be bound in; the first is the default (ADR-0490 decision 4)."""
OPS = ("trimmed", "minimal")
"""Which operations the model is shown; the first is the default. "minimal" is the whole
compact Cloud set; "trimmed" also hides the four in `TRIMMED_OUT`."""
TRIMMED_OUT = frozenset({"tracks.first", "tracks.details", "mixSongs.count", "mixSongs.details"})
"""Hidden by "trimmed": `pick` does what `first` does, a result's preview already shows what
`details` adds, and `$mix`'s own notice says how many songs the mix has."""

PLAN_STEPS = {Tier.FREE: 6, Tier.STANDARD: 8, Tier.PREMIUM: 10}
"""Steps one plan may hold, per plan tier. Today a round of the plain tools is one to three
calls; a whole request (search, narrow, pick, propose) is four or five steps."""
TURN_STEPS = {Tier.FREE: 12, Tier.STANDARD: 16, Tier.PREMIUM: 20}
"""Steps one message may run across all its plans: two full plans, the second being the fix
for the first. The model calls stay bounded by the plan's own cycles, seconds and cost cap."""
STEP_SECONDS = 10
"""One step's own limit. Steps work in memory; the one write has a 5 s statement timeout."""
POLL_SECONDS = 0.1
"""How often a running plan asks whether Stop was pressed (the answer itself is read from the
database at most once a second, `cloud_agent.STOP_CHECK_SECONDS`)."""

KEPT_NAMES = 8
"""Named results an answer keeps for the next turn, newest first."""
KEPT_SONGS = 200
"""Songs kept per name: as many as a mix can hold (`mix_contract.MAX_SONGS`)."""
KEPT_KEY = "results"
"""Where they are kept in the assistant message's `meta`. The page is never sent this key."""
KEPT_LOOK_BACK = 20
"""Messages read to find the last answer that kept results."""

STEP_ENDED = frozenset({"step.completed", "step.failed", "step.skipped", "step.cancelled"})


# Admission -------------------------------------------------------------------------------


def _owner_context(conn: Connection, workspace_id: str, now: float):
    owner = conn.execute(
        sa.select(users.c.id, users.c.created_at, users.c.deleted_at)
        .select_from(workspaces.join(users, workspaces.c.owner_user_id == users.c.id))
        .where(workspaces.c.id == workspace_id)
    ).first()
    if owner is None or owner.deleted_at is not None:
        return None, None
    entitlement = stripe_sync.effective_entitlement(conn, workspace_id, now)
    plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    context = Context(
        environment=os.environ.get("SELECTA_ENV", "production"),
        mode="cloud",
        workspace_id=workspace_id,
        user_id=owner.id,
        plan=plan.id,
        plan_version=plan.version,
        account_age_days=max(0.0, (now - float(owner.created_at)) / 86_400),
    )
    return context, plan


def flag_on(conn: Connection, workspace_id: str, rules: Rules | None, flag_id: str,
            now: float | None = None) -> bool:
    """Whether a flag is on for this workspace's turns. The build must have it on; with it off,
    nothing else is read. With flag rules, the workspace is then decided as its owner, as
    `usage_mode.granted` decides, so a rule can switch a plan tier on or off. With no rules,
    the build's answer stands. A flag this build does not have is off."""
    try:
        if not flags.effective()[flag_id].on:
            return False
    except KeyError:
        return False
    if rules is None:
        return True
    now = db_now(conn) if now is None else now
    context, plan = _owner_context(conn, workspace_id, now)
    if context is None:
        return False
    snapshot: Any = rules
    if isinstance(rules, RulesCache):
        rules.refresh_if_stale(conn)
        snapshot = rules.snapshot_for(conn)
    try:
        decision = targeting.decide(
            flag_id, context, build_states=flags.effective(), rules=snapshot,
            entitled=plan.flags, plan_gated=plans.plan_gated_flags(),
            user_prefs=user_preferences(conn, context.user_id), now=now,
        )
    except KeyError:
        return False
    return decision.on


def plans_on(conn: Connection, workspace_id: str, rules: Rules | None,
             now: float | None = None) -> bool:
    """Whether this workspace's turns run on the plan path: yes by default, and no where the
    build has it off (`SELECTA_FLAGS=-lucy.cloud_plans`) or a rule switches it off for the
    account. Either is the way back to the plain tools."""
    return flag_on(conn, workspace_id, rules, FLAG, now)


def _asked(env: str, known: tuple[str, ...]) -> str:
    asked = (os.environ.get(env) or "").strip().lower()
    return asked if asked in known else known[0]


@dataclass(frozen=True)
class Binding:
    """The one tool a turn is given: which operations, in which dialect, and its exact text."""

    dialect: str
    ops: str
    proposals_on: bool
    include: Callable[[Any], bool]
    text: BoundText
    slice: str = ""
    """The page slice the turn is offered beside the common operations (`cloud_jobs.slices`)."""
    jobs: bool = False
    """Whether the page jobs are offered (`lucy.page_jobs`, `cloud_jobs`)."""
    memory: bool = False
    """Whether the memory operations are offered (`cloud_memory_ops`)."""
    actions: bool = False
    """Whether Lucy's one-click actions are offered (`lucy.actions`, `cloud_actions`)."""
    account: bool = True
    """With the actions offered, whether those that need the account mix are too
    (`cloud_actions.ACCOUNT_KINDS`); always True with the actions off."""

    @property
    def version(self) -> str:
        """The tool schema version pinned at admission: the hash of the tool's text."""
        return f"{VERSION_PREFIX}{self.text.hash[:16]}"


def binding(*, proposals_on: bool, dialect: str | None = None, ops: str | None = None,
            slice: str = "", jobs: bool = False, memory: bool = False,
            actions: bool = False, account: bool = True) -> Binding:
    """The tool for these choices; left out, the dialect and the operation set come from the
    environment (`SELECTA_LUCY_PLAN_DIALECT`, `SELECTA_LUCY_PLAN_OPS`), else the defaults.
    `slice` adds a page's own operations (`cloud_jobs.slices`); "" offers the common ones only,
    the tool every turn had before page slices. `jobs` offers each page's jobs on its page and
    `memory` the memory operations on every page; with both off the tool is exactly the one
    before phase 5. `actions` offers the one-click actions (`cloud_actions`), only with
    proposals on; off, the tool is exactly the one before them. `account` False (no account
    mix) offers only the actions that leave the mix alone."""
    dialect = dialect if dialect in DIALECTS else _asked(DIALECT_ENV, DIALECTS)
    ops = ops if ops in OPS else _asked(OPS_ENV, OPS)
    slice = slice if slice in cloud_jobs.slices(jobs) else ""
    actions = actions and proposals_on
    account = account or not actions
    allowed, variant = cloud_ops.include_for(proposals_on=proposals_on)
    sliced = cloud_actions.include_for(
        cloud_jobs.include_for(allowed, slice=slice, jobs=jobs, memory=memory), actions=actions,
        account=account)

    def include(operation: Any) -> bool:
        if ops == "trimmed" and operation.name in TRIMMED_OUT:
            return False
        return sliced(operation)

    named = (f"{variant}-{ops}" + ("-jobs" if jobs else "") + ("-memory" if memory else "")
             + (f"-{slice}" if slice else "") + ("-actions" if actions else "")
             + ("" if account else "-own"))
    text = cloud_ops.bundle().bound(include=include, variant=named, dialect=dialect,
                                    name=TOOL_NAME)
    return Binding(dialect, ops, proposals_on, include, text, slice, jobs, memory, actions,
                   account)


def binding_for(version: str, proposals_on: bool) -> Binding:
    """The tool a turn was admitted with, found again from its pinned version, so the dialect
    and the operations decided at admission hold for the whole turn and down the step-down
    chain, whatever the environment says by then."""
    first = binding(proposals_on=proposals_on)
    if first.version == version:
        return first
    for actions, account in ((False, True), (True, True), (True, False)):
        for jobs in (False, True):
            for memory in (False, True):
                for slice in ("", *cloud_jobs.slices(jobs)):
                    for dialect in DIALECTS:
                        for ops in OPS:
                            other = binding(proposals_on=proposals_on, dialect=dialect,
                                            ops=ops, slice=slice, jobs=jobs, memory=memory,
                                            actions=actions, account=account)
                            if other.version == version:
                                return other
    log.warning("Cloud Lucy: no tool text matches the pinned version %s; using today's", version)
    return first


def pinned(plan: gateway.TurnPlan) -> bool:
    """Whether this turn was admitted on the plan path."""
    return (plan.tool_schema_version or "").startswith(VERSION_PREFIX)


def prompt_version(actions: bool = False, account: bool = True) -> str:
    """The prompt version pinned for a plan-path turn: its own with the actions offered, and
    its own again with only those that leave the mix alone (no account mix)."""
    if not actions:
        return cloud_prompt.PLAN_PROMPT_VERSION
    return (cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS if account
            else cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS_OWN)


def versions(conn: Connection, workspace_id: str, conversation_id: str | None,
             proposals_on: bool | None = None, slice: str = "", jobs: bool = False,
             memory: bool = False, actions: bool = False,
             account: bool = True) -> tuple[str, str]:
    """The prompt and tool schema versions to pin for a plan-path turn. `proposals_on` is the
    person's own choice; left out, it is read for the conversation's owner. `slice` is the
    page slice routing chose (`cloud_route`); `jobs` and `memory` say whether the page jobs and
    the memory operations are on for the account (`cloud_jobs`); `actions` whether
    `lucy.actions` is, which also needs the person's proposals and saving on; `account`
    whether the account mix is in use (`cloud_actions.account_on`)."""
    user = None
    if proposals_on is None or actions:
        user = None if conversation_id is None else conn.scalar(
            sa.select(lucy_cloud_conversations.c.user_id)
            .where(lucy_cloud_conversations.c.workspace_id == workspace_id)
            .where(lucy_cloud_conversations.c.id == conversation_id))
    phases = cloud_settings.choices(conn, user)["phases"] if user is not None else None
    if proposals_on is None:
        proposals_on = bool(phases["proposals"]) if phases is not None else True
    if actions and phases is not None:
        actions = bool(phases["commit"])
    actions = actions and bool(proposals_on)
    return prompt_version(actions, account), binding(
        proposals_on=proposals_on, slice=slice, jobs=jobs, memory=memory, actions=actions,
        account=account).version


# One turn --------------------------------------------------------------------------------


def _label(item: Any) -> str | None:
    artist, title = getattr(item, "artist", None), getattr(item, "title", None)
    if artist is not None and title is not None:
        return cloud_port.label(artist, title)
    name = getattr(item, "name", None)
    return str(name) if name is not None else None


def _query(given: Any) -> str | None:
    """What a `tracks.search` step named, for the host's own sentence."""
    if not isinstance(given, dict):
        return None
    asked = [one for one in [given.get("text"), *(given.get("queries") or [])]
             if isinstance(one, str) and one.strip()]
    return policy.clean_text(", ".join(asked), 80) or None


def step_done(result: dict, given: Any = None) -> StepDone:
    """A WeftAI step result as the typed record the notes and sentences read."""
    items = result.get("items") or ()
    value = None if result.get("kind") == "collection" else result.get("data")
    if hasattr(value, "items") and not isinstance(value, dict):
        value = dict(value)
    return StepDone(
        step=result["id"], op=result["operation"], status=cards.status_of(result),
        kind=result.get("kind"), type=result.get("type"), count=result.get("count"),
        value=value,
        labels=tuple(text for text in (_label(item) for item in items[:12]) if text),
        query=_query(given) if result["operation"] == "tracks.search" else None,
        error=policy.clean_text(result.get("error"), 300) if result.get("error") else None,
    )


@dataclass
class PlanTurn:
    """One turn on the plan path: what `core.port.TurnCtx` asks for, and the turn's own work.
    Made once per turn by `start`; every model of the step-down chain uses the same one."""

    job: Job
    events: Events
    stopped: Callable[[], bool]
    data: cloud_port.CloudData
    bundle: Any
    runtime: Any
    binding: Binding
    notes: list[str]
    session: str
    facts: Any
    """The product facts every model call of this turn is told, read once (`cloud_facts`)."""
    allowance: str
    """Where the session and week allowance stands, for a turn admitted under it; else empty."""
    plan_steps: int
    turn_steps: int
    steps_run: int = 0
    finished_steps: set[str] = field(default_factory=set)
    attempt: int = 1
    plan_id: str | None = None
    ran: list[StepDone] = field(default_factory=list)
    """Every step that ended this turn, across plans and models."""
    kept: dict[str, int] = field(default_factory=dict)
    """Names seeded from the conversation's last answer, and how many songs each holds."""
    said: dict[str, list[str]] = field(default_factory=dict)
    """The running plan's notices that have words for the person, by step (`cloud_ops`)."""
    refusals: dict[str, str] = field(default_factory=dict)
    """Why a step of the running plan did not work, in the person's words, by step."""
    seeded: dict[str, cloud_seeds.Seeded] = field(default_factory=dict)
    """Names seeded from the page, checked against the account (`cloud_seeds`)."""
    house_rules: str = ""
    """The house rules the person keeps in What Lucy remembers, for the system block."""
    plans: cloud_plans.TurnPlans | None = None
    """The runtime's plan store, which keeps each plan for a card's rerun (`lucy.reruns`)."""
    tracing: bool = False
    """Whether each plan leaves a zero-PII staff trace (`lucy.staff_trace`, `cloud_trace`)."""
    spent: tuple[int, int, float] = (0, 0, 0.0)
    """Tokens in and out and the cost of this turn's model calls so far."""
    traced: tuple[int, int, float] = (0, 0, 0.0)
    """What `spent` was when the last plan's trace was written."""
    no_model: bool = False
    controller: AbortController | None = None
    auto_apply: bool = False
    """The person's "Apply my mix changes without asking" (`cloud_actions.AUTO_KINDS`)."""
    action_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    """What each action step that ran in the turn did, by step, for its card (`cloud_actions`)."""
    action_outcomes: dict[str, dict[str, Any]] = field(default_factory=dict)
    """Why an action step that ran in the turn was refused, by step."""
    action_words: str = ""
    """What became of the actions Lucy asked for since her last answer (`cloud_seeds`)."""

    # What the hooks need (`core.port.TurnCtx`) ---------------------------------------------

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        if step is not None and type.startswith("step."):
            # the runtime's card holds sentences written for the model: the page gets the
            # person's (`cloud_cards`), and the model's own result is not touched
            try:
                payload = cloud_cards.for_person(payload, refusal=self.refusals.get(step),
                                                 notices=self.said.get(step, ()))
            except Exception:  # noqa: BLE001 - a card's words never end a turn
                log.exception("Cloud Lucy: a step's card could not be worded; shown bare")
                payload = cloud_cards.bare(payload)
        self.events.emit(type, payload, plan=self.plan_id, step=step)
        if step is not None and type in STEP_ENDED:
            # between two steps, never while one runs: a step that was cut short would read as
            # failed although its write had happened
            self._abort_if_stopped()

    def _abort_if_stopped(self) -> None:
        controller = self.controller
        if controller is not None and not controller.signal.aborted and self.stopped():
            controller.abort()

    async def _watch(self, controller: AbortController) -> None:
        """The stop poll, on the turn's own event loop, where abort listeners must run."""
        while not controller.signal.aborted:
            await asyncio.sleep(POLL_SECONDS)
            if self.stopped():
                controller.abort()

    # One plan ------------------------------------------------------------------------------

    def _listed(self, steps: Any) -> list[dict]:
        bundle = self.bundle
        return [
            cloud_cards.listed({
                "id": str(s.get("id")), "op": str(s.get("op")),
                "family": bundle.family_of(str(s.get("op"))),
                "title": bundle.title_of(str(s.get("op"))),
                "note": s.get("note") if isinstance(s.get("note"), str) else None})
            for s in (steps if isinstance(steps, list) else [])
            if isinstance(s, dict) and isinstance(s.get("id"), str)
            and isinstance(s.get("op"), str)
        ]

    def _fail_listed(self, listed: list[dict], reported: set[str], words: str) -> None:
        """A failed card for every listed step the runtime did not report, saying `words`
        (the person's: what the model is told about it is in the plan's own result)."""
        for item in listed:
            if item["id"] not in reported:
                self.refusals[item["id"]] = words
                self.emit("step.failed", {
                    "op": item["op"], "family": item["family"], "title": item["title"],
                    "status": "failed", "attempt": self.attempt, "note": item["note"],
                    "notices": [], "visual": {}, "error": words,
                }, step=item["id"])

    async def run_plan(self, raw: Any) -> dict:
        """Check one plan and run it, writing its cards. Returns WeftAI's own result with
        `invalid` added: `{"ok", "text", "steps", "invalid"}`. Raises `Stopped` once the cards
        are written when Stop was pressed while it ran."""
        if self.stopped():
            raise Stopped()
        # each plan's steps have their own words for the person; a later plan may reuse an id
        self.said.clear()
        self.refusals.clear()
        parsed = PlanSchema.safe_parse(raw)
        if not parsed.success:
            text = format_invalid_plan(
                [{"path": issue.path, "message": issue.message} for issue in parsed.issues])
            self.plan_id = new_id()
            listed = self._listed(raw.get("steps") if isinstance(raw, dict) else None)
            self.emit("plan.started", {"steps": listed})
            self._fail_listed(listed, set(), cloud_cards.NOT_FOLLOWED)
            self.emit("plan.completed", {"ok": False, "invalid": True, "duration_ms": 0})
            self._trace({"ok": False, "durationMs": 0, "steps": [],
                         "issues": [{"code": "plan.invalid"}]})
            self.plan_id = None
            return {"ok": False, "text": text, "steps": [], "invalid": True}
        steps = parsed.data["steps"] if isinstance(parsed.data, dict) else []
        over_plan = len(steps) > self.plan_steps
        if over_plan or self.steps_run + len(steps) > self.turn_steps:
            limit = self.plan_steps if over_plan else self.turn_steps
            self.events.emit("run.limit", {
                "limit": "steps", "used": len(steps) if over_plan else self.steps_run,
                "max": limit, "text": "Lucy reached its step limit for this message."})
            text = (f"A plan can have at most {limit} steps here. Write a shorter plan."
                    if over_plan else
                    f"Step limit reached ({limit} per message). Answer with what you have.")
            return {"ok": False, "text": text, "steps": [], "invalid": False}
        self.plan_id = new_id()
        listed = self._listed(steps)
        given = {s.get("id"): s.get("input") for s in steps if isinstance(s, dict)}
        self.emit("plan.started", {"steps": listed})
        for item in listed:
            self.emit("step.queued", {
                "op": item["op"], "family": item["family"], "title": item["title"],
                "status": "queued", "attempt": self.attempt, "note": item["note"],
                "notices": [], "visual": {},
            }, step=item["id"])
        started = time.monotonic()
        proposed_before = len(self.data.ctx.proposed)
        self.controller = controller = AbortController()
        if self.plans is not None:
            self.plans.next_plan = self.plan_id  # the plan store keeps it under this id
        watch = asyncio.ensure_future(self._watch(controller))
        try:
            result = await self.runtime.execute(parsed.data, {
                "ctx": self, "session": {"id": self.session}, "signal": controller.signal,
                "allowWrites": self.binding.proposals_on, "include": self.binding.include,
            })
        finally:
            self.controller = None
            watch.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await watch
        for step in result["steps"]:
            if step["id"] not in self.finished_steps:
                # WeftAI's after hook fires only for a step that succeeded
                payload = cards.card_payload(self.bundle, None, step, self.attempt)
                self.emit(f"step.{payload['status']}", payload, step=step["id"])
            done = step_done(step, given.get(step["id"]))
            self.ran.append(done)
            note = plan_note(done)
            if note:
                self.notes.append(note)
        if self.binding.actions and not self.no_model:
            # each action this plan asked for becomes a card, and its newest proposal one too
            told = await cloud_actions.after_plan(self, result, steps, proposed_before)
            if told:
                result = {**result, "text": f"{result['text']}{told}"}
        invalid = result.get("issues") is not None
        self._fail_listed(listed, {step["id"] for step in result["steps"]},
                          cloud_cards.NOT_FOLLOWED if invalid else cloud_cards.DID_NOT_WORK)
        self.emit("plan.completed", {
            "ok": bool(result["ok"]), "invalid": invalid,
            "duration_ms": int((time.monotonic() - started) * 1000)})
        self._trace(result.get("trace") or {})
        self.finished_steps.clear()
        self.plan_id = None
        if self.stopped():
            raise Stopped()
        return {**result, "invalid": invalid}

    def _trace(self, trace: dict) -> None:
        """The staff trace of the plan that just ran, with what its model calls cost since the
        last one (`cloud_trace`, zero PII). Never raises."""
        if not self.tracing:
            return
        try:
            tokens_in, tokens_out, cost = self.spent
            was_in, was_out, was_cost = self.traced
            self.traced = self.spent
            plan = self.job.plan
            cloud_trace.write(
                self.job.engine, self.job.workspace_id, turn_id=self.job.turn_id, trace=trace,
                known_ops=[op.name for op in self.bundle.operations],
                kind="builtin" if self.no_model else "plan", run_id=plan.run_id,
                plan_id=self.plan_id, deployment=getattr(plan.deployment, "id", None),
                tier=getattr(plan.tier, "value", None),
                request_class=getattr(plan.request_class, "value", None),
                slice=self.binding.slice, tokens_in=tokens_in - was_in,
                tokens_out=tokens_out - was_out, cost_usd=cost - was_cost)
        except Exception:  # noqa: BLE001 - a staff trace never ends a turn
            log.exception("Cloud Lucy: this plan's staff trace could not be written")

    # The model's rounds --------------------------------------------------------------------

    def _results_line(self) -> str:
        """What the model may still refer to by name, for the per-request system block."""
        mix = self.data.current_mix()
        named = [f"${name} ({'1 song' if count == 1 else f'{count} songs'})"
                 for name, count in sorted(self.kept.items()) if name not in self.seeded]
        named.append(f"${cloud_ops.SEEDED_MIX} (the current mix, "
                     + ("none yet" if mix is None else f"{len(mix.songs)} songs") + ")")
        named += [f"${one.name} ({one.words})" for one in self.seeded.values()]
        return (f"Results you can still use: {', '.join(named)}. A plan can have up to "
                f"{self.plan_steps} steps.")

    def _system(self) -> list[str]:
        job, facts = self.job, self.facts
        page = cloud_seeds.page_words(getattr(job, "page", None))
        return [
            cloud_prompt.plan_instructions(facts, cloud_cansee.for_turn(self.data, facts),
                                           actions=self.binding.actions,
                                           account=self.binding.account,
                                           auto_apply=self.auto_apply),
            cloud_prompt.dynamic(self.data.library(),
                                 dt.datetime.now(dt.UTC).strftime("%A %d %B %Y"),
                                 job.proposals_on),
            _right_now(job, facts.rooms_on, self.data)
            + (f"\n{self.allowance}" if self.allowance else "")
            + (f"\n{page}" if page else "")
            + (f"\n{self.house_rules}" if self.house_rules else "")
            + (f"\n{self.action_words}" if self.action_words else "")
            + f"\n{self._results_line()}",
        ]

    async def model_turns(self, events: Events, writer: Writer, usage: dict[str, int],
                          provider: Any, plan: gateway.TurnPlan) -> tuple[int, int]:
        """`cloud_turns._model_turns` for the plan path: the same rounds, limits, usage and
        state events, with one tool whose calls are plans."""
        job = self.job
        tools = [provider.tool(TOOL_NAME, self.binding.text.description,
                               self.binding.text.schema)]
        with transaction(job.engine, job.workspace_id) as conn:
            seq = cloud_store.turn_row(conn, job.workspace_id, job.turn_id).seq
        messages = _model_history(job, seq) + [provider.user(job.text)]
        already = plan_already_ran(self.ran)
        if already:
            # a model earlier in the chain did this before it failed: the results are kept
            _tell(messages, already)
        system = self._system()
        limits = plan.limits
        guard = plan.guard()
        deadline = time.monotonic() + limits.max_seconds
        cycles = 0
        cut_once = False

        async def capped(done: list[StepDone]) -> None:
            events.emit("run.limit", {"limit": "spend", "used": guard.cost_usd,
                                      "max": limits.max_cost_usd,
                                      "text": "Lucy reached the cost limit for one message."})
            job.capped = True
            said = plan_host_words(done)
            if said:
                await writer.paragraph(said)
            await writer.paragraph(cap_words(plan.enforced, writer.text()))

        while True:
            if writer.stopped():
                raise Stopped()
            if cycles >= limits.max_cycles:
                events.emit("run.limit", {"limit": "cycles", "used": cycles,
                                          "max": limits.max_cycles,
                                          "text": "Lucy reached its limit of work rounds."})
                await writer.paragraph("(I stopped after a few rounds of work, my limit for "
                                       "one message. Say \"continue\" to keep going.)")
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            if guard.cost_usd >= limits.max_cost_usd:
                # checked before every model call, so no call starts past the cap
                await capped([])
                break
            cycles += 1
            events.state("streaming", cycles, self.steps_run)
            held = Round(writer)
            result = await asyncio.wait_for(
                provider.turn(system, messages, tools, held.write), remaining)
            if result.calls:
                held.dropped()  # working notes beside a plan are not the answer
            else:
                await held.answer()
            cache_read = getattr(result, "cache_read", 0)
            cache_write = getattr(result, "cache_write", 0)
            usage["tokens_in"] += result.tokens_in
            usage["tokens_out"] += result.tokens_out
            usage["cache_read"] += cache_read
            usage["cache_write"] += cache_write
            guard.record_call(result.tokens_in, result.tokens_out, cache_read, cache_write)
            spent = plan.deployment.prices.cost(usage["tokens_in"], usage["tokens_out"],
                                                usage["cache_read"], usage["cache_write"])
            guard.cost_usd = spent  # one figure for the cap and the usage event
            self.spent = (usage["tokens_in"], usage["tokens_out"], spent)
            events.emit("run.usage", {"tokens_in": usage["tokens_in"],
                                      "tokens_out": usage["tokens_out"], "cost_usd": spent,
                                      "estimated": False})
            if result.stop == "refusal":
                await writer.paragraph("(I can't help with that one.)")
                break
            if not result.calls:
                if result.stop == "max_tokens" and not cut_once and cycles < limits.max_cycles:
                    cut_once = True
                    _tell(messages, CUT_OFF)
                    continue
                if result.stop == "max_tokens":
                    await writer.paragraph("(That answer got too long; ask me for the rest.)")
                break
            events.state("running_tools", cycles, self.steps_run)
            before = len(self.ran)
            outputs = []
            for call in result.calls:
                if call.name != TOOL_NAME:
                    outputs.append((call, f"Unknown tool '{call.name}'. The one tool is "
                                    f"{TOOL_NAME}.", False))
                elif call.problem:
                    outputs.append((call, call.problem, False))
                else:
                    # the plan is already paid for, so it runs even at the cost cap
                    ran = await self.run_plan(call.input)
                    outputs.append((call, ran["text"], bool(ran["ok"])))
            if spent >= limits.max_cost_usd:
                await capped(self.ran[before:])
                break
            if cycles == limits.max_cycles - 1 and outputs:
                call, text, ok = outputs[-1]
                outputs[-1] = (call, text + LAST_ROUND, ok)
            messages += provider.results(result, outputs)
            events.state("evaluating", cycles, self.steps_run)
        return cycles, self.steps_run

    # No model ------------------------------------------------------------------------------

    async def builtin(self, writer: Writer) -> None:
        """The answer with no model: the built-in planner (`cloud_builtin`), which writes its
        own plans for this turn's runtime, after the honest sentence for why it is answering."""
        self.no_model = True
        await cloud_builtin.respond(
            text=self.job.text, data=self.data, run_plan=self.run_plan, write=writer.write,
            why=builtin_why(self.job), proposals_on=self.job.proposals_on)

    # After the answer ----------------------------------------------------------------------

    def follow_ups(self) -> list[str]:
        return plan_follow_ups(self.data.ctx, self.ran)

    def remembered(self) -> dict[str, dict]:
        """The named results that hold songs, as name to song ids, for the next turn: the
        newest `KEPT_NAMES`, each cut to `KEPT_SONGS`. `$mix` is read fresh every turn."""
        try:
            return self._remembered()
        except Exception:  # noqa: BLE001 - remembering is a courtesy; the answer stands
            log.exception("Cloud Lucy: this turn's results could not be read to keep them")
            return {}

    def _remembered(self) -> dict[str, dict]:
        kept: dict[str, dict] = {}
        for result in reversed(self.runtime.store.list(self.session)):
            name, kind = result.get("id"), result.get("type")
            if name == cloud_ops.SEEDED_MIX or result.get("kind") != "collection":
                continue
            if name in cloud_seeds.NAMES:
                continue  # read fresh from the page every turn, never kept
            if kind not in (cloud_ops.Tracks.name, cloud_ops.MixSongs.name):
                continue
            items = result.get("items") or ()
            field_name = "id" if kind == cloud_ops.Tracks.name else "song_id"
            ids = [int(getattr(item, field_name)) for item in items[:KEPT_SONGS]]
            if not ids:
                continue
            kept[str(name)] = {"type": kind, "op": str(result.get("operation") or ""),
                               "ids": ids, "count": len(items)}
            if len(kept) >= KEPT_NAMES:
                break
        return kept

    def close(self) -> None:
        """Drop the turn's stored results: nothing outlives the turn."""
        with contextlib.suppress(Exception):
            self.runtime.store.clear(self.session)


def _kept_before(job: Job) -> dict[str, Any]:
    """The results the conversation's last answer kept, or none."""
    with transaction(job.engine, job.workspace_id) as conn:
        seq = cloud_store.turn_row(conn, job.workspace_id, job.turn_id).seq
        rows = cloud_store.history(conn, job.workspace_id, job.conversation_id, seq,
                                   KEPT_LOOK_BACK)
    for row in reversed(rows):
        kept = (row["meta"] or {}).get(KEPT_KEY) if row["role"] == "assistant" else None
        if isinstance(kept, dict) and kept:
            return kept
    return {}


def _reseed(turn: PlanTurn, kept: dict[str, Any]) -> None:
    """Store an earlier answer's named results again in this turn's own store. Only songs still
    in the library, and for a result of mix songs only songs still in the mix, come back."""
    data = turn.data
    mix = data.current_mix()
    in_mix = {song.song_id: song for song in (mix.songs if mix is not None else ())}
    # kept newest first; stored oldest first, so the newest is the last one the store drops
    for name, entry in reversed(list(kept.items())[:KEPT_NAMES]):
        if not isinstance(name, str) or name == cloud_ops.SEEDED_MIX:
            continue
        if not isinstance(entry, dict):
            continue
        ids = [one for one in (entry.get("ids") or [])[:KEPT_SONGS]
               if isinstance(one, int) and not isinstance(one, bool)]
        kind = entry.get("type")
        if kind == cloud_ops.Tracks.name:
            # the port's own typed rows, so a kept song reads exactly as a searched one
            items = tuple(data.tracks_by_id(ids))
        elif kind == cloud_ops.MixSongs.name:
            items = tuple(in_mix[one] for one in ids if one in in_mix)
        else:
            continue
        if not items:
            continue
        notices = ["Kept from an earlier message in this conversation."]
        total = entry.get("count")
        if isinstance(total, int) and total > len(ids):
            notices.append(f"Only the first {len(ids)} of {total} were kept.")
        turn.runtime.store.set(turn.session, {
            "id": name, "operation": str(entry.get("op") or f"{kind}.pick"),
            "kind": "collection", "type": kind, "data": items, "items": items,
            "count": len(items), "notices": tuple(notices), "storedAt": time.time() * 1000,
        })
        turn.kept[name] = len(items)


def start(job: Job, ctx: cloud_tools.CloudCtx, events: Events, stopped: Callable[[], bool],
          notes: list[str]) -> PlanTurn:
    """This turn's plan path: its data port, a fresh runtime with its own store, the tool it
    was admitted with, `$mix`, and the names the last answer kept."""
    plan = job.plan
    tier = plan.tier if plan.tier in PLAN_STEPS else Tier.FREE
    allowance = ""
    if plan.enforced:
        # the allowance the turn was admitted under, as `cloud_turns._model_turns` reads it
        with transaction(job.engine, job.workspace_id) as conn:
            allowance = cloud_limits.state_words(
                cloud_limits.enforced_meter(conn, job.workspace_id, now=db_now(conn)))
    facts = replace(
        cloud_facts.load(job.engine, job.workspace_id, user_id=job.user_id, rules=job.rules,
                         proposals_on=job.proposals_on),
        allowance=cloud_facts.WINDOWS if allowance else cloud_facts.MONTH,
    )

    def decided(flag_id: str) -> bool:
        with transaction(job.engine, job.workspace_id) as conn:
            return flag_on(conn, job.workspace_id, job.rules, flag_id)

    # None unless `lucy.cloud_measured` is on for the account: then nothing measured is read
    measured = cloud_cansee.measured_for(job.engine, job.workspace_id, decided)
    tags = cloud_cansee.tags_for(decided)  # genre, style family and year from the tags
    bundle = cloud_ops.bundle()
    pinned_tool = binding_for(plan.tool_schema_version, job.proposals_on)
    # with the actions pinned at admission, Lucy reads and changes the account mix that plays
    # (`cloud.account_mixes`); else the browser's recipes, as before
    ctx.account = pinned_tool.actions and pinned_tool.account and all(
        decided(flag_id) for flag_id in cloud_actions.ACCOUNT_FLAGS)
    kept = cloud_plans.TurnPlans(job.engine, job.workspace_id, job.conversation_id, job.turn_id,
                                 keep=decided(cloud_plans.FLAG))
    runtime = bundle.runtime(limits={
        "maxParallel": 1,  # `CloudCtx` and `CloudData` are not thread-safe
        "maxSteps": PLAN_STEPS[tier],
        "stepTimeoutMs": STEP_SECONDS * 1000,
        "planTimeoutMs": plan.limits.max_seconds * 1000,
    }, plans=kept, approval_ttl_ms=cloud_actions.TTL_MS if pinned_tool.actions else None)
    kept.results = runtime.store
    turn = PlanTurn(
        job=job, events=events, stopped=stopped,
        data=cloud_port.CloudData(ctx, measured=measured, facts=facts, tags=tags,
                                  room_requests=decided(cloud_port.REQUESTS_FLAG)),
        bundle=bundle,
        runtime=runtime, binding=pinned_tool,
        notes=notes, session=job.turn_id, facts=facts, allowance=allowance,
        plan_steps=PLAN_STEPS[tier], turn_steps=TURN_STEPS[tier], plans=kept,
        tracing=decided(cloud_trace.FLAG),
    )
    if pinned_tool.actions:
        turn.auto_apply = cloud_seeds.auto_apply(turn)
        turn.action_words = cloud_seeds.action_words(turn)
    turn.data.page = getattr(job, "page", None)  # what plays, when the session says nothing
    cloud_ops.seed(runtime.store, turn.session, turn.data)
    try:
        _reseed(turn, _kept_before(job))
    except Exception:  # noqa: BLE001 - a turn starts without earlier names, never fails on them
        log.exception("Cloud Lucy: the last answer's results could not be stored again")
    # the page's names last: what the person is looking at now wins over an older name
    turn.seeded = cloud_seeds.seed(turn, decided=decided)
    turn.house_rules = cloud_seeds.house_rules(turn, decided=decided)
    return turn


__all__ = ["DIALECTS", "FLAG", "KEPT_KEY", "OPS", "PLAN_STEPS", "TOOL_NAME", "TURN_STEPS",
           "Binding", "PlanTurn", "binding", "binding_for", "flag_on", "pinned", "plans_on",
           "prompt_version", "start", "step_done", "versions"]
