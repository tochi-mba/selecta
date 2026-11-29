"""The go or no-go gates for Lucy's evaluation: one run's results against a baseline's.

`judge` takes two lists of case results (as `results.json` holds them, every repeat together)
and answers one row per gate, each PASS, FAIL or NO DATA, and one verdict for them all. The
limits are the programme's, per plan, and every one can be set from the command line.

How each gate is read:

- passes: cases that passed in a repeat of the set; with several repeats, the median repeat
  (or the worst, `--gate-passes-of min`). The limit is a count of the whole set.
- cost per case: the median over every case of every repeat (`--gate-cost-of mean` for the
  mean); the dearest case is the maximum.
- model calls per case and median seconds are compared with the baseline over the cases both
  ran, so a set that changed between the two is still a fair comparison.
- invalid first plans: turns whose first plan was invalid, over turns that made a plan.
- round-limit endings after an invalid plan: turns that ended at the round limit and had an
  invalid plan in them. None is allowed.
"""

from __future__ import annotations

import argparse
from typing import Any

from lucy_eval_metrics import spread, summarise

LIMITS: dict[str, dict[str, float | None]] = {
    "free": {"min_pass": 70, "cost": 0.0010, "max_case_cost": 0.005, "invalid_pct": 5.0,
             "calls_drop_pct": None},
    "standard": {"min_pass": 70, "cost": 0.0110, "max_case_cost": None, "invalid_pct": 2.0,
                 "calls_drop_pct": 15.0},
    "premium": {"min_pass": 67, "cost": 0.0275, "max_case_cost": None, "invalid_pct": 2.0,
                "calls_drop_pct": 15.0},
}
PASS, FAIL, NO_DATA, SHOWN = "PASS", "FAIL", "NO DATA", "-"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("gate limits (defaults are the plan's)")
    group.add_argument("--gate-min-pass", type=int, default=None,
                       help="cases that must pass (70 on free and standard, 67 on premium)")
    group.add_argument("--gate-cost", type=float, default=None,
                       help="dollars per case at most (0.0010, 0.0110, 0.0275)")
    group.add_argument("--gate-max-case-cost", type=float, default=None,
                       help="dollars for the dearest case at most (0.005 on free; none else)")
    group.add_argument("--gate-invalid-pct", type=float, default=None,
                       help="invalid first plans at most, percent (5 on free, 2 elsewhere)")
    group.add_argument("--gate-calls-drop-pct", type=float, default=None,
                       help="model calls per case must fall by at least this percent "
                            "(15 on standard and premium; not gated on free)")
    group.add_argument("--gate-seconds-slack-pct", type=float, default=0.0,
                       help="how far median seconds may exceed the baseline's, percent")
    group.add_argument("--gate-passes-of", choices=["median", "min"], default="median",
                       help="with several repeats: gate the median repeat or the worst")
    group.add_argument("--gate-cost-of", choices=["median", "mean"], default="median",
                       help="gate the median cost per case or the mean")


def limits_for(plan: str, args: argparse.Namespace | None = None) -> dict[str, Any]:
    limits: dict[str, Any] = {**LIMITS[plan], "seconds_slack_pct": 0.0, "passes_of": "median",
                              "cost_of": "median"}
    if args is None:
        return limits
    for key in ("min_pass", "cost", "max_case_cost", "invalid_pct", "calls_drop_pct"):
        given = getattr(args, f"gate_{key}", None)
        if given is not None:
            limits[key] = given
    limits["seconds_slack_pct"] = args.gate_seconds_slack_pct
    limits["passes_of"] = args.gate_passes_of
    limits["cost_of"] = args.gate_cost_of
    return limits


def _row(gate: str, value: str, baseline: str, need: str, verdict: str) -> dict[str, str]:
    return {"gate": gate, "value": value, "baseline": baseline, "need": need,
            "verdict": verdict}


def _money(value: float | None) -> str:
    return "?" if value is None else f"${value:.4f}"


def _number(value: float | None, form: str = "{:.2f}") -> str:
    return "?" if value is None else form.format(value)


def _passes(results: list[dict], of: str) -> tuple[float, str]:
    found = spread(results)
    value = found["passes_min"] if of == "min" else found["passes_median"]
    listed = ", ".join(str(n) for n in found["passes"])
    shown = f"{value:g}" + (f" ({of} of {listed})" if found["runs"] > 1 else "")
    return value, shown


def judge(candidate: list[dict], baseline: list[dict], plan: str,
          limits: dict[str, Any] | None = None, *, expected: int | None = None,
          baseline_label: str = "baseline") -> dict[str, Any]:
    """Every gate for `candidate` against `baseline`. `expected` is how many case results the
    candidate should hold (cases times repeats); fewer means it stopped early."""
    limits = limits or limits_for(plan)
    ours, theirs = summarise(candidate), summarise(baseline)
    both = {r["id"] for r in candidate} & {r["id"] for r in baseline}
    ours_both = summarise([r for r in candidate if r["id"] in both])
    theirs_both = summarise([r for r in baseline if r["id"] in both])
    rows: list[dict[str, str]] = []

    if expected is not None and len(candidate) < expected:
        rows.append(_row("whole set ran", f"{len(candidate)} of {expected}", "",
                         "every case", FAIL))

    value, shown = _passes(candidate, limits["passes_of"])
    _theirs, their_shown = _passes(baseline, limits["passes_of"]) if baseline else (0, "?")
    cases_each = len(candidate) // max(1, spread(candidate)["runs"])
    rows.append(_row("passes", f"{shown} of {cases_each}", their_shown,
                     f">= {limits['min_pass']:g}",
                     PASS if value >= limits["min_pass"] else FAIL))

    key = "cost_mean" if limits["cost_of"] == "mean" else "cost_median"
    cost = ours[key]
    rows.append(_row(
        f"cost per case ({limits['cost_of']})",
        f"{_money(cost)} (median {_money(ours['cost_median'])}, mean "
        f"{_money(ours['cost_mean'])})",
        _money(theirs[key]), f"<= {_money(limits['cost'])}",
        NO_DATA if cost is None else PASS if cost <= limits["cost"] else FAIL))
    top = ours["cost_max"]
    cap = limits["max_case_cost"]
    rows.append(_row(
        "dearest case", f"{_money(top)} ({ours['cost_max_case']})", _money(theirs["cost_max"]),
        "not gated" if cap is None else f"<= {_money(cap)}",
        SHOWN if cap is None else NO_DATA if top is None else PASS if top <= cap else FAIL))

    calls, before = ours_both["model_calls_per_case"], theirs_both["model_calls_per_case"]
    change = None if calls is None or not before else round(100 * (calls - before) / before, 2)
    drop = limits["calls_drop_pct"]
    if drop is None:
        verdict = SHOWN
    elif change is None:
        verdict = NO_DATA
    else:
        verdict = PASS if change <= -drop else FAIL
    rows.append(_row(
        "model calls per case",
        f"{_number(calls)} ({_number(change, '{:+.1f}')}% against baseline, {len(both)} "
        "shared cases)",
        _number(before), "not gated" if drop is None else f"down >= {drop:g}%", verdict))

    rate = ours["invalid_first_plan_rate"]
    rows.append(_row(
        "invalid first plans",
        f"{_number(ours['invalid_first_plans'], '{}')} of "
        f"{_number(ours['first_plans'], '{}')} "
        f"({_number(None if rate is None else 100 * rate, '{:.1f}')}%)",
        _number(None if theirs["invalid_first_plan_rate"] is None
                else 100 * theirs["invalid_first_plan_rate"], "{:.1f}%"),
        f"<= {limits['invalid_pct']:g}%",
        NO_DATA if rate is None else PASS if 100 * rate <= limits["invalid_pct"] else FAIL))

    stuck = ours["round_limit_invalid"]
    rows.append(_row(
        "round-limit endings after an invalid plan",
        f"{_number(stuck, '{}')} (round-limit endings in all: "
        f"{_number(ours['round_limit'], '{}')})",
        _number(theirs["round_limit"], "{}") + " in all", "0",
        NO_DATA if stuck is None else PASS if stuck == 0 else FAIL))

    seconds, was = ours_both["seconds_median"], theirs_both["seconds_median"]
    slack = limits["seconds_slack_pct"]
    allowed = None if was is None else was * (1 + slack / 100)
    rows.append(_row(
        "median seconds", f"{_number(seconds)} ({len(both)} shared cases)", _number(was),
        "<= baseline" + (f" + {slack:g}%" if slack else ""),
        NO_DATA if seconds is None or allowed is None
        else PASS if seconds <= allowed else FAIL))

    failed = [row["gate"] for row in rows if row["verdict"] in {FAIL, NO_DATA}]
    return {"plan": plan, "baseline": baseline_label, "limits": limits, "rows": rows,
            "failed": failed, "verdict": FAIL if failed else PASS,
            "shared_cases": len(both), "candidate": ours, "baseline_numbers": theirs}


def lines(found: dict[str, Any]) -> list[str]:
    """The gates as plain lines, for the terminal."""
    out = [f"Gates on {found['plan']} against {found['baseline']}: {found['verdict']}"]
    for row in found["rows"]:
        out.append(f"  {row['verdict']:<8} {row['gate']}: {row['value']}; baseline "
                   f"{row['baseline'] or '-'}; needs {row['need']}")
    return out


def markdown(found: dict[str, Any]) -> list[str]:
    """The gates as a table, for `report.md`."""
    out = [f"## Gates on {found['plan']} against {found['baseline']}: {found['verdict']}", "",
           "| gate | this run | baseline | needs | verdict |", "| --- | --- | --- | --- | --- |"]
    out += [f"| {r['gate']} | {r['value']} | {r['baseline'] or '-'} | {r['need']} | "
            f"{r['verdict']} |" for r in found["rows"]]
    return [*out, ""]
