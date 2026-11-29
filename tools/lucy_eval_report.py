"""`results.json` and `report.md` for Lucy's evaluation: the person's words, Lucy's answers and
the run's numbers only. Nothing here holds a request header or a key."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import lucy_eval_gates as gates
from lucy_eval_metrics import by_run, passed, spread, summarise


def _show(value: Any, form: str = "{}") -> str:
    return "-" if value is None else form.format(value)


def numbers_table(numbers: dict[str, Any]) -> list[str]:
    rate, share = numbers.get("invalid_first_plan_rate"), numbers.get("cache_read_share")
    rows = [
        ("cases passed", f"{numbers['passes']} of {numbers['cases']}"),
        ("cost per case", f"median ${_show(numbers['cost_median'], '{:.4f}')}, mean "
                          f"${_show(numbers['cost_mean'], '{:.4f}')}, max "
                          f"${_show(numbers['cost_max'], '{:.4f}')} "
                          f"({numbers['cost_max_case']})"),
        ("median seconds per case", _show(numbers["seconds_median"], "{:.2f}")),
        ("model calls", f"{_show(numbers['model_calls'])} "
                        f"({_show(numbers['model_calls_per_case'], '{:.2f}')} per case)"),
        ("plans", f"{_show(numbers['plans'])} "
                  f"({_show(numbers['plans_per_case'], '{:.2f}')} per case)"),
        ("steps", f"{_show(numbers['steps'])} "
                  f"({_show(numbers['steps_per_case'], '{:.2f}')} per case, "
                  f"{_show(numbers['steps_per_plan'], '{:.2f}')} per plan that ran)"),
        ("invalid first plans", f"{_show(numbers['invalid_first_plans'])} of "
                                f"{_show(numbers['first_plans'])} turns that made a plan "
                                f"({_show(None if rate is None else 100 * rate, '{:.1f}')}%); "
                                f"invalid plans in all: {_show(numbers['invalid_plans'])}"),
        ("round-limit endings", f"{_show(numbers['round_limit'])} "
                                f"({_show(numbers['round_limit_invalid'])} after an invalid "
                                "plan)"),
        ("cache read share", _show(None if share is None else 100 * share, "{:.0f}%")),
    ]
    out = ["| number | value |", "| --- | --- |", *[f"| {a} | {b} |" for a, b in rows], ""]
    if numbers.get("ops"):
        out += ["Step names seen: " + ", ".join(f"{name} x{count}" for name, count
                                                 in numbers["ops"].items()) + ".", ""]
    if numbers.get("unknown_names"):
        out += ["Names in no alias group (place them in tests/lucy_eval/aliases.json): "
                + ", ".join(numbers["unknown_names"]) + ".", ""]
    for label, key in (("Ended at the round limit", "round_limit_cases"),
                       ("First plan invalid", "invalid_first_plan_cases")):
        if numbers.get(key):
            out += [f"{label}: " + ", ".join(numbers[key]) + ".", ""]
    return out


def path_words(path: dict | None) -> str:
    """Which of Lucy's paths a run took, in one line: what its flags asked for and why, and
    what its turns were really admitted on when that differs."""
    if not path:
        return "not recorded (a run from before the path was written down)"
    words = f"{path.get('asked')} ({path.get('why')})"
    ran = path.get("ran")
    if ran and ran not in (path.get("asked"), "none"):
        words += f", but the turns were admitted on: {ran}"
    return words


def render(meta: dict, results: list[dict]) -> str:
    numbers = meta.get("summary") or summarise(results)
    repeats = by_run(results)
    lines = [
        f"# Lucy evaluation: {meta['label']} ({meta['plan']}, {meta['model']})", "",
        f"{numbers['passes']} of {len(results)} cases pass. Spend ${meta['spend_usd']:.4f}; "
        f"{meta['tokens_in']} tokens in, {meta['tokens_out']} out; "
        f"{meta['seconds']:.0f} s. Prompt cache: {meta['cache_read']} tokens read, "
        f"{meta['cache_write']} written "
        f"({100 * meta['cache_read'] / max(1, meta['tokens_in']):.0f}% of input read from it).",
        "",
    ]
    lines += [f"Path: {path_words(meta.get('path'))}.", ""]
    variant = meta.get("variant")
    if variant:
        lines += [
            f"Variant: flags `{variant.get('flags') or '(none)'}`, plan dialect "
            f"`{variant.get('dialect') or '(unset)'}`, operation set "
            f"`{variant.get('ops') or '(unset)'}`. Prompt {meta.get('prompt_version')}, tool "
            f"schema {meta.get('tool_schema_version')}; pinned on the turns: prompt "
            f"{', '.join(meta.get('versions_seen', {}).get('prompt', [])) or '-'}, tool schema "
            f"{', '.join(meta.get('versions_seen', {}).get('tool_schema', [])) or '-'}.", ""]
    if meta.get("budget_stopped"):
        lines += [f"Stopped at the budget: {len(results)} of {meta.get('expected_cases')} "
                  "case runs were made.", ""]
    lines += ["## Numbers", "", *numbers_table(numbers)]
    if meta.get("gate"):
        lines += gates.markdown(meta["gate"])
    if len(repeats) > 1:
        found = meta.get("spread") or spread(results)
        lines += [
            f"## Repeats: {found['runs']}", "",
            "Passes per repeat: " + ", ".join(str(n) for n in found["passes"])
            + f" (worst {found['passes_min']}, median {found['passes_median']:g}, best "
            f"{found['passes_max']}). {found['always']} cases passed every time.", "",
        ]
        if found["sometimes"] or found["never"]:
            lines += ["| case | passed | rate |", "| --- | --- | --- |"]
            for name in [*found["never"], *found["sometimes"]]:
                entry = found["cases"][name]
                lines.append(f"| {name} | {entry['passes']} of {entry['runs']} | "
                             f"{100 * entry['rate']:.0f}% |")
            lines.append("")
    many = len(repeats) > 1
    lines += [
        "## Cases", "",
        "| case | kind | verdict | tools | calls | plans | steps | notes | $ | s |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        m = r.get("metrics") or {}
        tools = ", ".join(t["name"] or "?" for t in r["tools"]) or "-"
        notes = ", ".join(word for word, on in (
            ("invalid first plan", m.get("invalid_first_plans")),
            ("invalid plan", m.get("invalid_plans") and not m.get("invalid_first_plans")),
            ("round limit", m.get("round_limit")),
        ) if on) or "-"
        name = f"{r['id']} (run {r.get('run', 1)})" if many else r["id"]
        lines.append(f"| {name} | {r['kind']} | {r['verdict'][:140]} | {tools} | "
                     f"{_show(m.get('model_calls'))} | {_show(m.get('plans'))} | "
                     f"{_show(m.get('steps'))} | {notes} | "
                     f"{r['cost_usd']:.4f} | {r['seconds']} |")
    lines.append("")
    for r in results:
        if many and passed(r) and int(r.get("run") or 1) > 1:
            continue  # a repeat that passed again: its first answer is already shown
        title = f"## {r['id']} (run {r.get('run', 1)})" if many else f"## {r['id']}"
        lines += [title, "", *[f"> {t}" for t in r["turns"]], "",
                  r["answer"] or "(no answer)", ""]
        if r["proposal"]:
            p = r["proposal"]
            lines.append(f"Proposal ({p['kind']}, {p['minutes']} min): " + "; ".join(
                f"{s['title']} - {s['artist']}" for s in p["songs"]))
            lines.append("")
    return "\n".join(lines)


def write(folder: Path, meta: dict, results: list[dict],
          events: list[dict] | None = None) -> None:
    (folder / "results.json").write_text(json.dumps({"meta": meta, "results": results},
                                                    indent=2, ensure_ascii=False), "utf-8")
    (folder / "report.md").write_text(render(meta, results), "utf-8")
    if events is not None:
        # what the page itself was sent for each case, so a number can be checked by hand
        (folder / "events.json").write_text(json.dumps(events, ensure_ascii=False), "utf-8")
