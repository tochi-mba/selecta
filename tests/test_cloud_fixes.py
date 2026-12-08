"""The cloud library's engine and planning loop fixes (DJ craft programme, cloud fixes lane).

C1: a seam never starts inside the one before it (the planner loop, the stem takes, the worker,
the hosted timeline, and the one rule both the player and the hosted mix ask by). C2: a near miss
is played only when the cut fails too. C3: the mix so far (the last twelve moves, each earlier
transition's techniques and when it played) reaches every planning loop. C4: an earlier seam is
reused. C9: a seam job's render budget. C16: song levels held at the source. Item 7: no charge
when only the engine changed.
"""

from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from brain_helpers import song_info

from selecta import (
    flags,
    hosted_context,
    hosted_mix_seams,
    hosted_paid,
    hosted_render,
    hosted_timeline,
)
from selecta.planner_core import finish, techniques
from selecta.planner_core.techniques import RECENT_WINDOW
from selecta.workers import engine_core, engine_handlers
from selecta.workers.context import InputInvalid


def _pair():
    return (song_info(1, 1, title="One", artist="A"), song_info(2, 2, title="Two", artist="B"))


@pytest.fixture
def studio(monkeypatch):
    """The planner loop's render and audit replaced: `verdicts(script, fallback)` says whether a
    take passes; a failing take is a near miss on the beat check unless `far` is set."""
    import selecta.planner.choose as choose

    state = SimpleNamespace(
        taken=[], fallback=False, verdict=lambda script, fallback: False, far=False
    )
    real_fallback = choose.fallback_candidate

    def fallback(*args, **kwargs):
        state.fallback = True
        return real_fallback(*args, **kwargs)

    def render(script, _cache):
        state.taken.append(script)
        return SimpleNamespace(script=script, seconds=10.0, audio=None, fallback=state.fallback)

    def audit(rendered):
        passed = state.verdict(rendered.script, rendered.fallback)
        over = 50.0 if state.far else 5.0
        failures = (
            []
            if passed
            else [
                SimpleNamespace(name="beat alignment", value=10.0 + over, limit=10.0, passed=False)
            ]
        )
        return SimpleNamespace(passed=passed, failures=failures, checks=failures)

    monkeypatch.setattr(choose, "render", render)
    monkeypatch.setattr(choose, "audit", audit)
    monkeypatch.setattr(choose, "fallback_candidate", fallback)
    monkeypatch.setattr(choose, "_tighten_rendered", lambda r, rep, *_a: (r, rep))
    monkeypatch.setattr(choose, "_shape_rescue", lambda r, rep, *_a: (r, rep))
    return state


# --- C1 ----------------------------------------------------------------------------------------


def test_a_take_leaving_a_before_the_last_transition_ends_is_never_rendered(studio):
    from selecta.planner.choose import choose_transition, too_soon

    assert too_soon(SimpleNamespace(a_source_start=10.0), 20.0)
    assert not too_soon(SimpleNamespace(a_source_start=20.0), 20.0)
    assert not too_soon(SimpleNamespace(a_source_start=10.0), None)
    a, b = _pair()
    studio.verdict = lambda script, fallback: True
    with flags.bound({"analysis.vocal_sense": False}):
        choice = choose_transition(a, b, leave_after=120.0)
    assert studio.taken
    assert all(script.a_source_start >= 120.0 for script in studio.taken)
    assert choice.rendered.script.a_source_start >= 120.0


def test_the_worker_says_why_when_even_its_fallback_starts_too_soon(monkeypatch):
    a, b = _pair()
    early = SimpleNamespace(rendered=SimpleNamespace(script=SimpleNamespace(a_source_start=10.0)))
    monkeypatch.setattr(engine_core, "_core_take", lambda *_a, **_k: early)
    with pytest.raises(InputInvalid, match="before the one into this song ends"):
        engine_core.core_seam(a, b, leave_after=20.0)
    assert engine_core.core_seam(a, b, leave_after=5.0) is early


def _ready(cues, move="blend"):
    return {"state": "ready", "move": move, "row": {"cues": cues, "keys": ["k"], "checksum": "c"}}


def test_the_timeline_says_a_made_seam_starting_inside_the_last_one_failed(monkeypatch):
    monkeypatch.setattr(hosted_render, "_cues", lambda row: row["cues"])
    monkeypatch.setattr(hosted_render, "_sign", lambda *_a: "https://objects.test/x")
    songs = [
        {"id": f"s{n}", "display_name": f"Song {n}", "duration_s": 200.0, "loudness": (-14.0, -3.0)}
        for n in range(3)
    ]
    seams = [_ready((150.0, 30.0, 16.0)), _ready((20.0, 10.0, 16.0))]
    mix = hosted_timeline.timeline("ws", songs, seams, {}, None, None)
    assert seams[1]["state"] == "failed" and seams[1]["why"] == hosted_timeline.TOO_SOON
    assert mix["counts"]["seams_ready"] == 1 and mix["counts"]["seams_failed"] == 1
    # the third song follows the second straight: one clip in the whole mix
    assert [part["kind"] for part in mix["parts"]] == ["song", "seam", "song", "song"]


def test_a_hand_off_is_asked_again_with_leave_after_only_when_it_starts_inside(monkeypatch):
    monkeypatch.setattr(hosted_render, "_cues", lambda row: row["cues"])
    asked = []

    def look(starts_at):
        def answer(context):
            asked.append(context)
            later = context is not None and "leave_after" in context
            return _ready((60.0 if later else starts_at, 10.0, 16.0)), None, f"made-{len(asked)}"

        return answer

    seam, _want, found = hosted_context.ask(look(50.0), {"bars": 4}, move=None, leave_after=40.0)
    assert len(asked) == 1 and "leave_after" not in asked[0] and found == ["made-1"]
    asked.clear()
    seam, _want, found = hosted_context.ask(look(30.0), None, move="blend", leave_after=40.0)
    assert [ctx.get("leave_after") if ctx else None for ctx in asked] == [None, 40.0]
    assert seam["row"]["cues"][0] == 60.0 and found == ["made-1", "made-2"]


# --- C2 ----------------------------------------------------------------------------------------


def test_a_near_miss_is_played_only_when_the_cut_fails_too(studio):
    from selecta.planner.choose import choose_transition

    a, b = _pair()
    studio.verdict = lambda script, fallback: fallback
    with flags.bound({"analysis.vocal_sense": False}):
        choice = choose_transition(a, b)
    assert choice.fell_back and choice.report.passed  # the passing cut, not the near miss
    studio.verdict = lambda script, fallback: False
    with flags.bound({"analysis.vocal_sense": False}):
        held = choose_transition(a, b)
    assert held.fell_back and held.candidate.recipe.name != "cut_on_one"
    studio.far = True  # a miss too far to be near: the failed cut stands
    with flags.bound({"analysis.vocal_sense": False}):
        far = choose_transition(a, b)
    assert far.fell_back and not far.report.passed and studio.taken[-1] is far.rendered.script


# --- C3 ----------------------------------------------------------------------------------------


def test_the_fallback_tries_the_move_just_played_last_with_mix_variety():
    from selecta.planner_core.choose import fallback_candidate

    a, b = _pair()
    with flags.bound({"analysis.vocal_sense": False, "planner.mix_variety": False}):
        first = fallback_candidate(a, b).recipe.name
        same = fallback_candidate(a, b, recent_moves=[first]).recipe.name
    with flags.bound({"analysis.vocal_sense": False, "planner.mix_variety": True}):
        fresh = fallback_candidate(a, b, recent_moves=[first]).recipe.name
    assert same == first
    if first != "cut_on_one":
        assert fresh != first


def test_a_seam_context_carries_the_ledgers_window_of_the_mix_so_far():
    assert hosted_context.RECENT_MOVES == RECENT_WINDOW == 12
    moves = [f"m{n}" for n in range(20)]
    played = [{"move": move, "techniques": [move], "at": 200 * n} for n, move in enumerate(moves)]
    context = hosted_context.seam_context(
        None, move=None, used_moves={"m1": 2}, recent_moves=moves, played=played, at=4321.4
    )
    assert context["recent_moves"] == moves[-12:] and len(context["played"]) == 12
    assert context["at"] == 4321
    # a move named by the member hears no earlier moves; `at` comes only with `played`
    named = hosted_context.seam_context(None, move="blend", recent_moves=moves, at=10.0)
    assert named is None


def test_the_planning_routes_plan_inside_the_mix_so_far():
    from selecta.cloud_brain.planning_routes import PairRequest, _in_mix

    body = PairRequest(
        a=1,
        b=2,
        recent_moves=[f"m{n}" for n in range(20)],
        played=[{"move": "blend", "techniques": ["kill_slam"], "at": 300.0}],
        at=600.0,
    )
    with _in_mix(body):
        mix = finish.mix()
    assert mix.now == 600.0
    assert mix.recent == (techniques.Played(("blend", "kill_slam"), 300.0),)
    with _in_mix(PairRequest(a=1, b=2, recent_moves=[f"m{n}" for n in range(20)])):
        assert finish.mix().recent == tuple(f"m{n}" for n in range(8, 20))
    assert finish.mix() == finish.Mix()


def test_the_worker_plans_inside_the_mix_its_seam_names(monkeypatch):
    played, at = engine_handlers._played_before(
        {
            "played": [
                {"move": "blend", "techniques": ["kill_slam", 3], "at": 300},
                {"move": ""},
                "junk",
            ],
            "at": 600,
        }
    )
    assert played == [techniques.Played(("blend", "kill_slam"), 300.0)] and at == 600.0
    assert engine_handlers._played_before({"played": "x", "at": True}) == (None, None)
    seen = []
    take = SimpleNamespace(rendered=SimpleNamespace(script=SimpleNamespace(a_source_start=90.0)))

    def core_take(*_a, **_k):
        seen.append(finish.mix())
        return take

    monkeypatch.setattr(engine_core, "_core_take", core_take)
    a, b = _pair()
    many = [techniques.Played((f"m{n}",), 10.0 * n) for n in range(15)]
    engine_core.core_seam(a, b, played=many, now=900.0)
    assert seen[-1].recent == tuple(many[-12:]) and seen[-1].now == 900.0
    engine_core.core_seam(a, b, recent_moves=[f"m{n}" for n in range(15)])
    assert seen[-1].recent == tuple(f"m{n}" for n in range(3, 15))


def _songs(*names):
    return [{"sha256": name * 64, "duration_s": 200.0} for name in names]


def _mix_seams(monkeypatch, answers, variety):
    """`seams_of` over three songs with `pairs.look` answering from `answers` in turn."""
    from selecta import hosted_pairs

    asked = []

    def look(_conn, _ws, index, _a, _b, move, _brain, _retry, mix_context=None):
        asked.append((index, mix_context))
        return dict(answers[index], index=index), ("want", index), None

    monkeypatch.setattr(hosted_pairs, "look", look)
    monkeypatch.setattr(hosted_mix_seams, "pair_context", lambda *_a, **_k: {})
    monkeypatch.setattr(hosted_render, "_cues", lambda row: row["cues"])
    with flags.bound({"planner.mix_variety": variety}):
        out = hosted_mix_seams.seams_of(
            None, None, "ws", _songs("a", "b", "c"), [None, None, None], {"brain": True}, False, {}
        )
    return out, asked


def test_with_mix_variety_a_hand_off_waits_for_the_one_before(monkeypatch):
    queued = {"state": "queued", "row": None}
    out, asked = _mix_seams(monkeypatch, [queued, queued], variety=True)
    assert [index for index, _ in asked] == [0]
    assert out.seams[1]["state"] == "queued" and out.seams[1]["seam_key"] is None
    assert out.seams[1]["in_turn"] is True  # the page says it waits for the one before it
    assert out.wanted == [("want", 0)] and out.later == [None]
    out, asked = _mix_seams(monkeypatch, [queued, queued], variety=False)
    assert [index for index, _ in asked] == [0, 1] and asked[1][1] is None


def test_with_mix_variety_each_hand_off_hears_the_transitions_before_it(monkeypatch):
    first = {
        "state": "ready",
        "move": "blend",
        "row": {
            "cues": (150.0, 20.0, 16.0),
            "provenance": {"settings": {"techniques": ["blend", "kill_slam"]}},
        },
    }
    out, asked = _mix_seams(monkeypatch, [first, {"state": "queued", "row": None}], variety=True)
    context = asked[-1][1]
    assert asked[-1][0] == 1
    assert context["played"] == [{"move": "blend", "techniques": ["blend", "kill_slam"], "at": 200}]
    assert context["at"] == 400 and context["recent_moves"] == ["blend"]
    assert context["used_moves"] == {"blend": 1}


def test_a_hand_off_waiting_behind_a_refused_one_is_refused_with_it():
    seams = [
        {"state": "refused", "why": "used up"},
        {"state": "queued", "behind": True},
        {"state": "queued", "behind": True},
    ]
    hosted_mix_seams.settle_behind(seams)
    assert [seam["state"] for seam in seams] == ["refused", "refused", "refused"]
    assert all("behind" not in seam for seam in seams)


# --- C9 ----------------------------------------------------------------------------------------


def test_the_render_budget_stops_new_tries(studio):
    from selecta.planner.choose import choose_transition

    assert engine_core.render_budget_s() == pytest.approx(0.6 * 600.0)
    a, b = _pair()
    with flags.bound({"analysis.vocal_sense": False}):
        choice = choose_transition(a, b, deadline=time.monotonic() - 1.0)
    # no take was tried: the fallback alone was rendered
    assert choice.fell_back and choice.attempts == [] and len(studio.taken) == 1
    moves = sorted(engine_core.HOSTED_STEM_MOVES)[:2]
    tried = engine_core._stem_take(a, b, moves, None, None, time.monotonic())
    assert tried == [{"move": move, "why": "no time left to try it"} for move in moves]


# --- the seam key: tone facts and the pinned analysis version -----------------------------------


def test_with_tone_match_the_seam_key_names_each_songs_features_revision():
    a, b = {"features": 2}, {"features": None}
    with flags.bound({"render.tone_match": False}):
        assert hosted_context.tone_part(a, b) == ""
    with flags.bound({"render.tone_match": True}):
        assert hosted_context.tone_part(a, b) == "2.1"
    side = {"source_sha256": "a" * 64}
    plain = engine_core.hash_part(side, side, None, craft="")
    toned = engine_core.hash_part(side, side, None, craft="", tone="2.1")
    assert "tone" not in plain and toned["tone"] == "2.1"
    assert hosted_render.seam_hash("a" * 64, "b" * 64, None, plain) != hosted_render.seam_hash(
        "a" * 64, "b" * 64, None, toned
    )


def test_the_worker_keys_its_seam_by_the_pinned_analysis_version():
    from selecta.config import ANALYSIS_KEY_VERSION
    from selecta.seam_kinds import RENDER_VERSION

    assert engine_handlers._key_versions() == {
        "analysis": ANALYSIS_KEY_VERSION,
        "render": RENDER_VERSION,
    }


# --- C16 ---------------------------------------------------------------------------------------


def test_a_songs_level_is_held_inside_what_an_export_accepts():
    from selecta.analysis.song import GAIN_RANGE_DB, level_db

    assert GAIN_RANGE_DB == hosted_render.GAIN_RANGE_DB
    a, _ = _pair()
    assert replace(a, lufs=-200.0, peak_db=-120.0).gain_db == 24.0
    assert replace(a, lufs=60.0, peak_db=0.0).gain_db == -60.0
    assert replace(a, lufs=float("-inf"), peak_db=float("-inf")).gain_db == 0.0
    assert level_db(-14.0, -3.0) == 0.0
    for loudness in ((-200.0, -120.0), (-9.5, -0.3), (60.0, 0.0)):
        assert hosted_render.gain_db(loudness) == round(level_db(*loudness), 3)


# --- item 7: no charge when only the engine changed ----------------------------------------------


def test_a_seams_identity_leaves_out_what_the_engine_decides():
    ref = {
        "style": None,
        "brain": "core",
        "a": {"source_sha256": "A" * 64},
        "b": {"source_sha256": "b" * 64},
        "craft": "x",
        "tone": "1.1",
        "mix_context": {"bars": 4, "leave_after": 30.0, "played": [], "at": 9},
    }
    same = {**ref, "craft": "y", "tone": "2.2", "mix_context": {"bars": 4, "recent_moves": ["a"]}}
    assert hosted_paid.seam_identity(ref) == hosted_paid.seam_identity(same)
    assert hosted_paid.seam_identity({**ref, "style": "blend"}) != hosted_paid.seam_identity(ref)
    said = {**ref, "mix_context": {"bars": 8}}
    assert hosted_paid.seam_identity(said) != hosted_paid.seam_identity(ref)
    corrected = {**ref, "a": {"source_sha256": "A" * 64, "facts": {"correction": {"bpm": 1}}}}
    assert hosted_paid.seam_identity(corrected) != hosted_paid.seam_identity(ref)
    assert hosted_paid.seam_identity({"a": {}, "b": {}}) is None


def test_a_seam_made_again_for_a_new_render_version_is_not_charged(tmp_path, monkeypatch):
    import support.hosted_pairs as world_of

    from selecta import hosted_caps, hosted_pairs
    from selecta.scheduling.policy import Lane
    from selecta.storage.artifacts import Buckets

    engine, work = world_of.make_world(tmp_path)
    try:
        ids = {
            name: world_of.add_song(engine, name, number=n) for n, name in enumerate("ab", start=1)
        }
        world_of.analysed(engine, "a", "b")

        def ask(move):
            return hosted_pairs.pair_state(
                engine,
                work,
                world_of.WS,
                ids["a"],
                ids["b"],
                move,
                Lane.INTERACTIVE,
                client=world_of.Objects(),
                buckets=Buckets(),
                created_by=world_of.USER,
            )

        assert ask("blend")["state"] == "queued"
        paid = world_of.used(engine, hosted_caps.TRANSITIONS)
        [(key, _lane)] = world_of.seam_jobs(engine)
        world_of.played(engine, "a", "b")
        levels = {"levels": {"a_gain_db": -4.0, "b_gain_db": -1.5}}
        world_of.seam_made(engine, key.removeprefix("hosted-seam:"), "blend", levels)
        assert ask("blend")["state"] == "ready"
        monkeypatch.setattr(hosted_render, "RENDER_VERSION", hosted_render.RENDER_VERSION + 1)
        assert ask("blend")["state"] == "queued"
        assert len(world_of.seam_jobs(engine)) == 2
        assert world_of.used(engine, hosted_caps.TRANSITIONS) == paid
        # a move the member never had made is a new seam, paid for
        assert ask("echo_out")["state"] == "queued"
        assert world_of.used(engine, hosted_caps.TRANSITIONS) > paid
    finally:
        engine.dispose()


def test_an_export_of_the_same_ask_is_not_charged_again(tmp_path):
    import support.hosted_pairs as world_of

    from selecta import hosted_export
    from selecta.persistence import transaction
    from selecta.storage.keys import derived_key, original_key
    from selecta.work.schema import jobs

    engine, work = world_of.make_world(tmp_path)
    order = [{"asset_id": "x", "move": None}, {"asset_id": "y", "move": "blend"}]
    ask = hosted_paid.ask_identity(order)
    assert ask == hosted_paid.ask_identity([{"asset_id": "x", "move": "cut"}, order[1]])
    assert ask != hosted_paid.ask_identity([order[0], {"asset_id": "y", "move": "echo_out"}])

    def timeline(seconds, sha="1"):
        song = {
            "kind": "song",
            "key": original_key(world_of.WS, "asset-a"),
            "from_s": 0.0,
            "gain_db": 0.0,
        }
        seam = derived_key(world_of.WS, "seam", "e" * 64, "att-1", "seam.flac")
        return [
            {**song, "sha256": sha * 64, "seconds": seconds},
            {**song, "sha256": "2" * 64, "seconds": 30.0, "join": "edit"},
            {
                "kind": "seam",
                "key": seam,
                "sha256": "3" * 64,
                "from_s": 0.0,
                "seconds": 16.0,
                "join": "seam",
            },
            {**song, "sha256": "4" * 64, "seconds": seconds, "join": "seam"},
        ]

    def made(spec):
        job_id, refused, _created = work.submit_new(spec)
        assert refused is None
        with transaction(engine, world_of.WS) as conn:
            conn.execute(jobs.update().where(jobs.c.id == job_id).values(state="succeeded"))

    try:
        made(hosted_export.export_spec(world_of.WS, timeline(100.0), world_of.USER, ask))
        with transaction(engine, world_of.WS) as conn:
            assert hosted_paid.export_paid(conn, world_of.WS, ask, timeline(101.0))
            other = hosted_paid.ask_identity([order[0], {"asset_id": "z"}])
            assert not hosted_paid.export_paid(conn, world_of.WS, other, timeline(101.0))
        # an export made before the ask was kept matches by the songs it played, in order
        made(hosted_export.export_spec(world_of.WS, timeline(50.0, sha="5"), world_of.USER))
        with transaction(engine, world_of.WS) as conn:
            older = hosted_paid.ask_identity([{"asset_id": "p"}, {"asset_id": "q"}])
            assert hosted_paid.export_paid(conn, world_of.WS, older, timeline(70.0, sha="5"))
            assert not hosted_paid.export_paid(conn, world_of.WS, older, timeline(70.0, sha="6"))
            count = conn.execute(sa.select(sa.func.count()).select_from(jobs)).scalar()
        assert count == 2
    finally:
        engine.dispose()


def test_a_seam_answer_names_the_techniques_its_worker_recorded():
    # the player's mix so far (planner.mix_variety) reads `clip.techniques`, so it names what the
    # hosted mix's ledger names; older records have none and their answers carry no such field
    from selecta import hosted_pairs

    assert hosted_pairs._techniques(["mashup", "kill_slam", 3, "", None]) == ["mashup", "kill_slam"]
    assert hosted_pairs._techniques(["x"] * 20) == ["x"] * 16
    assert hosted_pairs._techniques(None) == [] and hosted_pairs._techniques("mashup") == []
