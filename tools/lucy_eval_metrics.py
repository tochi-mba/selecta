"""What Lucy's evaluation reads from a conversation's event log and its settled runs.

Nothing here talks to the app or a model: every function takes the events the page itself gets
(`/api/lucy-cloud/conversations/{id}/events.json`) and the `ai_runs` rows, so a recorded run
can be read again and both of Cloud Lucy's paths are measured the same way.

Where each number comes from:

- model calls: `run.usage` events (one is written after every model call that answered). The
  `run.state` events with `state: "streaming"` and `cycles >= 1` count the calls that started;
  the two differ only when a call failed or timed out.
- plans: `plan.started` events, plus any plan that never started (see invalid plans).
- steps: `step.completed` and `step.failed` cards of plans that ran.
- invalid plan: a plan that ran no step because it was refused before running. Read, in this
  order, from an explicit mark (`invalid` on `plan.started` or `plan.completed`, `code:
  "invalid_plan"`, or a `plan.invalid` event); else a `plan.completed` with `ok: false` whose
  plan has no `step.started`, no `step.completed`, and only `step.failed` cards; else a model
  round that reached `evaluating` with no plan at all (local Lucy's shape: a plan that fails
  its schema writes no event). The last two are inferences; the mark makes it exact.
- round limit: a `run.limit` event with `limit: "cycles"`.
- cache read share: `cache_read_tokens` over `tokens_in` of the settled `ai_runs` rows
  (`tokens_in` counts every input token, cached or not). `run.usage` carries no cache tokens.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALIASES = Path(__file__).resolve().parents[1] / "tests" / "lucy_eval" / "aliases.json"
STEP_RAN = ("step.completed", "step.failed")
STEP_ENDED = (*STEP_RAN, "step.skipped", "step.cancelled")


# Aliases -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Aliases:
    version: int
    groups: dict[str, frozenset[str]]
    ungrouped: frozenset[str]

    def names(self, asked: Iterable[str]) -> set[str]:
        """Every step name that counts as one of the tools a case names."""
        found: set[str] = set()
        for name in asked:
            found |= self.groups.get(name, frozenset({name}))
        return found

    def known(self, name: str) -> bool:
        return name in self.ungrouped or any(name in group for group in self.groups.values())


def load_aliases(path: Path = ALIASES) -> Aliases:
    data = json.loads(Path(path).read_text("utf-8"))
    groups = {name: frozenset(names) for name, names in data["groups"].items()}
    for name, names in groups.items():
        if name not in names:
            raise ValueError(f"aliases: the group {name!r} must hold its own name")
        other = sorted((names - {name}) & set(groups))
        if other:
            raise ValueError(f"aliases: the group {name!r} holds another group's name: {other}")
    return Aliases(int(data.get("version", 0)), groups, frozenset(data.get("ungrouped", [])))


# One conversation's events -----------------------------------------------------------------


def turns_of(events: list[dict]) -> list[str]:
    """The turns in the log, in the order they began."""
    seen: list[str] = []
    for event in events:
        turn = event.get("turn")
        if turn and turn not in seen:
            seen.append(turn)
    return seen


def step_cards(events: list[dict], turn: str | None) -> list[dict[str, Any]]:
    """The tools one turn called: every step card that completed or failed, by its `op`."""
    return [
        {"name": e["payload"].get("op"), "ok": e["type"] == "step.completed",
         "count": e["payload"].get("count"), "error": e["payload"].get("error")}
        for e in events
        if e["type"] in STEP_RAN and e["turn"] == turn
    ]


def _marked(payload: dict) -> bool | None:
    if "invalid" in payload:
        return bool(payload["invalid"])
    if payload.get("code") == "invalid_plan":
        return True
    return None


def _invalid(plan: dict) -> bool:
    if plan["marked"] is not None:
        return plan["marked"]
    if plan["ok"] is not False or plan["started"]:
        return False
    return not any(count for kind, count in plan["ended"].items() if kind != "step.failed")


def read_turn(events: list[dict]) -> dict[str, Any]:
    """One turn's numbers from its own events, in order."""
    started = answered = 0
    plans: list[dict] = []
    by_id: dict[str, dict] = {}
    current: dict | None = None
    in_round, planned = False, True
    round_limit = False

    def plan_for(event: dict, marked: bool | None = None) -> dict:
        key = event.get("plan")
        plan = by_id.get(key) if key else None
        if plan is None:
            plan = {"ok": None, "marked": marked, "started": 0, "ended": Counter(), "ops": []}
            plans.append(plan)
            if key:
                by_id[key] = plan
        return plan

    for event in events:
        kind = event.get("type") or ""
        payload = event.get("payload") or {}
        if kind == "run.state":
            state = payload.get("state")
            if state == "streaming" and int(payload.get("cycles") or 0) >= 1:
                started += 1
                in_round, planned = True, False
            elif state == "evaluating" and in_round and not planned:
                # the model asked for work and no plan ran: refused before it started
                plans.append({"ok": False, "marked": True, "started": 0, "ended": Counter(),
                              "ops": []})
                planned = True
        elif kind == "run.usage":
            answered += 1
        elif kind == "run.limit":
            if payload.get("limit") == "cycles":
                round_limit = True
            elif payload.get("limit") == "steps":
                planned = True  # a plan refused for its size, not for its shape
        elif kind == "plan.started":
            current = plan_for(event, _marked(payload))
            planned = True
        elif kind == "plan.invalid":
            plan = plan_for(event)
            plan["marked"], plan["ok"] = True, False
            planned = True
        elif kind == "plan.completed":
            plan = by_id.get(event.get("plan") or "") or current or plan_for(event)
            plan["ok"] = payload.get("ok")
            if _marked(payload) is not None:
                plan["marked"] = _marked(payload)
            current = None
        elif kind.startswith("step."):
            plan = by_id.get(event.get("plan") or "") or current
            if plan is None:
                plan = current = plan_for(event)
            if kind == "step.started":
                plan["started"] += 1
            elif kind in STEP_ENDED:
                plan["ended"][kind] += 1
                if kind in STEP_RAN:
                    plan["ops"].append(payload.get("op") or "?")
    ran = [plan for plan in plans if not _invalid(plan)]
    invalid = len(plans) - len(ran)
    return {
        "model_calls": answered,
        "model_calls_started": started,
        "plans": len(plans),
        "invalid_plans": invalid,
        "first_plan_invalid": _invalid(plans[0]) if plans else None,
        "steps": sum(p["ended"]["step.completed"] + p["ended"]["step.failed"] for p in ran),
        "steps_failed": sum(p["ended"]["step.failed"] for p in ran),
        "steps_not_run": sum(p["ended"]["step.skipped"] + p["ended"]["step.cancelled"]
                             for p in ran),
        "round_limit": round_limit,
        "ops": [op for p in ran for op in p["ops"]],
    }


def cache_share(runs: list[dict]) -> float | None:
    """Of every input token the case's turns sent, the share read from the prompt cache."""
    tokens_in = sum(int(r.get("tokens_in") or 0) for r in runs)
    if not tokens_in:
        return None
    return round(sum(int(r.get("cache_read_tokens") or 0) for r in runs) / tokens_in, 4)


def case_metrics(events: list[dict], runs: list[dict]) -> dict[str, Any]:
    """One case's numbers: every turn of its conversation, added up."""
    turns = [read_turn([e for e in events if e.get("turn") == turn]) for turn in turns_of(events)]
    ops = Counter(op for turn in turns for op in turn["ops"])
    return {
        "model_calls": sum(t["model_calls"] for t in turns),
        "model_calls_started": sum(t["model_calls_started"] for t in turns),
        "plans": sum(t["plans"] for t in turns),
        "steps": sum(t["steps"] for t in turns),
        "steps_failed": sum(t["steps_failed"] for t in turns),
        "steps_not_run": sum(t["steps_not_run"] for t in turns),
        "invalid_plans": sum(t["invalid_plans"] for t in turns),
        "first_plans": sum(1 for t in turns if t["first_plan_invalid"] is not None),
        "invalid_first_plans": sum(1 for t in turns if t["first_plan_invalid"]),
        "round_limit": sum(1 for t in turns if t["round_limit"]),
        "round_limit_invalid": sum(1 for t in turns if t["round_limit"] and t["invalid_plans"]),
        "cache_read_share": cache_share(runs),
        "ops": dict(sorted(ops.items())),
    }


# A whole run of the set --------------------------------------------------------------------


def passed(result: dict) -> bool:
    return result.get("verdict") == "pass"


def by_run(results: list[dict]) -> dict[int, list[dict]]:
    """The results of each repeat of the set (`--runs`), by its number."""
    runs: dict[int, list[dict]] = {}
    for result in results:
        runs.setdefault(int(result.get("run") or 1), []).append(result)
    return dict(sorted(runs.items()))


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 6) if values else None


def _median(values: list[float]) -> float | None:
    return round(float(statistics.median(values)), 6) if values else None


def summarise(results: list[dict], aliases: Aliases | None = None) -> dict[str, Any]:
    """The numbers for a list of case results (one repeat, or every repeat together). A result
    with no `metrics` (written by the runner before it counted them) leaves those numbers
    `None`, never zero."""
    costs = [float(r.get("cost_usd") or 0) for r in results]
    seconds = [float(r.get("seconds") or 0) for r in results]
    measured = [r["metrics"] for r in results if r.get("metrics")]
    whole = bool(results) and len(measured) == len(results)

    def total(key: str) -> int | None:
        return sum(int(m.get(key) or 0) for m in measured) if whole else None

    def each(key: str) -> float | None:
        return round(total(key) / len(results), 4) if whole else None

    rows = [row for r in results for row in r.get("runs") or []]
    dearest = max(results, key=lambda r: float(r.get("cost_usd") or 0), default=None)
    ops = Counter()
    for m in measured:
        ops.update(m.get("ops") or {})
    seen = sorted({t.get("name") or "?" for r in results for t in r.get("tools") or []}
                  | set(ops))
    first, bad_first = total("first_plans"), total("invalid_first_plans")
    plans, invalid = total("plans"), total("invalid_plans")
    return {
        "cases": len(results),
        "passes": sum(1 for r in results if passed(r)),
        "failed": [r["id"] for r in results if not passed(r)],
        "cost_total": round(sum(costs), 6),
        "cost_mean": _mean(costs),
        "cost_median": _median(costs),
        "cost_max": round(max(costs), 6) if costs else None,
        "cost_max_case": dearest["id"] if dearest else None,
        "seconds_median": _median(seconds),
        "seconds_max": max(seconds) if seconds else None,
        "model_calls": total("model_calls"),
        "model_calls_per_case": each("model_calls"),
        "plans": plans,
        "plans_per_case": each("plans"),
        "steps": total("steps"),
        "steps_per_case": each("steps"),
        "steps_per_plan": (round(total("steps") / (plans - invalid), 4)
                           if whole and plans - invalid else None),
        "invalid_plans": invalid,
        "first_plans": first,
        "invalid_first_plans": bad_first,
        "invalid_first_plan_rate": (round(bad_first / first, 4) if first else 0.0)
        if whole else None,
        "round_limit": total("round_limit"),
        "round_limit_invalid": total("round_limit_invalid"),
        "round_limit_cases": [r["id"] for r in results
                              if (r.get("metrics") or {}).get("round_limit")],
        "invalid_first_plan_cases": [r["id"] for r in results
                                     if (r.get("metrics") or {}).get("invalid_first_plans")],
        "tokens_in": sum(int(row.get("tokens_in") or 0) for row in rows),
        "tokens_out": sum(int(row.get("tokens_out") or 0) for row in rows),
        "cache_read": sum(int(row.get("cache_read_tokens") or 0) for row in rows),
        "cache_write": sum(int(row.get("cache_write_tokens") or 0) for row in rows),
        "cache_read_share": cache_share(rows),
        "ops": dict(sorted(ops.items())),
        "unknown_names": [n for n in seen if aliases is not None and not aliases.known(n)],
    }


def spread(results: list[dict]) -> dict[str, Any]:
    """Across the repeats of the set: how many passed each time, and each case's pass rate."""
    runs = by_run(results)
    passes = [sum(1 for r in found if passed(r)) for found in runs.values()]
    cases: dict[str, dict[str, Any]] = {}
    for result in results:
        entry = cases.setdefault(result["id"], {"runs": 0, "passes": 0})
        entry["runs"] += 1
        entry["passes"] += 1 if passed(result) else 0
    for entry in cases.values():
        entry["rate"] = round(entry["passes"] / entry["runs"], 4)
    return {
        "runs": len(runs),
        "passes": passes,
        "passes_min": min(passes, default=0),
        "passes_median": float(statistics.median(passes)) if passes else 0.0,
        "passes_max": max(passes, default=0),
        "always": sum(1 for e in cases.values() if e["passes"] == e["runs"]),
        "never": sorted(i for i, e in cases.items() if e["passes"] == 0),
        "sometimes": sorted(i for i, e in cases.items() if 0 < e["passes"] < e["runs"]),
        "cases": cases,
    }


def summary_line(numbers: dict[str, Any]) -> str:
    """The run's numbers in one line, for the last thing the runner prints."""
    def show(value: Any, form: str = "{}") -> str:
        return "?" if value is None else form.format(value)

    rate = numbers.get("invalid_first_plan_rate")
    share = numbers.get("cache_read_share")
    return (
        f"model calls/case {show(numbers.get('model_calls_per_case'), '{:.2f}')}, "
        f"plans/case {show(numbers.get('plans_per_case'), '{:.2f}')}, "
        f"steps/case {show(numbers.get('steps_per_case'), '{:.2f}')}, "
        f"invalid first plans {show(numbers.get('invalid_first_plans'))}/"
        f"{show(numbers.get('first_plans'))}"
        f" ({show(None if rate is None else 100 * rate, '{:.1f}')}%), "
        f"round-limit endings {show(numbers.get('round_limit'))}"
        f" ({show(numbers.get('round_limit_invalid'))} after an invalid plan), "
        f"cache read {show(None if share is None else 100 * share, '{:.0f}')}%, "
        f"cost/case median ${show(numbers.get('cost_median'), '{:.4f}')}"
        f" mean ${show(numbers.get('cost_mean'), '{:.4f}')}"
        f" max ${show(numbers.get('cost_max'), '{:.4f}')}, "
        f"median {show(numbers.get('seconds_median'), '{:.1f}')} s"
    )
