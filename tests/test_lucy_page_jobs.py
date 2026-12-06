"""Lucy's page jobs, page hooks, local seeds and metered routing (ADR-0490 phase 5).

The schema, required-field and wrong-kind reference tests of every new operation run with every
other operation's in `tests/test_lucy_contracts.py`. Here: what each operation does on a made-up
library with no database (a pair the member rated no is never suggested, provenance resolves to
the songs a result was computed from, the caps hold), which turns are offered them, which
hooks a page shows, the desktop's seeds, and how a metered turn is routed.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest

from selecta import flags
from selecta.ai import gateway
from selecta.ai.registry import RequestClass
from selecta.lucy import (
    cloud_jobs,
    cloud_jobs_music,
    cloud_memory_ops,
    cloud_ops,
    cloud_port,
    cloud_weft,
    hooks,
    local_seeds,
)
from selecta.lucy.cloud_port import CloudData, CurrentMix, MixSong
from selecta.lucy.page_context import PageContext
from selecta.taste.graph import TasteSnapshot

FACTS = {
    1: {"bpm": 120.0, "key": "8A", "energy": 0.5},
    2: {"bpm": 140.0, "key": "2B", "energy": 0.9},
    3: {"bpm": 128.0, "key": "8A", "energy": 0.6},
    4: {"bpm": 124.0, "key": "9A", "energy": 0.55},
    5: {"bpm": 126.0, "key": "8A", "energy": 0.62},
    6: {"bpm": 132.0, "key": "9A", "energy": 0.7},
}


class Catalogue:
    """A Cloud turn's context with a made-up catalogue and no database."""

    engine, workspace_id, conversation_id, turn_id = None, "w", "c", None

    def __init__(self, count: int = 6, **marks: set[int]) -> None:
        self.rows = [{"id": i, "title": f"Song {i}", "artist": f"Artist {i}", "album": None,
                      "duration_s": 240.0, "never": i in marks.get("never", set()),
                      "set_aside": i in marks.get("aside", set())} for i in range(1, count + 1)]
        self.seen_ids: set[int] = set()
        self.proposed: list[str] = []

    def songs(self) -> list[dict]:
        return self.rows

    def by_id(self) -> dict[int, dict]:
        return {row["id"]: row for row in self.rows}


def data_for(mix: list[int], *, rated_no=(), facts=FACTS, **marks) -> CloudData:
    data = CloudData(Catalogue(**marks), measured=facts)
    data._place = lambda ids: None  # where songs are kept: none known
    data._taste = TasteSnapshot(harmonic_no=tuple(rated_no))
    data._mix = CurrentMix("m", "r", "Friday", tuple(
        MixSong(position=at, song_id=song, title=f"Song {song}", artist=f"Artist {song}",
                minutes=4.0) for at, song in enumerate(mix, 1)))
    proposed: list[dict] = []

    def propose(operation, mix_id, base, name, order, summary):
        proposed.append({"operation": operation, "order": order})
        return {"songs": len(order), "minutes": len(order) * 4, "kind": "change"}

    data._propose = propose
    data.proposed_here = proposed
    return data


class Turn:
    """What the hooks and the operations ask of a turn (`core.port.TurnCtx`)."""

    def __init__(self, data: CloudData, text: str = "", playing: int | None = None) -> None:
        self.data, self.bundle = data, cloud_ops.bundle()
        self.steps_run, self.finished_steps, self.attempt = 0, set(), 1
        self.said: dict = {}
        self.refusals: dict = {}
        page = None if playing is None else PageContext(playing_song_id=playing)
        self.job = SimpleNamespace(text=text, page=page)

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        pass


def run(turn: Turn, steps: list[dict], *, writes: bool = True) -> dict:
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1})
    cloud_ops.seed(runtime.store, "s", turn.data)
    return asyncio.run(runtime.execute({"steps": steps}, {
        "ctx": turn, "session": {"id": "s"}, "allowWrites": writes}))


@pytest.fixture(autouse=True)
def no_playback(monkeypatch):
    """What plays comes from the page alone: there is no playback session without a database."""
    from selecta.lucy import cloud_seeds

    def playing(data, page):
        mix = data.current_mix()
        song = getattr(page, "playing_song_id", None)
        return next((s.position for s in mix.songs if s.song_id == song), None) if mix else None

    monkeypatch.setattr(cloud_seeds, "playing_position", playing)


# The music rules ------------------------------------------------------------------------------


def test_a_pair_the_member_rated_no_is_rough_and_never_a_bridge():
    no = {cloud_jobs_music.pair(1, 3)}
    assert cloud_jobs_music.judge(3, 1, FACTS, no, set()).verdict == "you said no"
    assert cloud_jobs_music.judge(1, 5, FACTS, set(), set()).verdict == "smooth"
    assert cloud_jobs_music.judge(1, 2, FACTS, set(), set()).verdict == "rough"
    assert cloud_jobs_music.judge(1, 9, FACTS, set(), set()).verdict == "unknown"
    songs = [{"id": i} for i in FACTS]
    free = cloud_jobs_music.bridges(1, 2, songs, FACTS, set())
    assert free and 3 in free
    blocked = cloud_jobs_music.bridges(1, 2, songs, FACTS, {cloud_jobs_music.pair(3, 1)})
    assert 3 not in blocked and 1 not in blocked and 2 not in blocked


def test_half_and_double_time_count_as_the_same_beat():
    assert cloud_jobs_music.tempo_gap(70.0, 140.0) == pytest.approx(0.0)
    assert cloud_jobs_music.tempo_gap(None, 120.0) is None
    assert cloud_jobs_music.key_steps("8A", "9B") == 2
    assert cloud_jobs_music.key_steps("bad", "8A") is None


def test_chapters_cover_the_mix_in_order():
    order = [1, 3, 5, 4, 6, 2]
    named = cloud_jobs_music.chapters(order, {}, FACTS, 3)
    assert [(first, last) for _name, first, last in named] == [(1, 2), (3, 4), (5, 6)]
    assert "peak" in [name for name, _first, _last in named]


# The operations -------------------------------------------------------------------------------


def test_the_audit_never_suggests_a_pair_rated_no_and_resolves_to_the_rough_songs():
    data = data_for([1, 2, 3], rated_no=[(1, 3), (3, 2)])
    result = run(Turn(data), [
        {"id": "audit", "op": "seams.audit", "input": {}},
        {"id": "n", "op": "mixSongs.count", "input": {"from": "$audit"}},
    ])
    assert result["ok"], result["text"]
    audit, count = result["steps"]
    rows = audit["data"]["transitions"]
    assert [(row["from"], row["into"], row["verdict"]) for row in rows] == [
        (1, 2, "rough"), (2, 3, "you said no")]
    # song 3 sits between 1 and 2 best, but the member said no to 1 with 3
    assert all(row.get("try") != "Artist 3 - Song 3" for row in rows)
    assert audit["type"] == "mixSongs" and [s.song_id for s in audit["items"]] == [1, 2, 3]
    assert count["data"] == 3  # provenance: $audit is the songs at rough transitions


def test_bridges_need_measured_facts_and_leave_the_mix_out():
    data = data_for([1, 2])
    store_mix = data.current_mix().songs
    result = run(Turn(data), [{"id": "b", "op": "transitions.bridges",
                               "input": {"seam": "$mix"}}])
    assert result["ok"], result["text"]
    found = [t.id for t in result["steps"][0]["items"]]
    assert found and not set(found) & {s.song_id for s in store_mix}
    bare = data_for([1, 2], facts={})
    refused = run(Turn(bare), [{"id": "b", "op": "transitions.bridges", "input": {"seam": "$mix"}}])
    assert "not measured" in refused["steps"][0]["error"]


def test_bridges_take_a_seam_or_two_songs_never_neither():
    result = run(Turn(data_for([1, 2])), [{"id": "b", "op": "transitions.bridges", "input": {}}])
    assert not result["ok"] and result["steps"] == []
    assert any(issue["code"] == "step.invalid_input" for issue in result["issues"])


def test_live_steer_lifts_after_the_song_playing_and_proposes_once():
    data = data_for([1, 3])
    result = run(Turn(data, playing=1), [{"id": "go", "op": "proposals.liveSteer",
                                          "input": {"direction": "lift", "songs": 2}}])
    assert result["ok"], result["text"]
    [step] = result["steps"]
    added = [t.id for t in step["items"]]
    assert len(added) == 2 and 3 not in added and 1 not in added
    assert data.proposed_here[0]["order"][1:3] == added  # straight after the song playing
    assert FACTS[added[0]]["energy"] >= FACTS[1]["energy"]


def test_live_steer_needs_something_playing_and_caps_its_songs():
    data = data_for([1, 3])
    stopped = run(Turn(data), [{"id": "go", "op": "proposals.liveSteer",
                                "input": {"direction": "calm"}}])
    assert "steer" in stopped["steps"][0]["error"] and not data.proposed_here
    too_many = run(Turn(data, playing=1), [{"id": "go", "op": "proposals.liveSteer",
                                            "input": {"direction": "lift", "songs": 9}}])
    assert not too_many["ok"] and too_many["steps"] == []


def test_chapters_and_hygiene_are_grouped_counts_with_their_songs():
    data = data_for([1, 3, 5, 4], never={2}, aside={6})
    result = run(Turn(data), [
        {"id": "ch", "op": "mixes.planChapters", "input": {"chapters": 2}},
        {"id": "hy", "op": "library.hygiene", "input": {}},
    ])
    assert result["ok"], result["text"]
    chapters, hygiene = result["steps"]
    assert chapters["kind"] == "groups" and sum(g["count"] for g in chapters["data"]) == 4
    assert {g["key"]: g["count"] for g in hygiene["data"]} == {
        "marked never play": 1, "set aside as not music": 1}
    assert sorted(t.id for t in hygiene["items"]) == [2, 6]
    caps = run(Turn(data), [{"id": "ch", "op": "mixes.planChapters", "input": {"chapters": 9}}])
    assert not caps["ok"] and caps["steps"] == []


def test_cleanup_takes_out_only_what_wont_play_well():
    data = data_for([1, 2, 3, 6], never={2}, aside={6})
    result = run(Turn(data), [{"id": "t", "op": "proposals.cleanup",
                               "input": {"drop": ["never_play"]}}])
    assert result["ok"], result["text"]
    assert data.proposed_here[0]["order"] == [1, 3, 6]
    assert [s.song_id for s in result["steps"][0]["items"]] == [2]
    tidy = data_for([1, 3])
    refused = run(Turn(tidy), [{"id": "t", "op": "proposals.cleanup", "input": {}}])
    assert "Nothing in the current mix" in refused["steps"][0]["error"]


def test_weaving_requests_reads_songs_and_votes_only():
    from selecta.lucy.cloud_requests import RoomRequest

    data = data_for([1, 3])
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1})
    asked = (RoomRequest(song_id=5, title="Song 5", artist="Artist 5", votes=3),
             RoomRequest(song_id=4, title="Song 4", artist="Artist 4", votes=1),
             RoomRequest(song_id=3, title="Song 3", artist="Artist 3", votes=9))
    runtime.store.set("s", {"id": "requests", "operation": "room.requests", "kind": "collection",
                            "type": "requests", "data": asked, "items": asked, "count": 3,
                            "notices": (), "storedAt": time.time() * 1000})
    result = asyncio.run(runtime.execute({"steps": [
        {"id": "w", "op": "proposals.weaveRequests", "input": {"from": "$requests"}}]},
        {"ctx": Turn(data, playing=1), "session": {"id": "s"}, "allowWrites": True}))
    assert result["ok"], result["text"]
    assert sorted(t.id for t in result["steps"][0]["items"]) == [4, 5]  # 3 is already in the mix
    assert data.proposed_here[0]["order"][0] == 1 and data.proposed_here[0]["order"][-1] == 3
    assert set(RoomRequest.model_fields) == {"song_id", "title", "artist", "votes", "status"}


def test_writes_are_refused_when_proposals_are_off():
    data = data_for([1, 2, 3], never={2})
    result = run(Turn(data), [{"id": "t", "op": "proposals.cleanup", "input": {}}], writes=False)
    assert not result["ok"] and not data.proposed_here


def test_memory_is_kept_only_when_the_message_asks():
    data = data_for([1, 2])
    refused = run(Turn(data, text="no explicit songs before 9pm"), [
        {"id": "m", "op": "memory.remember", "input": {"rule": "No explicit songs before 9pm"}}])
    assert "remember" in refused["steps"][0]["error"]
    assert cloud_memory_ops.asked_to_remember("From now on, no explicit songs before 9pm")
    assert not cloud_memory_ops.asked_to_remember("play something explicit")


# Which turns are offered them -----------------------------------------------------------------


def offered(binding) -> set[str]:
    return {op.name for op in cloud_ops.bundle().operations if binding.include(op)}


def test_with_jobs_off_no_page_job_is_offered_and_the_tool_is_unchanged():
    base = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed")
    for slice in ("", "rooms", "listen", "edit"):
        off = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed", slice=slice)
        assert not offered(off) & (cloud_jobs.JOB_OPS | cloud_memory_ops.MEMORY_OPS)
    assert base.version == cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed",
                                              slice="listen").version  # no listen slice off


def test_each_page_is_offered_only_its_own_jobs_and_finds_its_tool_again():
    for page, own in cloud_jobs.JOB_SLICES.items():
        on = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed", slice=page,
                                jobs=True)
        jobs = offered(on) & cloud_jobs.PAGE_OWNED
        assert jobs == set(own), page
        assert cloud_weft.binding_for(on.version, True).slice == page
    common = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed", jobs=True)
    assert not offered(common) & cloud_jobs.PAGE_OWNED
    memory = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed", jobs=True,
                                memory=True)
    assert cloud_memory_ops.MEMORY_OPS <= offered(memory)
    read_only = cloud_weft.binding(proposals_on=False, dialect="loose", ops="trimmed",
                                   slice="listen", jobs=True)
    assert "proposals.liveSteer" not in offered(read_only)


# Hooks ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("page", "shown"), [
    ({"surface": "listen", "playing_song_id": 4}, ["listen_steer", "listen_bridge"]),
    ({"surface": "listen"}, []),
    ({"surface": "edit", "selected_seam_index": 3}, ["edit_seam"]),
    ({"surface": "edit"}, ["edit_audit"]),
    ({"surface": "library", "selected_song_ids": [1, 2]}, ["library_sequence", "library_tidy"]),
    ({"surface": "library"}, ["library_tidy"]),
    ({"surface": "rooms", "room_id": "r1"}, ["rooms_weave", "rooms_energy"]),
    ({"surface": "rooms"}, []),
    ({"surface": "nowhere"}, []),
])
def test_a_page_shows_only_the_hooks_its_gate_lets_through(page, shown):
    assert hooks.shown(PageContext.model_validate(page)) == shown
    assert hooks.shown(None) == []


def test_every_hook_question_is_closed_and_at_most_two_show():
    for surface in ("listen", "edit", "library", "rooms"):
        batch = hooks.questions(surface)
        assert all(question.prompt.count("?") == 1 for question in batch.questions)
    assert hooks.MOST == 2 and hooks.GATE.fail_open is False


# Local seeds ----------------------------------------------------------------------------------


class Store:
    def __init__(self) -> None:
        self.kept: dict[str, Any] = {"selected": {"stale": True}}

    def set(self, session, result):
        self.kept[result["id"]] = result

    def delete(self, session, name):
        return self.kept.pop(name, None) is not None


def test_local_seeds_are_the_librarys_own_songs_only(monkeypatch):
    from selecta.lucy import scope_ops, tools

    songs = {i: SimpleNamespace(id=i, title=f"Song {i}", artist="A", genre=None, bpm=120.0,
                                duration=200.0, camelot="8A") for i in (1, 2, 3)}
    lib = SimpleNamespace(by_id=songs, traits={}, plays={}, history_enabled=False, years={})
    ctx = SimpleNamespace(lib=lambda: lib)
    monkeypatch.setattr(scope_ops, "_items", lambda ctx: ([{"song_id": 1}, {"song_id": 3}], "m"))
    flags.use("+lucy.local_seeds")
    try:
        store = Store()
        page = PageContext(playing_song_id=3, selected_song_ids=[2, 99], selected_seam_index=1)
        said = local_seeds.seed(store, "s", ctx, page)
        assert [t.id for t in store.kept["playing"]["items"]] == [3]
        assert [t.id for t in store.kept["selected"]["items"]] == [2]
        assert [t.id for t in store.kept["selectedSeam"]["items"]] == [1, 3]
        assert store.kept["selected"]["type"] == tools.Tracks.name and len(said) == 3
        flags.use("-lucy.local_seeds")
        again = Store()
        assert local_seeds.seed(again, "s", ctx, page) == [] and "selected" not in again.kept
    finally:
        flags.use(None)


# Metered routing ------------------------------------------------------------------------------


def test_a_metered_turn_routes_by_its_class_only_with_the_routed_map_on():
    flags.use("-lucy.hybrid_routing")
    try:
        assert gateway.metered_class(RequestClass.DEEP_PLAN) is RequestClass.EVERYDAY
        flags.use("+lucy.cloud_conversation +cloud.local_media +lucy.hybrid_routing")
        assert gateway.metered_class(RequestClass.DEEP_PLAN) is RequestClass.DEEP_PLAN
        assert gateway.metered_class(RequestClass.QUICK) is RequestClass.QUICK
    finally:
        flags.use(None)


def test_the_page_jobs_have_their_flags():
    known = flags.registry()
    for flag_id in (cloud_jobs.FLAG, "lucy.page_hooks", "lucy.reruns", "lucy.staff_trace",
                    local_seeds.FLAG):
        assert flag_id in known, flag_id
    assert known[cloud_jobs.FLAG].requires == ("lucy.dj_tools",)
    assert cloud_port.MEASURED_FIELDS == (
        "bpm", "key", "energy", "blendable", "intro_bars", "outro_bars")
