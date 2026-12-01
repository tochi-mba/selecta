"""The Lucy core's activity cards: the payloads local Lucy emits, from hooks that never raise."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import weftai._abort
from weftai import BaseModel, FieldSpec, collection, create_registry, create_runtime
from weftai.schema.spec import object_schema, string_schema

from selecta.lucy import tools
from selecta.lucy.core import (
    AbortController,
    Builder,
    TurnCtx,
    card_payload,
    hooks,
    started_payload,
    status_of,
)


class Song(BaseModel):
    id: int
    title: str
    artist: str


# Named as local Lucy names its library, so local's own titles and families apply to it.
Songs = collection(
    "tracks", Song, label=lambda s: f"{s.artist} - {s.title}", key=lambda s: str(s.id),
    description="Songs in a tiny test library.",
    fields=lambda _ctx: [FieldSpec(n, lambda item, n=n: getattr(item, n))
                         for n in ("title", "artist")],
)
LIBRARY = [Song(id=n, title=f"Song {n}", artist="Ada" if n % 2 else "Bo") for n in range(1, 41)]


class Ctx:
    def __init__(self, made=None, fail_emit=False):
        self.steps_run, self.finished_steps, self.attempt = 0, set(), 2
        self.data, self.bundle, self.events, self.fail_emit = None, made, [], fail_emit

    def emit(self, type, payload, step=None):
        if self.fail_emit:
            raise OSError("the event log is locked")
        self.events.append((type, payload, step))


def build(kept=None, visual=tools.visual):
    kept = kept if kept is not None else []

    def broken(run):
        raise ValueError("that did not work")

    def keep(run):
        kept.append(run.input["text"])
        return []

    builder = Builder("local", visual=visual)
    for prefix, family in tools.FAMILY_BY_PREFIX.items():
        builder.namespace(prefix, family=family)

    def define(name, description, schema, handler, tier="read"):
        builder.define(name, description, schema, Songs, handler, tier=tier,
                       title=tools.TITLES.get(name))

    define("tracks.search", "Every song.", object_schema({}), lambda run: list(LIBRARY))
    define("tracks.find", "Always fails.", object_schema({}), broken)
    define("memory.remember", "Keep a note.", object_schema({"text": string_schema()}), keep,
           tier="save")
    builder.add_standard(Songs, only={"filter", "count"}, subject="songs")
    return builder.build()


PLAN = {"steps": [
    {"id": "all", "op": "tracks.search", "input": {}, "note": "Look at everything."},
    {"id": "ada", "op": "tracks.filter",
     "input": {"from": "$all", "filters": [{"field": "artist", "op": "eq", "value": "Ada"}]}},
    {"id": "n", "op": "tracks.count", "input": {"from": "$ada"}},
    {"id": "bad", "op": "tracks.find", "input": {}},
    {"id": "after", "op": "tracks.count", "input": {"from": "$bad"}},
    {"id": "note", "op": "memory.remember", "input": {"text": "likes Ada"}},
]}
ONE = {"steps": [{"id": "all", "op": "tracks.search", "input": {}}]}


def execute(runtime, ctx, plan=PLAN, signal=None):
    options = {"ctx": ctx, "session": {"id": "s"}, "allowWrites": True}
    if signal is not None:
        options["signal"] = signal
    return asyncio.run(runtime.execute(plan, options))


def timeless(events):
    return [(kind, {**payload, "duration_ms": 0} if "duration_ms" in payload else payload, step)
            for kind, payload, step in events]


def by_step(events):
    """Steps of one level run together, so compare each step's own events, in their order."""
    out: dict = {}
    for kind, payload, step in timeless(events):
        out.setdefault(step, []).append((kind, payload))
    return out


def test_the_hooks_emit_what_local_lucys_hooks_emit():
    made = build()
    mine, local = Ctx(made), Ctx()
    result = execute(made.runtime(), mine)
    theirs = execute(create_runtime({
        "registry": create_registry({"operations": list(made.operations)}),
        # local Lucy's own runtime hooks: since LR-0490-13 the core's, on local's bundle
        "hooks": hooks(tools.bundle()),
    }), local)
    assert mine.events and by_step(mine.events) == by_step(local.events)
    assert mine.steps_run == local.steps_run == 5  # the skipped step never started
    assert mine.finished_steps == local.finished_steps == {"all", "ada", "n", "note"}
    started = [e for e in mine.events if e[0] == "step.started" and e[2] == "all"]
    assert started == [("step.started", started_payload(
        made, "tracks.search", 2, "Look at everything."), "all")]
    done = {step: payload for kind, payload, step in mine.events if kind == "step.completed"}
    assert done["all"]["title"] == "Searching your library" and done["all"]["count"] == 40
    assert done["all"]["returned"] == 30 and done["all"]["capped"] is True
    assert done["ada"]["title"] == "Filtering songs" and done["ada"]["family"] == "search"
    assert done["ada"]["visual"]["filters"] == [{"field": "artist", "op": "eq", "value": "Ada"}]
    assert done["note"]["family"] == "memory" and done["note"]["attempt"] == 2
    # the steps no hook reported: the host builds their cards from the plan's own results
    for step, theirs_step in zip(result["steps"], theirs["steps"], strict=True):
        card = card_payload(made, None, step, 2)
        assert {**card, "duration_ms": 0} == {
            **tools.card_payload(None, theirs_step, 2), "duration_ms": 0}
    late = {s["id"]: card_payload(made, None, s, 2) for s in result["steps"]}
    assert late["bad"]["status"] == "failed" and "that did not work" in late["bad"]["error"]
    assert late["after"]["status"] == "skipped" and late["after"]["skipped_because"]


def test_a_card_has_the_shape_local_lucy_has_always_sent():
    made = build()
    result = execute(made.runtime(), Ctx(made))
    assert list(card_payload(made, None, result["steps"][0], 1)) == [
        "op", "family", "title", "status", "attempt", "count", "returned", "capped", "notices",
        "error", "skipped_because", "duration_ms", "note", "progress", "visual"]
    assert card_payload(made, None, result["steps"][0])["attempt"] == 1


def test_an_emit_that_raises_does_not_fail_the_step_or_repeat_a_write(caplog):
    kept = []
    made = build(kept)
    ctx = Ctx(made, fail_emit=True)
    with caplog.at_level(logging.ERROR, logger="selecta.lucy.core"):
        result = execute(made.runtime(), ctx)
    statuses = {step["id"]: step["status"] for step in result["steps"]}
    assert statuses == {"all": "ok", "ada": "ok", "n": "ok", "bad": "error", "after": "skipped",
                        "note": "ok"}
    assert kept == ["likes Ada"]
    # nothing was reported, so the host still owes every step its final card
    assert ctx.finished_steps == set() and ctx.steps_run == 5
    assert "could not report a step ending" in caplog.text
    assert "could not report a step starting" in caplog.text


def test_weftai_fails_a_step_whose_after_hook_raises_which_is_why_ours_never_does():
    kept = []
    made = build(kept)

    def raising(_args):
        raise OSError("the event log is locked")

    runtime = create_runtime({"registry": made.registry(), "hooks": {"afterStep": raising}})
    result = execute(runtime, Ctx(made), {"steps": [
        {"id": "note", "op": "memory.remember", "input": {"text": "likes Ada"}}]})
    assert kept == ["likes Ada"]  # the write happened
    assert result["steps"][0]["status"] == "error"  # and the model is told it failed


def test_a_context_that_is_missing_things_still_cannot_fail_a_step():
    made = build()
    assert execute(made.runtime(), object(), ONE)["ok"]


def test_a_visual_that_raises_or_is_absent_gives_a_card_with_no_mini_view(caplog):
    def broken(operation, step_input, result):
        raise KeyError("items")

    for visual in (broken, None, lambda *_: "not a dict"):
        made = build(visual=visual)
        ctx = Ctx(made)
        assert execute(made.runtime(), ctx, ONE)["ok"]
        assert ctx.events[-1][0] == "step.completed" and ctx.events[-1][1]["visual"] == {}
        assert ctx.finished_steps == {"all"}
    assert "the card visual for tracks.search failed" in caplog.text


def test_a_status_is_completed_failed_skipped_or_cancelled():
    assert status_of({"status": "ok"}) == "completed"
    assert status_of({"status": "error"}) == "failed"
    assert status_of({"status": "skipped", "skippedBecause": "step 'a' failed"}) == "skipped"
    assert status_of({"status": "skipped", "skippedBecause": "The plan was Cancelled"}) \
        == "cancelled"
    assert status_of({"status": "skipped", "skippedBecause": "aborted"}) == "cancelled"
    assert status_of({"status": "skipped"}) == "skipped"


def test_card_text_from_a_result_is_cleaned():
    made = build()
    card = card_payload(made, None, {
        "operation": "tracks.search", "status": "error", "count": None,
        "notices": ("fine <script>alert(1)</script>\x00",), "error": "<img src=x> bad " * 60})
    assert card["notices"] == ["fine alert(1)"]
    assert "<img" not in card["error"] and len(card["error"]) <= 400
    assert card["returned"] is None and card["capped"] is False


def test_the_hooks_are_a_before_and_an_after_and_a_fake_turn_fits_the_port():
    made = build()
    # and a waiting step's card, for a write that waits for the person (ADR-0016)
    assert set(hooks(made)) == {"beforeStep", "afterStep", "onStepWaiting"}
    assert isinstance(Ctx(made), TurnCtx) and not isinstance(object(), TurnCtx)


def test_a_plan_stopped_before_it_starts_is_cancelled_not_failed():
    made = build()
    controller = AbortController()
    controller.abort()
    ctx = Ctx(made)
    result = execute(made.runtime(), ctx, signal=controller.signal)
    assert not result["ok"] and ctx.events == [] and ctx.steps_run == 0
    assert {card_payload(made, None, step)["status"] for step in result["steps"]} == {"cancelled"}


def test_the_private_abort_module_is_imported_in_one_place():
    assert AbortController is weftai._abort.AbortController
    source = Path(__file__).resolve().parents[1] / "src" / "selecta"
    users = sorted(
        path.relative_to(source).as_posix() for path in source.rglob("*.py")
        if re.search(r"^\s*(from|import)\s+weftai\._abort\b", path.read_text(encoding="utf-8"),
                     re.M))
    # agent.py is local Lucy, which moves onto the core (and this import with it) later.
    assert users == ["lucy/agent.py", "lucy/core/abort.py"]
