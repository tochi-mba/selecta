"""The model's work for one Cloud Lucy turn (ADR-0476): the conversation it is sent, the
step-down chain of models, and the bounded loop of model calls and tool calls under the plan's
ceilings (cycles, seconds, output tokens, the turn's cost cap).

Split out of `cloud_agent` (ADR-0490, LR-0490-04), which admits the turn, runs it on its own
thread and settles it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import Engine

from selecta.ai import gateway, registry
from selecta.lucy import (
    cloud_facts,
    cloud_health,
    cloud_limits,
    cloud_port,
    cloud_prompt,
    cloud_store,
    cloud_tools,
)
from selecta.lucy.cloud_words import (
    CUT_OFF,
    LAST_ROUND,
    _count_of,
    _error_of,
    _note,
    _right_now,
    _tell,
    cap_words,
)
from selecta.lucy.providers import ProviderError, TurnResult
from selecta.persistence import db_now, new_id, transaction

if TYPE_CHECKING:
    from selecta.lucy.cloud_agent import Events, Job, Writer
    from selecta.lucy.cloud_weft import PlanTurn

HISTORY_MESSAGES = 200
HISTORY_CHARS = {"free": 12_000, "standard": 40_000, "premium": 80_000}
"""How much earlier conversation is sent verbatim, per plan (about 3k, 10k and 20k tokens)."""


log = logging.getLogger("selecta.lucy.cloud")


class Stopped(Exception):
    pass


class Round:
    """One model round's text, held until the round ends. A round that also calls a tool or
    writes a plan is the model working, not answering: its words ("Try the family field.")
    never reach the person and are only logged. A round with no calls is the answer, and goes
    to the reply in one piece (`answer`), after a blank line when the reply already has text."""

    def __init__(self, writer: Any) -> None:
        self.writer, self.text = writer, ""

    async def write(self, text: str) -> None:
        if self.writer.stopped():
            raise Stopped()
        self.text += text or ""
        await asyncio.sleep(0)

    async def answer(self) -> None:
        if not self.text:
            return
        written = self.writer.text()
        if written and not written.endswith("\n"):
            await self.writer.write("\n\n")
        await self.writer.write(self.text)
        self.text = ""

    def dropped(self) -> None:
        """The round called a tool: its words were working notes, not part of the reply."""
        if self.text.strip():
            log.info("Cloud Lucy: words written beside a tool call were left out of the reply "
                     "(%d characters)", len(self.text))
        self.text = ""


def _model_history(job: Job, before_seq: int) -> list[dict[str, Any]]:
    """The whole conversation for the model, up to the plan's budget (`HISTORY_CHARS`): the
    newest messages verbatim, each answer carrying the note of the tool work it did (so "add
    two more" has the ids it needs), and anything older as one line listing what the person
    asked. A tool call and its result live inside one answer's note, so a cut never splits
    them. Alternating, starting with the person, as the providers need."""
    with transaction(job.engine, job.workspace_id) as conn:
        rows = cloud_store.history(conn, job.workspace_id, job.conversation_id, before_seq,
                                   HISTORY_MESSAGES)
    budget = HISTORY_CHARS.get(job.plan.tier.value, HISTORY_CHARS["free"])
    kept: list[dict[str, Any]] = []
    used = 0
    for row in reversed(rows):
        content = (row["content"] or "").strip()
        note = (row["meta"] or {}).get("note")
        if row["role"] == "assistant" and note:
            content = f"{content}\n\n[Tool results I used: {note}]".strip()
        if not content:
            continue
        if used + len(content) > budget and kept:
            break
        used += len(content)
        kept.append({"role": row["role"], "content": content})
    older = [r for r in rows[: len(rows) - len(kept)] if r["role"] == "user" and r["content"]]
    kept.reverse()
    out: list[dict[str, Any]] = []
    if older and len(kept) < len(rows):
        asked = "; ".join(" ".join(r["content"].split())[:80] for r in older[-12:])
        out = [{"role": "user", "content": f"(Earlier in this conversation I asked: {asked})"},
               {"role": "assistant", "content": "(Noted.)"}]
    for message in kept:
        if out and out[-1]["role"] == message["role"]:
            out[-1]["content"] += "\n\n" + message["content"]
        else:
            out.append(message)
    while out and out[0]["role"] != "user":
        out.pop(0)
    if out and out[-1]["role"] == "user":
        # an earlier turn that never got an answer: keep its words with this one
        out[-1]["content"] += "\n\n(That message got no answer.)"
        out.append({"role": "assistant", "content": "Sorry, I couldn't answer that one."})
    return out


def _plain_visual(name: str, arguments: Any, text: str) -> dict[str, Any]:
    """Person-safe mini view for a plain-tool step from its JSON reply."""
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(data, dict) or data.get("error"):
        return {}
    if name == "search_songs":
        filters: list[dict[str, Any]] = []
        if isinstance(arguments, dict):
            query = arguments.get("query")
            if isinstance(query, str) and query.strip():
                filters.append({"field": "search", "op": "contains", "value": query.strip()})
            for item in (arguments.get("queries") or ())[:8]:
                if isinstance(item, str) and item.strip():
                    filters.append({"field": "search", "op": "contains", "value": item.strip()})
        songs_out = [
            {
                "id": song.get("id"),
                "title": song.get("title") or "",
                "artist": song.get("artist") or "",
                **({"minutes": song["min"]} if song.get("min") is not None else {}),
            }
            for song in (data.get("songs") or [])[:24]
            if isinstance(song, dict)
        ]
        total = data.get("total")
        return {
            "filters": filters,
            "matched": total if isinstance(total, int) else len(songs_out),
            "items": songs_out,
        }
    if name == "list_artists":
        artists = [
            {"label": str(a.get("artist") or ""), "value": f"{a.get('songs', 0)} songs"}
            for a in (data.get("artists") or [])[:20]
            if isinstance(a, dict)
        ]
        return {"tallies": artists, "matched": len(artists)} if artists else {}
    if name == "get_current_mix":
        mix_info = data.get("mix")
        if not isinstance(mix_info, dict):
            return {}
        order = [
            {
                "id": song.get("id"),
                "title": song.get("title") or "",
                "artist": song.get("artist") or "",
                **({"minutes": song["min"]} if song.get("min") is not None else {}),
            }
            for song in (mix_info.get("order") or [])[:24]
            if isinstance(song, dict)
        ]
        return {"songs": order, "count": mix_info.get("songs", len(order))} if order else {}
    if name == "list_mixes":
        mixes_out = [
            {
                "label": str(m.get("name") or ""),
                "value": f"{m.get('songs', 0)} songs" + (" (current)" if m.get("current") else ""),
            }
            for m in (data.get("mixes") or [])[:20]
            if isinstance(m, dict)
        ]
        return {"items": mixes_out} if mixes_out else {}
    if name in {"propose_new_mix", "propose_mix_change"}:
        prop = data.get("proposal")
        if not isinstance(prop, dict):
            return {}
        mins = prop.get("minutes")
        duration = ({"low": int(mins) * 60, "high": int(mins) * 60}
                    if isinstance(mins, (int, float)) and mins > 0 else None)
        return {"count": prop.get("songs"), "duration": duration}
    return {}


@dataclass
class Attempts:
    """Which model is answering the turn now, and what the attempts before it cost. The
    account pays for the attempt that answers; the platform books them all (ADR-0481 rule 5)."""

    plan: gateway.TurnPlan
    earlier_usd: float = 0.0


def _step_down_plans(engine: Engine, plan: gateway.TurnPlan) -> list[gateway.TurnPlan]:
    """The turn's own deployment, then each one down its fallback chain (Opus, Sonnet,
    Haiku) that the tier may use; never the built-in planner, never up."""
    from selecta.ai.spend import turn_limits

    chain = [plan]
    try:
        with transaction(engine) as conn:
            deployments = registry.load_deployments(conn)
    except Exception:  # noqa: BLE001 - no registry, no step-down: the turn's own model only
        return chain
    step = deployments.get(plan.deployment.fallback_id or "")
    while step is not None and not step.is_builtin and len(chain) < 4:
        if step.allowed_for(plan.tier) and step.status.value == "active":
            chain.append(replace(plan, deployment=step, limits=turn_limits(step, plan.tier)))
        step = deployments.get(step.fallback_id or "")
    return chain


async def _model_loop(
    job: Job, ctx: cloud_tools.CloudCtx, events: Events, writer: Writer,
    usage: dict[str, int], notes: list[str], attempts: Attempts, weft: PlanTurn | None = None,
) -> tuple[int, int]:
    """The model's work for this turn. A failure that isn't the key or a missing header
    (both shared by every model) steps down to the next model, quietly, before nothing has
    been said; the last failure is the person's to hear. `usage` holds the tokens of the
    attempt in `attempts.plan`; what the attempts before it cost is kept apart.

    `weft` is the turn's plan path (`cloud_weft.PlanTurn`) when it was admitted on one: every
    model of the chain then works through it, so its results and proposals are kept."""
    chain = _step_down_plans(job.engine, job.plan)
    for index, plan in enumerate(chain):
        attempts.plan = plan
        try:
            return await _one_model(job, ctx, events, writer, usage, notes, plan, weft)
        except ProviderError as problem:
            cloud_health.report_failure(
                job.engine, problem, conversation=job.conversation_id, turn=job.turn_id,
                tier=job.plan.tier.value, deployment=plan.deployment.id,
                model=plan.deployment.model_id,
            )
            shared = problem.status in {401} or (problem.status == 400 and problem.configuration)
            if shared or writer.text().strip() or index == len(chain) - 1:
                raise
            attempts.earlier_usd += plan.deployment.prices.cost(
                usage["tokens_in"], usage["tokens_out"], usage["cache_read"],
                usage["cache_write"])
            usage.update(dict.fromkeys(usage, 0))
    raise AssertionError("unreachable")


async def _one_model(
    job: Job, ctx: cloud_tools.CloudCtx, events: Events, writer: Writer,
    usage: dict[str, int], notes: list[str], plan: gateway.TurnPlan,
    weft: PlanTurn | None = None,
) -> tuple[int, int]:
    settings = gateway.provider_settings_for(plan)
    provider = job.provider_factory(settings, plan)
    try:
        if weft is not None:
            return await weft.model_turns(events, writer, usage, provider, plan)
        return await _model_turns(job, ctx, events, writer, usage, notes, provider, plan)
    finally:
        client = getattr(provider, "client", None)
        if client is not None and hasattr(client, "close"):
            await client.close()  # its connections belong to this turn's event loop


async def _model_turns(
    job: Job, ctx: cloud_tools.CloudCtx, events: Events, writer: Writer,
    usage: dict[str, int], notes: list[str], provider: Any, plan: gateway.TurnPlan,
) -> tuple[int, int]:
    tools = [provider.tool(spec["name"], spec["description"], spec["schema"])
             for spec in cloud_prompt.tool_specs(job.proposals_on)]
    with transaction(job.engine, job.workspace_id) as conn:
        seq = cloud_store.turn_row(conn, job.workspace_id, job.turn_id).seq
    messages = _model_history(job, seq) + [provider.user(job.text)]
    allowance = ""
    if plan.enforced:
        # The model the turn was admitted under, not the switch time alone: an account whose
        # grant has gone is measured by the month again at once, and is told the monthly facts.
        with transaction(job.engine, job.workspace_id) as conn:
            allowance = cloud_limits.state_words(
                cloud_limits.enforced_meter(conn, job.workspace_id, now=db_now(conn)))
    # The product facts she may state, read once for this turn from the code that owns each
    # (`cloud_facts`), so every model call of the turn is told the same thing. Which allowance
    # she describes follows the one this turn was admitted under, decided just above.
    facts = replace(
        cloud_facts.load(job.engine, job.workspace_id, user_id=job.user_id, rules=job.rules,
                         proposals_on=job.proposals_on),
        allowance=cloud_facts.WINDOWS if allowance else cloud_facts.MONTH,
    )
    system = [
        cloud_prompt.instructions(facts),
        cloud_prompt.dynamic(cloud_tools.library_summary(ctx),
                             dt.datetime.now(dt.UTC).strftime("%A %d %B %Y"), job.proposals_on),
        # the song playing is named by itself, as the plan path names it (`cloud_seeds`)
        _right_now(job, facts.rooms_on, cloud_port.CloudData(ctx))
        + (f"\n{allowance}" if allowance else ""),
    ]
    limits = plan.limits
    deadline = time.monotonic() + limits.max_seconds
    cycles = steps = 0
    cut_once = False
    while True:
        if writer.stopped():
            raise Stopped()
        if cycles >= limits.max_cycles:
            events.emit("run.limit", {"limit": "cycles", "used": cycles, "max": limits.max_cycles,
                                      "text": "Lucy reached its limit of work rounds."})
            await writer.paragraph("(I stopped after a few rounds of work, my limit for one "
                                   "message. Say \"continue\" to keep going.)")
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        cycles += 1
        events.state("streaming", cycles, steps)
        held = Round(writer)
        result: TurnResult = await asyncio.wait_for(
            provider.turn(system, messages, tools, held.write), remaining
        )
        if result.calls:
            held.dropped()  # working notes beside a tool call are not the answer
        else:
            await held.answer()
        usage["tokens_in"] += result.tokens_in
        usage["tokens_out"] += result.tokens_out
        usage["cache_read"] += getattr(result, "cache_read", 0)
        usage["cache_write"] += getattr(result, "cache_write", 0)
        spent = plan.deployment.prices.cost(usage["tokens_in"], usage["tokens_out"],
                                            usage["cache_read"], usage["cache_write"])
        events.emit("run.usage", {"tokens_in": usage["tokens_in"],
                                  "tokens_out": usage["tokens_out"], "cost_usd": spent,
                                  "estimated": False})
        if result.stop == "refusal":
            await writer.paragraph("(I can't help with that one.)")
            break
        if not result.calls:
            if result.stop == "max_tokens" and not cut_once and cycles < limits.max_cycles:
                # cut off before it could act (long thinking or a long list): once, ask again
                # for a shorter go, rather than leaving the person with nothing
                cut_once = True
                _tell(messages, CUT_OFF)
                continue
            if result.stop == "max_tokens":
                await writer.paragraph("(That answer got too long; ask me for the rest.)")
            break
        if spent >= limits.max_cost_usd:
            events.emit("run.limit", {"limit": "spend", "used": spent,
                                      "max": limits.max_cost_usd,
                                      "text": "Lucy reached the cost limit for one message."})
            job.capped = True
            # this round's calls never run and its words were working notes (Round), so the
            # reply may have nothing in it yet: the note then stands alone
            await writer.paragraph(cap_words(plan.enforced, writer.text()))
            break
        events.state("running_tools", cycles, steps)
        outputs = []
        plan_id = new_id()
        listed = [{"id": f"s{steps + i + 1}", "op": call.name,
                   "family": cloud_tools.TITLES.get(call.name, ("", "other"))[1],
                   "title": cloud_tools.TITLES.get(call.name, (call.name, ""))[0], "note": None}
                  for i, call in enumerate(result.calls)]
        events.emit("plan.started", {"steps": listed}, plan=plan_id)
        started = time.monotonic()
        for call, card in zip(result.calls, listed, strict=True):
            steps += 1
            events.emit("step.started", {**card, "status": "running", "attempt": 1,
                                         "notices": [], "visual": {}},
                        plan=plan_id, step=card["id"])
            if call.problem:
                text, ok = json.dumps({"error": call.problem}), False
            else:
                text, ok = cloud_tools.run_tool(ctx, call.name, call.input)
            outputs.append((call, text, ok))
            notes.append(_note(call.name, call.input, text))
            count = _count_of(text)
            vis = _plain_visual(call.name, call.input, text) if ok else {}
            events.emit(f"step.{'completed' if ok else 'failed'}",
                        {**card, "family": card["family"] if vis else "other",
                         "status": "completed" if ok else "failed", "attempt": 1,
                         "count": count, "notices": [], "visual": vis,
                         "error": None if ok else _error_of(text)},
                        plan=plan_id, step=card["id"])
        events.emit("plan.completed", {"ok": all(ok for _c, _t, ok in outputs),
                                       "duration_ms": int((time.monotonic() - started) * 1000)},
                    plan=plan_id)
        if cycles == limits.max_cycles - 1 and outputs:
            # the next round is the last this message allows: say so, so it ends with an answer
            call, text, ok = outputs[-1]
            outputs[-1] = (call, text + LAST_ROUND, ok)
        messages += provider.results(result, outputs)
        events.state("evaluating", cycles, steps)
    return cycles, steps
