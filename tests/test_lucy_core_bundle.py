"""The Lucy core's bundle: one profile's operations, tiers and tool text, shared with no other."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest
from weftai import BaseModel, FieldSpec, collection, define_operation
from weftai.schema.spec import object_schema, string_schema

from selecta.lucy import policy
from selecta.lucy.core import BoundText, Builder, Bundle, text_hash
from selecta.lucy.core import bundle as bundle_module


class Song(BaseModel):
    id: int
    title: str
    artist: str


def songs_collection(name: str = "songs"):
    return collection(
        name, Song, label=lambda s: f"{s.artist} - {s.title}", key=lambda s: str(s.id),
        description="Songs in a tiny test library.",
        fields=lambda _ctx: [FieldSpec(n, lambda item, n=n: getattr(item, n))
                             for n in ("title", "artist")],
    )


LIBRARY = [Song(id=1, title="Aurora", artist="Ada"), Song(id=2, title="Bloom", artist="Bo")]


def tiny(name: str = "cloud", description: str = "Every song.", save_tier: str = "save"):
    songs = songs_collection()
    builder = Builder(name)
    builder.define("songs.search", description, object_schema({}), songs,
                   lambda run: list(LIBRARY), title="Searching", family="search")
    builder.define("notes.keep", "Keep a note.", object_schema({"text": string_schema()}),
                   songs, lambda run: [], tier=save_tier, title="Keeping a note")
    builder.add_standard(songs, only={"filter", "count"})
    return builder.build()


def test_a_bundle_holds_its_operations_tiers_and_card_words():
    made = tiny()
    assert isinstance(made, Bundle) and made.name == "cloud"
    assert [op.name for op in made.operations] == [
        "songs.search", "notes.keep", "songs.filter", "songs.count"]
    assert dict(made.tiers) == {"songs.search": "read", "notes.keep": "save",
                                "songs.filter": "read", "songs.count": "read"}
    assert made.title_of("songs.search") == "Searching"
    assert made.title_of("songs.count") == "Counting songs"
    assert made.family_of("songs.search") == "search" and made.family_of("notes.keep") == "other"
    assert made.tier_of("notes.keep") == "save" and made.tier_of("songs.delete") == "destructive"
    with pytest.raises(TypeError):
        made.tiers["songs.search"] = "save"


def test_effects_and_annotations_follow_the_tier_as_local_define_does():
    made = tiny()
    read, write = made.registry().require("songs.search"), made.registry().require("notes.keep")
    assert read.effects == "read" and read.annotations["openWorld"] is False
    assert write.effects == "write"
    assert write.annotations == {"readOnly": False, "destructive": False, "idempotent": False,
                                 "openWorld": False}


def test_two_bundles_do_not_share_tiers_or_touch_the_module_map(monkeypatch):
    class Untouchable(dict):
        def _no(self, *args, **kwargs):
            raise AssertionError("the core read policy.OPERATION_TIERS")

        __getitem__ = get = __contains__ = __setitem__ = setdefault = __iter__ = _no

    monkeypatch.setattr(policy, "OPERATION_TIERS", Untouchable())
    one, two = tiny("cloud", save_tier="save"), tiny("venue", save_tier="propose")
    assert one.tiers["notes.keep"] == "save" and two.tiers["notes.keep"] == "propose"
    assert one.registry() is not two.registry()
    assert one.registry() is one.registry()
    assert one.bound().hash == two.bound().hash  # same words; tiers are the host's, not the text


def test_a_bundle_is_not_changed_by_its_builder_afterwards():
    songs = songs_collection()
    builder = Builder("cloud")
    builder.define("songs.search", "Every song.", object_schema({}), songs, lambda run: [])
    first = builder.build()
    builder.add_standard(songs)
    assert len(first.operations) == 1 and len(builder.build().operations) == 9


@pytest.mark.parametrize("tier", ["change", "play", "destructive", "admin"])
def test_a_tier_that_can_never_be_a_tool_is_refused(tier):
    songs = songs_collection()
    with pytest.raises(ValueError, match="can't be a tool"):
        Builder("cloud").define("songs.wipe", "No.", object_schema({}), songs, lambda run: [],
                                tier=tier)


def test_the_audit_refuses_a_tier_that_does_not_match_what_the_operation_declares():
    songs = songs_collection()
    writes = define_operation({"name": "songs.rename", "description": "Rename.",
                               "input": object_schema({}), "output": songs,
                               "run": lambda run: [], "effects": "write",
                               "annotations": {"openWorld": False, "destructive": False}})
    builder = Builder("cloud")
    builder.add(writes, tier="read")
    with pytest.raises(RuntimeError, match="songs.rename is read-tier but declares writes"):
        builder.build()

    reads = define_operation({"name": "songs.peek", "description": "Peek.",
                              "input": object_schema({}), "output": songs,
                              "run": lambda run: [], "annotations": {"openWorld": False}})
    builder = Builder("cloud")
    builder.add(reads, tier="propose")
    with pytest.raises(RuntimeError, match="declares itself a read"):
        builder.build()

    outside = define_operation({"name": "songs.fetch", "description": "Fetch.",
                                "input": object_schema({}), "output": songs,
                                "run": lambda run: []})
    builder = Builder("cloud")
    builder.add(outside, tier="read")
    with pytest.raises(RuntimeError, match="must not reach outside"):
        builder.build()
    with pytest.raises(RuntimeError, match="has no permission tier"):
        Bundle("cloud", (reads,), {}, {}, {})


def test_the_same_name_twice_is_refused():
    songs = songs_collection()
    builder = Builder("cloud")
    builder.add_standard(songs, only={"count"})
    with pytest.raises(ValueError, match="already in the cloud bundle"):
        builder.add_standard(songs, only={"count"})


def test_add_standard_adds_exactly_the_names_asked_for():
    songs = songs_collection()
    wanted = {"filter", "count", "countBy", "first", "pick", "details"}
    builder = Builder("cloud")
    added = builder.add_standard(songs, only=wanted)
    made = builder.build()
    assert {op.name for op in added} == {f"songs.{short}" for short in wanted}
    assert {op.name for op in made.operations} == {f"songs.{short}" for short in wanted}
    assert set(made.tiers.values()) == {"read"}

    everything = Builder("cloud")
    everything.add_standard(songs)
    assert len(everything.build().operations) == 8
    with pytest.raises(ValueError, match="no standard operation called"):
        Builder("cloud").add_standard(songs, only={"countby"})


def test_card_words_for_standard_operations_and_unknown_names():
    builder = Builder("local")
    builder.add_standard(songs_collection("tracks"), only={"filter"}, family="search",
                         subject="songs")
    builder.add_standard(songs_collection("proposalSongs"), only={"count"})
    builder.namespace("proposals", family="planning")
    builder.namespace("proposals.revise", family="revision")
    made = builder.build()
    assert made.title_of("tracks.filter") == "Filtering songs"
    assert made.family_of("tracks.filter") == "search"
    assert made.title_of("proposalSongs.count") == "Counting proposal songs"
    assert made.family_of("proposalSongs.count") == "other"
    # a model can write any name; a card still gets sensible words
    assert made.title_of("tracks.bogus") == "Working on songs"
    assert made.title_of("nothing.first") == "Taking the first results"
    assert made.family_of("proposals.revise.now") == "revision"
    assert made.family_of("proposals.plan") == "planning"
    assert made.family_of("nothing.first") == "other"


def test_the_bound_text_is_computed_once_and_each_caller_gets_its_own_schema(monkeypatch):
    calls = []
    real = bundle_module.bind_tool

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(bundle_module, "bind_tool", counting)
    made = tiny()
    first, second = made.bound(), made.bound()
    assert isinstance(first, BoundText) and len(calls) == 1
    assert first == second and first.schema is not second.schema
    assert first.hash == text_hash(first.description, first.schema)
    assert "songs.search" in first.description and first.schema["type"] == "object"
    first.schema["poisoned"] = True
    assert "poisoned" not in made.bound().schema and made.bound().hash == first.hash
    with pytest.raises(AttributeError):
        first.hash = "other"
    made.bound(dialect="anthropic")
    made.bound(dialect="anthropic")
    assert len(calls) == 2


def test_the_hash_is_stable_across_a_rebuild_and_follows_the_words():
    assert tiny().bound().hash == tiny().bound().hash
    assert tiny().bound(dialect="anthropic").hash == tiny().bound(dialect="anthropic").hash
    assert tiny().bound().hash != tiny().bound(dialect="anthropic").hash
    assert tiny().bound().hash != tiny(description="Every song there is.").bound().hash


def test_a_variant_narrows_the_tool_and_cannot_return_another_predicates_text():
    made = tiny()

    def reads_only(operation):
        return made.tier_of(operation.name) == "read"

    full, narrow = made.bound(), made.bound(include=reads_only, variant="reads")
    assert "notes.keep" in full.description and "notes.keep" not in narrow.description
    assert narrow.hash != full.hash
    assert made.bound(include=reads_only, variant="reads") == narrow
    # the same variant name with a different predicate is a different text, never a stale one
    only_search = made.bound(include=lambda op: op.name == "songs.search", variant="reads")
    assert "songs.count" not in only_search.description and only_search.hash != narrow.hash


def test_the_bound_cache_stays_small(monkeypatch):
    monkeypatch.setattr(bundle_module, "BOUND_CACHE_MAX", 3)
    made = tiny()
    for number in range(8):
        made.bound(variant=f"v{number}")
    assert len([key for key in made._cache if key != "registry"]) == 3
    assert made.bound(variant="v0").hash == made.bound().hash


SCRIPT = """
from weftai import BaseModel, FieldSpec, collection
from weftai.schema.spec import object_schema, string_schema
from selecta.lucy.core import Builder

class Song(BaseModel):
    id: int
    title: str

songs = collection("songs", Song, label=lambda s: s.title, key=lambda s: str(s.id),
                   description="Songs.",
                   fields=lambda _ctx: [FieldSpec("title", lambda item: item.title)])
builder = Builder("cloud")
builder.define("songs.search", "Every song.", object_schema({"text": string_schema().optional()}),
               songs, lambda run: [])
builder.add_standard(songs, only={"filter", "count", "countBy", "first", "pick", "details"})
made = builder.build()
print(made.bound().hash, made.bound(dialect="anthropic").hash)
"""


def test_the_hash_is_the_same_in_another_process_whatever_the_hash_seed():
    seen = set()
    for seed in ("0", "4242"):
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=120,
            env={**os.environ, "PYTHONHASHSEED": seed}, check=False)
        assert done.returncode == 0, done.stderr
        seen.add(done.stdout.strip())
    assert len(seen) == 1 and len(seen.pop().split()) == 2


class Ctx:
    def __init__(self, made):
        self.steps_run, self.finished_steps, self.attempt = 0, set(), 1
        self.data, self.bundle, self.events = None, made, []

    def emit(self, type, payload, step=None):
        self.events.append((type, payload, step))


PLAN = {"steps": [{"id": "all", "op": "songs.search", "input": {}},
                  {"id": "n", "op": "songs.count", "input": {"from": "$all"}}]}


def run(runtime, made, plan=PLAN, session="s"):
    return asyncio.run(runtime.execute(
        plan, {"ctx": Ctx(made), "session": {"id": session}, "allowWrites": True}))


def test_each_runtime_is_new_and_has_its_own_store():
    made = tiny()
    one, two = made.runtime(), made.runtime()
    assert one is not two and one.store is not two.store
    assert one.registry is two.registry is made.registry()
    assert run(one, made)["ok"]
    assert [kept["id"] for kept in one.store.list("s")] == ["all", "n"]
    assert two.store.list("s") == []
    # a step of another runtime's plan is not there to refer to
    later = run(two, made, {"steps": [{"id": "n", "op": "songs.count",
                                       "input": {"from": "$all"}}]})
    assert not later["ok"]


def test_a_runtime_takes_the_store_and_the_limits_it_is_given():
    from weftai import create_memory_store

    made = tiny()
    store = create_memory_store()
    assert made.runtime(store=store).store is store
    assert run(made.runtime(store=store), made)["ok"]
    assert run(made.runtime(store=store), made, {"steps": [
        {"id": "again", "op": "songs.count", "input": {"from": "$all"}}]})["ok"]
    tight = made.runtime(limits={"maxSteps": 1})
    assert not run(tight, made)["ok"]
    assert run(made.runtime(), made)["ok"]  # the limit belonged to that runtime only


def test_plans_are_kept_for_a_rerun_unless_the_caller_says_none():
    made = tiny()
    rerun = {"rerun": "n", "steps": []}
    keeping = made.runtime()
    assert run(keeping, made)["ok"]
    assert run(keeping, made, rerun)["ok"]
    none = made.runtime(plans=None)
    assert run(none, made)["ok"]
    assert not run(none, made, rerun)["ok"]
