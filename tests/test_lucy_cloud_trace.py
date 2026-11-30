"""Zero-PII staff traces of Cloud Lucy's plans (ADR-0490 LR-0490-09, flag `lucy.staff_trace`).

Staff can see one turn's plans: the operations in order, how each ended, the shape of each
step's input, counts, timings, the model and the cost. A model's step names, a search's words,
a mix name, a summary, a note, a notice and an error can each carry a person's words or a song
title, and none of them is ever stored. The console's read needs `support.diagnostics.read`.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
import sqlalchemy as sa
from test_cloud_admin_routes import _staff_without_roles, admin_world  # noqa: F401

from selecta import flags
from selecta.lucy import cloud_ops, cloud_trace
from selecta.lucy.cloud_plan_schema import lucy_cloud_traces
from selecta.lucy.cloud_port import CloudData
from selecta.persistence import new_id, transaction

PRIVATE = ("Burna", "Essence", "Wizkid", "Ada", "Wedding", "burna_boy_songs", "Ye ", "party")


class Catalogue:
    engine, workspace_id, conversation_id, turn_id = None, "w", "c", None

    def __init__(self) -> None:
        self.rows = [{"id": i, "title": title, "artist": artist, "album": None,
                      "duration_s": 200.0, "never": False}
                     for i, (title, artist) in enumerate(
                         [("Ye", "Burna Boy"), ("Essence", "Wizkid"), ("Rain", "Someone")], 1)]
        self.seen_ids: set[int] = set()
        self.proposed: list[str] = []

    def songs(self) -> list[dict]:
        return self.rows

    def by_id(self) -> dict[int, dict]:
        return {row["id"]: row for row in self.rows}


class Turn:
    def __init__(self) -> None:
        self.data = CloudData(Catalogue())
        self.data._place = lambda ids: None
        self.bundle = cloud_ops.bundle()
        self.steps_run, self.finished_steps, self.attempt = 0, set(), 1
        self.said: dict = {}
        self.refusals: dict = {}

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        pass


def a_trace() -> dict:
    """A real `build_trace` of a plan full of a person's words and song titles."""
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1})
    result = asyncio.run(runtime.execute({"steps": [
        {"id": "burna_boy_songs", "op": "tracks.search", "input": {"text": "Burna Boy"},
         "note": "for Ada's party"},
        {"id": "picked", "op": "tracks.filter", "input": {"from": "$burna_boy_songs", "filters": [
            {"field": "title", "op": "contains", "value": "Essence"}]}},
        {"id": "mix_for_ada", "op": "proposals.new", "input": {
            "from": "$picked", "name": "Wedding for Ada", "summary": "Ada loves Wizkid"}},
    ]}, {"ctx": Turn(), "session": {"id": "s"}, "allowWrites": True}))
    return result["trace"]


def test_a_trace_keeps_the_plan_and_none_of_the_persons_words():
    raw = a_trace()
    assert "Burna Boy" in json.dumps(raw)  # weftai's own trace holds the step's input
    clean = cloud_trace.scrub(raw, [op.name for op in cloud_ops.bundle().operations])
    text = json.dumps(clean)
    for word in PRIVATE:
        assert word not in text, word
    steps = clean["steps"]
    assert [s["id"] for s in steps] == ["s1", "s2", "s3"]
    assert [s["operation"] for s in steps] == ["tracks.search", "tracks.filter", "proposals.new"]
    assert steps[0]["input"] == {"text": cloud_trace.TEXT} and steps[0]["output"]["count"] == 1
    assert steps[1]["input"]["from"] == {"ref": "s1", "count": 1}
    assert steps[1]["input"]["filters"] == [
        {"field": "title", "op": "contains", "value": cloud_trace.TEXT}]
    assert steps[1]["dependencies"] == ["s1"] and steps[1]["output"]["count"] == 0
    assert steps[2]["error"] is True and steps[2]["notices"] == 0  # its words are not kept
    assert all("note" not in step for step in steps)


def test_seeded_names_keep_their_product_name_and_kept_ones_do_not():
    shaped = cloud_trace.scrub({"ok": True, "durationMs": 3, "issues": [
        {"code": "ref.unknown", "message": "No step called 'burna_boy_songs'"}], "steps": [
            {"id": "a", "operation": "mixSongs.pick", "status": "ok", "dependencies": [],
             "input": {"from": {"ref": "$mix[2]", "count": 1}, "also": "$burna_boy_songs"},
             "output": None, "notices": ["Ye"], "error": None, "skippedBecause": None,
             "startedAt": 10, "durationMs": 1}]},
        ["mixSongs.pick"])
    assert shaped["steps"][0]["input"] == {"from": {"ref": "$mix[2]", "count": 1},
                                           "also": "$kept"}
    assert shaped["issues"] == [{"code": "ref.unknown"}]
    assert "burna" not in json.dumps(shaped)


def test_a_trace_is_written_read_back_and_kept_thirty_days(admin_world):  # noqa: F811
    ws, turn = admin_world.customer_workspace_id, new_id()
    cloud_trace.write(admin_world.engine, ws, turn_id=turn, trace=a_trace(),
                      known_ops=[op.name for op in cloud_ops.bundle().operations],
                      deployment="sonnet-5-5", tier="standard", request_class="everyday",
                      tokens_in=1200, tokens_out=300, cost_usd=0.0054, run_id=new_id())
    with transaction(admin_world.engine, ws) as conn:
        conn.execute(lucy_cloud_traces.insert().values(
            workspace_id=ws, id=new_id(), turn_id="old", kind="plan", ok=True, duration_ms=1,
            steps=[], issues=[], created_at=time.time() - 40 * 86_400))
    cloud_trace.write(admin_world.engine, ws, turn_id=turn, trace={"ok": True, "steps": []},
                      known_ops=[], kind="rerun")
    with transaction(admin_world.engine, ws) as conn:
        stored = conn.execute(sa.select(lucy_cloud_traces)).mappings().all()
        plans = cloud_trace.for_turn(conn, turn)
    assert {row["turn_id"] for row in stored} == {turn}  # the 40-day-old one is gone
    for word in PRIVATE:
        assert word not in json.dumps([dict(row) for row in stored], default=str), word
    assert [plan["kind"] for plan in plans] == ["plan", "rerun"]
    assert plans[0]["cost_usd"] == pytest.approx(0.0054) and plans[0]["tokens_in"] == 1200


def test_a_trace_never_fails_its_turn():
    cloud_trace.write(None, "w", turn_id="t", trace={"steps": "not a list"}, known_ops=[])


def test_staff_read_one_turn_with_the_diagnostics_permission(admin_world):  # noqa: F811
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans +lucy.staff_trace")
    try:
        ws, turn = admin_world.customer_workspace_id, new_id()
        cloud_trace.write(admin_world.engine, ws, turn_id=turn, trace=a_trace(),
                          known_ops=[op.name for op in cloud_ops.bundle().operations])
        path = f"/api/admin/lucy/traces/{turn}"
        seen = admin_world.http.get(path, headers=admin_world.headers)
        assert seen.status_code == 200, seen.text
        [plan] = seen.json()["plans"]
        assert [step["operation"] for step in plan["steps"]][:2] == ["tracks.search",
                                                                    "tracks.filter"]
        assert "Burna" not in seen.text
        assert admin_world.http.get(path, headers=_staff_without_roles(admin_world)
                                    ).status_code == 403
        assert admin_world.http.get(path).status_code == 401
        flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans "
                  "-lucy.staff_trace")
        assert admin_world.http.get(path, headers=admin_world.headers).status_code == 403
    finally:
        flags.use(None)
