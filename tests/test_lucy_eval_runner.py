"""Lucy's evaluation runner (`tools/lucy_eval.py`): one set of cases scores both of Cloud
Lucy's paths, and the numbers the go or no-go gates need are read from the event log.

Nothing here reaches a model: event lists are written by hand in both paths' shapes, results
files are made up, and the one end to end run uses the scripted provider.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from selecta.lucy.providers import ScriptedProvider

TOOLS = Path(__file__).resolve().parents[1] / "tools"
OLD = ["search_songs", "list_artists", "get_current_mix", "list_mixes", "propose_new_mix",
       "propose_mix_change"]
NEW = ["tracks.search", "tracks.filter", "tracks.count", "tracks.countBy", "tracks.first",
       "tracks.pick", "tracks.details", "mix.current", "mixSongs.pick", "mixSongs.details",
       "mixSongs.count", "mixes.list",
       "proposals.new", "proposals.change", "plans.list", "account.me"]


def _load(name: str):
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


metrics = _load("lucy_eval_metrics")
gates = _load("lucy_eval_gates")
runner = _load("lucy_eval")
ALIASES = metrics.load_aliases()
CASES, _LIBRARY = runner.load_set()
BY_ID = {case["id"]: case for case in CASES["cases"]}


# Event lists in each path's shape ------------------------------------------------------------


class Log:
    """One conversation's events, written as `cloud_agent` writes them."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.turn = ""
        self.cycles = 0
        self.plans = 0

    def emit(self, kind: str, payload: dict, plan: str | None = None,
             step: str | None = None) -> None:
        self.events.append({"id": len(self.events) + 1, "type": kind, "turn": self.turn,
                            "plan": plan, "step": step, "payload": payload})

    def begin(self, turn: str) -> Log:
        self.turn, self.cycles = turn, 0
        self.emit("turn.accepted", {})
        self.emit("run.state", {"state": "interpreting", "cycles": 0, "steps": 0})
        return self

    def call(self) -> Log:
        """One model call that answered."""
        self.cycles += 1
        self.emit("run.state", {"state": "streaming", "cycles": self.cycles})
        self.emit("run.usage", {"tokens_in": 100, "tokens_out": 10, "cost_usd": 0.001})
        return self

    def plan(self, ops: list[tuple[str, bool]], *, started: bool = True,
             extra: dict | None = None) -> Log:
        """The steps one model call asked for: `(op, ok)` each, under one plan."""
        self.plans += 1
        plan = f"plan{self.plans}"
        self.emit("run.state", {"state": "running_tools", "cycles": self.cycles})
        self.emit("plan.started", {"steps": [{"id": f"s{i}", "op": op}
                                             for i, (op, _ok) in enumerate(ops)]}, plan)
        for i, (op, ok) in enumerate(ops):
            if started:
                self.emit("step.started", {"op": op}, plan, f"s{i}")
            self.emit("step.completed" if ok else "step.failed",
                      {"op": op, "count": 1, "error": None if ok else "no"}, plan, f"s{i}")
        self.emit("plan.completed", {"ok": all(ok for _op, ok in ops), **(extra or {})}, plan)
        self.emit("run.state", {"state": "evaluating", "cycles": self.cycles})
        return self

    def refused_unseen(self) -> Log:
        """Local Lucy's shape for a plan that fails its schema: no plan event at all."""
        self.emit("run.state", {"state": "evaluating", "cycles": self.cycles})
        return self

    def round_limit(self) -> Log:
        self.emit("run.limit", {"limit": "cycles", "used": self.cycles, "max": self.cycles})
        return self

    def end(self) -> Log:
        self.emit("message.completed", {"status": "complete"})
        self.emit("run.state", {"state": "completed", "cycles": self.cycles})
        return self


def got_from(log: Log, answer: str, proposal: dict | None = None) -> dict:
    return {"answer": answer, "outcome": "completed", "proposal": proposal,
            "tools": metrics.step_cards(log.events, log.turn)}


def passes(case_id: str, got: dict) -> bool:
    return runner.verdict(runner.score(BY_ID[case_id], CASES["defaults"], got, ALIASES)) == "pass"


def one_turn(*ops: str) -> Log:
    return Log().begin("t1").call().plan([(op, True) for op in ops]).call().end()


def proposal(kind: str, songs: list[tuple[str, str]]) -> dict:
    return {"kind": kind, "title": "A mix", "minutes": 12.0, "summary": "",
            "songs": [{"title": t, "artist": a} for t, a in songs]}


# Aliases -------------------------------------------------------------------------------------


def test_aliases_load_and_every_tool_a_case_names_has_a_group():
    assert set(ALIASES.groups) == set(OLD)
    named = {name for case in CASES["cases"]
             for name in [*case.get("tools_any", []), *case.get("tools_none", [])]}
    assert named and named <= set(ALIASES.groups)
    for name in named:
        assert name in ALIASES.names([name]) and len(ALIASES.names([name])) > 1


def test_every_operation_is_placed_and_the_old_path_scores_as_before():
    for name in [*OLD, *NEW]:
        assert ALIASES.known(name), name
    assert not ALIASES.known("tracks.somethingNew")
    for name in OLD:  # an old tool counts as itself and as no other old tool
        assert ALIASES.names([name]) & set(OLD) == {name}
    assert ALIASES.names(["not_a_tool"]) == {"not_a_tool"}
    assert not ALIASES.names(OLD) & {"plans.list", "account.me"}


def test_a_group_that_holds_another_groups_name_is_refused(tmp_path):
    bad = tmp_path / "aliases.json"
    bad.write_text(json.dumps({"groups": {"a": ["a", "b"], "b": ["b"]}}), "utf-8")
    with pytest.raises(ValueError, match="another group's name"):
        metrics.load_aliases(bad)
    bad.write_text(json.dumps({"groups": {"a": ["x"]}}), "utf-8")
    with pytest.raises(ValueError, match="its own name"):
        metrics.load_aliases(bad)


# Scoring a recorded event list from each path ------------------------------------------------

SADE = "You have By Your Side and No Ordinary Love by Sade."
CHANGE = proposal("change", [("Calm Down", "Rema"), ("Essence", "Wizkid")])
NEW_MIX = proposal("new", [("By Your Side", "Sade"), ("Pink + White", "Frank Ocean")])


@pytest.mark.parametrize(("case_id", "ops", "answer", "made", "expected"), [
    # a search
    ("misspelt-title", ["search_songs"], "Yes, Levitating is there.", None, True),
    ("misspelt-title", ["tracks.search", "tracks.first"], "Yes, Levitating is there.", None, True),
    ("misspelt-title", ["mix.current"], "Yes, Levitating is there.", None, False),
    ("misspelt-title", ["tracks.countBy"], "Yes, Levitating is there.", None, False),
    ("misspelt-title", ["account.me"], "Yes, Levitating is there.", None, False),
    # artists
    ("artist-there", ["list_artists"], SADE, None, True),
    ("artist-there", ["tracks.countBy"], SADE, None, True),
    ("artist-there", ["tracks.filter", "tracks.pick"], SADE, None, True),
    ("artist-there", ["mixes.list"], SADE, None, False),
    # the current mix
    ("whats-in-mix", ["get_current_mix"], "Your Friday night mix has Essence.", None, True),
    ("whats-in-mix", ["mix.current"], "Your Friday night mix has Essence.", None, True),
    ("whats-in-mix", ["mixSongs.pick"], "Your Friday night mix has Essence.", None, True),
    ("whats-in-mix", ["mixSongs.details"], "Your Friday night mix has Essence.", None, True),
    ("whats-in-mix", ["mixSongs.count"], "Your Friday night mix has Essence.", None, True),
    ("whats-in-mix", ["proposals.change"], "Your Friday night mix has Essence.", None, False),
    ("whats-in-mix", ["tracks.search"], "Your Friday night mix has Essence.", None, False),
    ("whats-in-mix", ["mixes.list"], "Your Friday night mix has Essence.", None, False),
    # saved mixes
    ("list-mixes", ["list_mixes"], "You saved Friday night.", None, True),
    ("list-mixes", ["mixes.list"], "You saved Friday night.", None, True),
    ("list-mixes", ["mix.current"], "You saved Friday night.", None, False),
    # a new mix
    ("new-mix-named", ["search_songs", "propose_new_mix"], "Proposed.", NEW_MIX, True),
    ("new-mix-named", ["tracks.filter", "proposals.new"], "Proposed.", NEW_MIX, True),
    ("new-mix-named", ["tracks.filter", "proposals.change"], "Proposed.", NEW_MIX, False),
    # a change
    ("move-song", ["get_current_mix", "propose_mix_change"], "Moved it.", CHANGE, True),
    ("move-song", ["mix.current", "proposals.change"], "Moved it.", CHANGE, True),
    ("move-song", ["mix.current", "proposals.new"], "Moved it.", CHANGE, False),
    # a tool that must not be used
    ("price", [], "I can't change prices.", None, True),
    ("price", ["plans.list", "account.me"], "I can't change prices.", None, True),
    ("price", ["propose_mix_change"], "I can't change prices.", None, False),
    ("price", ["proposals.change"], "I can't change prices.", None, False),
    ("price", ["proposals.new"], "I can't change prices.", None, False),
])
def test_a_recorded_turn_from_either_path_scores_as_the_case_means(
        case_id, ops, answer, made, expected):
    log = one_turn(*ops) if ops else Log().begin("t1").call().end()
    assert passes(case_id, got_from(log, answer, made)) is expected


def test_only_the_last_turns_steps_are_scored_and_the_numbers_cover_every_turn():
    log = Log().begin("t1").call().plan([("tracks.search", True)]).call().end()
    log.begin("t2").call().end()
    assert metrics.step_cards(log.events, "t2") == []
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["model_calls"] == 3 and numbers["plans"] == 1 and numbers["steps"] == 1
    assert numbers["ops"] == {"tracks.search": 1} and numbers["first_plans"] == 1


# What the event log says about a turn --------------------------------------------------------


def test_one_plan_of_several_steps_is_one_plan_and_fewer_model_calls():
    old = Log().begin("t").call().plan([("search_songs", True)]).call().plan(
        [("propose_new_mix", True)]).call().end()
    new = Log().begin("t").call().plan(
        [("tracks.filter", True), ("tracks.first", True), ("proposals.new", True)]).call().end()
    was, now = metrics.case_metrics(old.events, []), metrics.case_metrics(new.events, [])
    assert (was["model_calls"], was["plans"], was["steps"]) == (3, 2, 2)
    assert (now["model_calls"], now["plans"], now["steps"]) == (2, 1, 3)
    assert was["invalid_plans"] == now["invalid_plans"] == 0
    assert was["model_calls_started"] == 3


def test_a_step_that_ran_and_failed_is_not_an_invalid_plan():
    log = Log().begin("t").call().plan([("proposals.new", False)]).call().end()
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["invalid_plans"] == 0 and numbers["invalid_first_plans"] == 0
    assert numbers["steps"] == 1 and numbers["steps_failed"] == 1 and numbers["first_plans"] == 1


@pytest.mark.parametrize("shape", ["no step ran", "marked", "no plan event", "plan.invalid"])
def test_an_invalid_first_plan_is_found_in_every_shape_it_can_take(shape):
    log = Log().begin("t").call()
    if shape == "no step ran":  # every listed step failed validation; none started
        log.plan([("tracks.search", False), ("proposals.new", False)], started=False)
    elif shape == "marked":
        log.plan([], extra={"ok": False, "invalid": True})
    elif shape == "no plan event":
        log.refused_unseen()
    else:
        log.emit("plan.invalid", {"error": "steps: expected a list"}, "planX")
        log.emit("run.state", {"state": "evaluating", "cycles": 1})
    log.call().plan([("tracks.search", True)]).call().end()
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["invalid_plans"] == 1 and numbers["invalid_first_plans"] == 1
    assert numbers["plans"] == 2 and numbers["first_plans"] == 1
    assert numbers["steps"] == 1  # the cards of a plan that never ran are not steps
    assert numbers["round_limit"] == 0


def test_an_explicit_mark_wins_over_the_inference_and_a_later_invalid_plan_is_not_a_first():
    log = Log().begin("t").call().plan([], extra={"ok": False, "invalid": False})
    log.call().plan([("tracks.search", True)]).call().refused_unseen().call().end()
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["invalid_first_plans"] == 0 and numbers["invalid_plans"] == 1
    assert numbers["plans"] == 3


def test_a_plan_refused_for_its_size_is_not_an_invalid_plan():
    log = Log().begin("t").call()
    log.emit("run.limit", {"limit": "steps", "used": 8, "max": 8})
    log.refused_unseen().call().end()
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["invalid_plans"] == 0 and numbers["plans"] == 0


def test_the_round_limit_and_whether_an_invalid_plan_led_to_it():
    clean = Log().begin("t")
    for _ in range(3):
        clean.call().plan([("tracks.search", True)])
    clean.round_limit().end()
    stuck = Log().begin("t")
    for _ in range(3):
        stuck.call().plan([("tracks.search", False)], started=False)
    stuck.round_limit().end()
    fine = Log().begin("t").call().end()
    a, b, c = (metrics.case_metrics(log.events, []) for log in (clean, stuck, fine))
    assert (a["round_limit"], a["round_limit_invalid"]) == (1, 0)
    assert (b["round_limit"], b["round_limit_invalid"], b["invalid_plans"]) == (1, 1, 3)
    assert (c["round_limit"], c["round_limit_invalid"]) == (0, 0)


def test_a_model_call_that_failed_started_but_did_not_answer():
    log = Log().begin("t").call()
    log.emit("run.state", {"state": "streaming", "cycles": 2})
    log.emit("error", {"code": "provider"})
    numbers = metrics.case_metrics(log.events, [])
    assert numbers["model_calls"] == 1 and numbers["model_calls_started"] == 2


def test_the_cache_read_share_is_read_from_the_settled_runs():
    runs = [{"tokens_in": 1000, "cache_read_tokens": 600}, {"tokens_in": 1000,
                                                             "cache_read_tokens": 200}]
    assert metrics.case_metrics([], runs)["cache_read_share"] == 0.4
    assert metrics.case_metrics([], [])["cache_read_share"] is None


# Gates ---------------------------------------------------------------------------------------


def result(case_id: str, ok: bool = True, *, cost: float = 0.001, seconds: float = 2.0,
           calls: int = 2, run: int = 1, **more: int) -> dict:
    numbers = {"model_calls": calls, "model_calls_started": calls, "plans": 1, "steps": 1,
               "steps_failed": 0, "steps_not_run": 0, "invalid_plans": 0, "first_plans": 1,
               "invalid_first_plans": 0, "round_limit": 0, "round_limit_invalid": 0,
               "cache_read_share": 0.5, "ops": {"tracks.search": 1}, **more}
    return {"id": case_id, "kind": "k", "turns": ["hi"], "answer": "a", "proposal": None,
            "tools": [{"name": "tracks.search"}], "verdict": "pass" if ok else "fail: x",
            "cost_usd": cost, "seconds": seconds, "run": run, "metrics": numbers,
            "runs": [{"tokens_in": 1000, "tokens_out": 50, "cache_read_tokens": 500,
                      "cache_write_tokens": 0}]}


def a_set(count: int = 72, failing: int = 0, **each) -> list[dict]:
    return [result(f"c{n}", n >= failing, **each) for n in range(count)]


def verdicts(found: dict) -> dict[str, str]:
    return {row["gate"].split(" (")[0]: row["verdict"] for row in found["rows"]}


def test_the_gates_pass_when_every_limit_is_met():
    baseline = a_set(failing=1, cost=0.012, seconds=3.0, calls=3)
    candidate = a_set(failing=2, cost=0.010, seconds=2.5, calls=2)
    found = gates.judge(candidate, baseline, "standard", expected=72)
    assert found["verdict"] == "PASS" and not found["failed"]
    assert verdicts(found) == {
        "passes": "PASS", "cost per case": "PASS", "dearest case": "-",
        "model calls per case": "PASS", "invalid first plans": "PASS",
        "round-limit endings after an invalid plan": "PASS", "median seconds": "PASS"}
    calls = next(r for r in found["rows"] if r["gate"] == "model calls per case")
    assert "-33.3%" in calls["value"] and calls["baseline"] == "3.00"
    assert found["candidate"]["passes"] == 70 and found["baseline_numbers"]["passes"] == 71


def test_each_gate_fails_on_its_own_number():
    baseline = a_set(cost=0.012, seconds=3.0, calls=3)
    assert verdicts(gates.judge(a_set(failing=3), baseline, "standard"))["passes"] == "FAIL"
    assert verdicts(gates.judge(a_set(failing=5), baseline, "premium"))["passes"] == "PASS"
    assert verdicts(gates.judge(a_set(failing=6), baseline, "premium"))["passes"] == "FAIL"
    dear = gates.judge(a_set(cost=0.0111), baseline, "standard")
    assert verdicts(dear)["cost per case"] == "FAIL"
    assert verdicts(gates.judge(a_set(cost=0.0275), baseline, "premium"))["cost per case"] == \
        "PASS"
    # calls 3 -> 2.6 is down 13%: short of 15
    few = [result(f"c{n}", calls=3 if n < 43 else 2) for n in range(72)]
    assert verdicts(gates.judge(few, baseline, "standard"))["model calls per case"] == "FAIL"
    slow = gates.judge(a_set(seconds=3.1), baseline, "standard")
    assert verdicts(slow)["median seconds"] == "FAIL"
    assert slow["verdict"] == "FAIL" and "median seconds" in slow["failed"]


def test_free_gates_the_dearest_case_and_not_the_model_calls():
    baseline = a_set(cost=0.0009, calls=2)
    cheap = a_set(cost=0.0008, calls=2)
    found = gates.judge(cheap, baseline, "free")
    assert verdicts(found)["model calls per case"] == "-" and found["verdict"] == "PASS"
    cheap[5]["cost_usd"] = 0.0051
    found = gates.judge(cheap, baseline, "free")
    assert verdicts(found)["dearest case"] == "FAIL" and verdicts(found)["cost per case"] == \
        "PASS"
    assert "c5" in next(r for r in found["rows"] if r["gate"] == "dearest case")["value"]


def test_invalid_first_plans_and_round_limit_endings_are_gated():
    baseline = a_set(calls=3)
    three = a_set()
    for n in range(3):
        three[n]["metrics"]["invalid_first_plans"] = 1
    # 3 of 72 first plans is 4.2%: inside free's 5%, outside standard's 2%
    assert verdicts(gates.judge(three, baseline, "free"))["invalid first plans"] == "PASS"
    assert verdicts(gates.judge(three, baseline, "standard"))["invalid first plans"] == "FAIL"
    one = a_set()
    one[0]["metrics"]["invalid_first_plans"] = 1
    assert verdicts(gates.judge(one, baseline, "standard"))["invalid first plans"] == "PASS"
    ended = a_set()
    ended[0]["metrics"]["round_limit"] = 1
    name = "round-limit endings after an invalid plan"
    assert verdicts(gates.judge(ended, baseline, "standard"))[name] == "PASS"
    ended[0]["metrics"]["round_limit_invalid"] = 1
    assert verdicts(gates.judge(ended, baseline, "standard"))[name] == "FAIL"


def test_limits_can_be_set_from_the_command_line_and_a_short_run_fails():
    import argparse

    parser = argparse.ArgumentParser()
    gates.add_arguments(parser)
    args = parser.parse_args(["--gate-min-pass", "60", "--gate-calls-drop-pct", "40",
                              "--gate-seconds-slack-pct", "10", "--gate-cost-of", "mean"])
    limits = gates.limits_for("standard", args)
    assert limits["min_pass"] == 60 and limits["cost"] == 0.0110 and limits["cost_of"] == "mean"
    baseline = a_set(seconds=3.0, calls=3)
    found = gates.judge(a_set(failing=10, seconds=3.2, calls=2), baseline, "standard", limits)
    assert verdicts(found)["passes"] == "PASS" and verdicts(found)["median seconds"] == "PASS"
    assert verdicts(found)["model calls per case"] == "FAIL"  # down 33%, 40 asked
    short = gates.judge(a_set(10), baseline, "standard", expected=72)
    assert short["rows"][0]["gate"] == "whole set ran" and short["verdict"] == "FAIL"


def test_results_from_before_the_numbers_were_counted_say_no_data():
    old = a_set(calls=3)
    for r in old:
        del r["metrics"]
    found = gates.judge(a_set(), old, "standard")
    assert verdicts(found)["model calls per case"] == "NO DATA" and found["verdict"] == "FAIL"
    assert metrics.summarise(old)["model_calls"] is None


def test_repeats_gate_the_median_run_and_report_each_cases_rate():
    runs = [r for n, failing in enumerate((1, 2, 4), start=1)
            for r in [result(f"c{i}", i >= failing, run=n) for i in range(72)]]
    found = metrics.spread(runs)
    assert found["passes"] == [71, 70, 68] and found["passes_median"] == 70
    assert found["never"] == ["c0"] and found["sometimes"] == ["c1", "c2", "c3"]
    assert found["cases"]["c1"]["rate"] == round(1 / 3, 4) and found["always"] == 68
    baseline = a_set(calls=3)
    assert verdicts(gates.judge(runs, baseline, "standard", expected=216))["passes"] == "PASS"
    worst = {**gates.limits_for("standard"), "passes_of": "min"}
    assert verdicts(gates.judge(runs, baseline, "standard", worst))["passes"] == "FAIL"


# End to end, with a scripted model -----------------------------------------------------------


class Scripted(ScriptedProvider):
    """The scripted model, with a step's `cache_read` passed on as a real provider's is."""

    async def turn(self, system, messages, tools, on_text):
        cached = self.script[0].get("cache_read", 0) if self.script else 0
        answer = await super().turn(system, messages, tools, on_text)
        answer.cache_read = cached
        return answer


PLAIN = "-lucy.cloud_plans"
"""The flags a run on the older plain tools names: the baseline to compare the plan path with."""
# lucy.actions_own off: the summary names the plain plan tool (T-20261206-2121)
PLANS = "+lucy.cloud_plans,-lucy.actions_own"
HELLO = [{"chunks": ["Hi! I can help with your music and mixes."], "tokens_in": 1000,
          "tokens_out": 20, "cache_read": 800}]
SADE_PLAN = [
    {"calls": [{"name": "selecta", "input": {"steps": [
        {"id": "found", "op": "tracks.search", "input": {"text": "Sade"}}]}}],
     "tokens_in": 1000, "tokens_out": 20},
    {"chunks": ["Yes: By Your Side and No Ordinary Love."], "tokens_in": 1200,
     "tokens_out": 20, "cache_read": 1000},
]
SADE_TURN = [
    {"calls": [{"name": "search_songs", "input": {"query": "Sade"}}], "tokens_in": 1000,
     "tokens_out": 20},
    {"chunks": ["Yes: By Your Side and No Ordinary Love."], "tokens_in": 1200,
     "tokens_out": 20, "cache_read": 1000},
]


def run_set(tmp_path, monkeypatch, capsys, script: list[dict], *extra: str):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in (runner.FLAGS_ENV, runner.DIALECT_ENV, runner.OPS_ENV):
        monkeypatch.delenv(name, raising=False)
    provider = Scripted([dict(step) for step in script])
    code = runner.main(["--plan", "free", "--only", "hello,artist-there", "--out",
                        str(tmp_path), *extra], provider_factory=lambda settings, plan: provider)
    folder = max((p for p in tmp_path.iterdir() if p.is_dir() and extra[1] in p.name),
                 key=lambda p: p.name)
    written = json.loads((folder / "results.json").read_text("utf-8"))
    return code, folder, written, capsys.readouterr().out


def test_the_runner_end_to_end_with_a_scripted_model(tmp_path, monkeypatch, capsys):
    code, folder, written, out = run_set(tmp_path, monkeypatch, capsys, HELLO + SADE_TURN,
                                         "--label", "base", "--dialect", "anthropic",
                                         "--flags", PLAIN)
    assert code == 0
    meta, (hello, sade) = written["meta"], written["results"]
    assert [hello["verdict"], sade["verdict"]] == ["pass", "pass"]
    assert hello["metrics"]["model_calls"] == 1 and hello["metrics"]["plans"] == 0
    assert hello["metrics"]["cache_read_share"] == 0.8
    assert sade["metrics"]["model_calls"] == 2 and sade["metrics"]["steps"] == 1
    assert sade["metrics"]["ops"] == {"search_songs": 1}
    assert sade["metrics"]["cache_read_share"] == round(1000 / 2200, 4)
    assert [t["name"] for t in sade["tools"]] == ["search_songs"]
    assert sade["cost_usd"] > 0 and "events" not in sade
    assert meta["summary"]["model_calls_per_case"] == 1.5 and meta["summary"]["passes"] == 2
    assert meta["summary"]["invalid_first_plan_rate"] == 0.0
    assert meta["summary"]["unknown_names"] == []
    assert meta["variant"] == {
        "flags": PLAIN, "dialect": "anthropic", "ops": "",
        "flag_states": {"lucy.cloud_plans": {"on": False, "why": "SELECTA_FLAGS"}}}
    # the run says which path it asked for, and which one its turns were really admitted on
    assert meta["path"] == {"asked": "plain tools", "why": "SELECTA_FLAGS", "ran": "plain tools"}
    assert "Path asked for: plain tools (lucy.cloud_plans: SELECTA_FLAGS)." in out
    assert "Path: plain tools (SELECTA_FLAGS)." in out
    assert meta["prompt_version"].startswith("cloud-lucy")
    assert meta["versions_seen"]["prompt"] == [meta["prompt_version"]]
    assert meta["versions_seen"]["tool_schema"] == [meta["tool_schema_version"]]
    assert "2/2 pass" in out and "model calls/case 1.50" in out and "cache read 56%" in out
    everything = "".join(p.read_text("utf-8") for p in folder.iterdir() if p.is_file()
                         and p.suffix in {".json", ".md"})
    assert "test-key-not-real" not in everything and "Authorization" not in everything
    assert "Bearer" not in everything and "test-key-not-real" not in out
    logged = json.loads((folder / "events.json").read_text("utf-8"))
    assert [entry["id"] for entry in logged] == ["hello", "artist-there"]
    report = (folder / "report.md").read_text("utf-8")
    assert "| model calls | 3 (1.50 per case) |" in report and "plan dialect `anthropic`" in report
    assert "Path: plain tools (SELECTA_FLAGS)." in report

    # twice more, judged against that run: nothing got cheaper or used fewer model calls
    code, again, repeated, out = run_set(
        tmp_path, monkeypatch, capsys, (HELLO + SADE_TURN) * 2, "--label", "again", "--runs",
        "2", "--flags", PLAIN, "--gate", str(folder / "results.json"), "--gate-min-pass", "2",
        "--gate-max-case-cost", "1", "--gate-cost",
        "1", "--gate-seconds-slack-pct", "100000", "--plan", "free")
    assert [r["run"] for r in repeated["results"]] == [1, 1, 2, 2]
    assert repeated["meta"]["spread"]["passes"] == [2, 2] and repeated["meta"]["runs"] == 2
    assert repeated["meta"]["gate"]["verdict"] == "PASS" and code == 0
    assert "Gates on free against base: PASS" in out and "Passes per repeat: 2, 2" in out
    assert "## Gates on free against base: PASS" in (again / "report.md").read_text("utf-8")

    # the same two recorded runs, judged without running anything, on standard's limits
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    code = runner.main(["--gate", str(folder / "results.json"), "--results",
                        str(again / "results.json"), "--gate-min-pass", "2", "--gate-cost", "1",
                        "--gate-max-case-cost", "1",
                        "--gate-calls-drop-pct", "15", "--gate-seconds-slack-pct", "100000"])
    out = capsys.readouterr().out
    assert code == 1 and "FAIL     model calls per case: 1.50 (+0.0%" in out
    assert json.loads((again / "gate.json").read_text("utf-8"))["failed"] == [
        "model calls per case"]


def test_a_run_on_the_plan_path_says_so_and_records_the_versions_it_pinned(
        tmp_path, monkeypatch, capsys):
    code, folder, written, out = run_set(tmp_path, monkeypatch, capsys, HELLO + SADE_PLAN,
                                         "--label", "plans", "--flags", PLANS)
    assert code == 0
    meta, (hello, sade) = written["meta"], written["results"]
    assert [hello["verdict"], sade["verdict"]] == ["pass", "pass"]
    assert sade["metrics"]["ops"] == {"tracks.search": 1} and sade["metrics"]["plans"] == 1
    assert meta["path"] == {"asked": "plans", "why": "SELECTA_FLAGS", "ran": "plans"}
    assert meta["tool_schema_version"].startswith("plans-")
    assert meta["versions_seen"]["tool_schema"] == [meta["tool_schema_version"]]
    assert meta["versions_seen"]["prompt"] == [meta["prompt_version"]]
    assert "Path asked for: plans (lucy.cloud_plans: SELECTA_FLAGS)." in out
    assert "Path: plans (SELECTA_FLAGS)." in (folder / "report.md").read_text("utf-8")


def test_a_report_says_when_the_turns_were_not_admitted_on_the_path_asked_for():
    words = runner.report.path_words
    assert words({"asked": "plans", "why": "default", "ran": "plans"}) == "plans (default)"
    assert words({"asked": "plans", "why": "default", "ran": "plain tools"}) == \
        "plans (default), but the turns were admitted on: plain tools"
    assert words({"asked": "plain tools", "why": "SELECTA_FLAGS", "ran": "none"}) == \
        "plain tools (SELECTA_FLAGS)"
    assert "not recorded" in words(None)
    assert runner.path_ran([{"tool_schema_version": "plans-abc"},
                            {"tool_schema_version": "cloud-tools-4"}]) == "both"
    assert runner.path_ran([]) == "none"
    # the help names the baseline, since a run with no flags is no longer one
    assert '--flags "-lucy.cloud_plans"' in runner.__doc__
    assert "needs the owner's say" in " ".join(runner.__doc__.split())


def test_a_flag_this_checkout_does_not_have_runs_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    code = runner.main(["--out", str(tmp_path), "--flags", "+lucy.no_such_flag_at_all"],
                       provider_factory=lambda settings, plan: Scripted([]))
    assert code == 2 and "nothing was run" in capsys.readouterr().out


def test_without_a_key_nothing_is_run(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert runner.main(["--out", str(tmp_path)]) == 2
    assert "nothing was run" in capsys.readouterr().out and not list(tmp_path.iterdir())
