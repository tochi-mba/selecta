"""Contract and tier tests for every operation of every Lucy bundle (ADR-0490 LR-0490-12).

For the local, Cloud and venue bundles: the tier audit runs on each (this also closes the gap
LU-335-01 noted); each operation has a description and an object schema its own examples fit;
a missing required field is a field error naming the field, before anything runs; a reference
to a result of the wrong kind is refused before anything runs; and the caps hold (steps per
plan, songs per proposal, searches per step, songs per zone search). None of this needs a
database: an invalid plan never reaches an operation.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest

from selecta.lucy import cloud_ops, cloud_port, policy, tools, venue_bundle
from selecta.lucy.cloud_port import MAX_QUERIES, CloudData, Refused, Track
from selecta.mix_contract import MAX_SONGS

BUNDLES = {"local": tools.bundle, "cloud": cloud_ops.bundle, "venue": venue_bundle.bundle}


def every_operation() -> list[tuple[str, str]]:
    return [(profile, op.name) for profile, make in BUNDLES.items() for op in make().operations]


def every_reference() -> list[tuple[str, str, str, str]]:
    """(profile, operation, field, the collection the field expects) for each top-level ref that
    names one. An untyped ref takes any collection, so it has no wrong kind to refuse."""
    found = []
    for profile, make in BUNDLES.items():
        for op in make().operations:
            for field, spec in op.input.shape.items():
                meta = getattr(spec, "ref_meta", None)
                if meta and meta.get("target") is not None:
                    found.append((profile, op.name, field, meta["target"].name))
    return found


def untyped_references() -> list[tuple[str, str, str]]:
    """(profile, operation, field) for each top-level ref that takes any collection."""
    return [(profile, op.name, field)
            for profile, make in BUNDLES.items() for op in make().operations
            for field, spec in op.input.shape.items()
            if getattr(spec, "ref_meta", None) and spec.ref_meta.get("target") is None]


def test_only_actions_that_wait_for_the_person_take_any_collection():
    """Lucy's actions take songs from the library or the mix alike (`$found[1]`, `$mix[5]`), so
    their refs are untyped. Every other operation names the collection it reads, and a step that
    passes the wrong kind is refused before anything runs (the test below)."""
    loose = untyped_references()
    assert loose, "the action operations take untyped refs"
    for profile, name, _field in loose:
        op = BUNDLES[profile]().registry().require(name)
        assert op.effects == "write" and op.approval is not None, name


class Ctx:
    """What the core asks of a turn; an invalid plan touches none of it but the hooks'."""

    def __init__(self, **extra: Any) -> None:
        self.steps_run, self.finished_steps, self.attempt, self.events = 0, set(), 1, []
        self.__dict__.update(extra)

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        self.events.append((type, payload, step))


def run(bundle: Any, steps: list[dict], ctx: Ctx | None = None, *, limits=None,
        stored: dict | None = None) -> dict:
    runtime = bundle.runtime(limits=limits or {"maxParallel": 1})
    for name, (kind, items) in (stored or {}).items():
        runtime.store.set("s", {"id": name, "operation": "seed", "kind": "collection",
                                "type": kind, "data": tuple(items), "items": tuple(items),
                                "count": len(items), "notices": (),
                                "storedAt": time.time() * 1000})
    return asyncio.run(runtime.execute({"steps": steps}, {
        "ctx": ctx or Ctx(), "session": {"id": "s"}, "allowWrites": True}))


# Tiers ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", sorted(BUNDLES))
def test_the_tier_audit_runs_for_every_bundle(profile):
    bundle = BUNDLES[profile]()
    assert policy.audit(list(bundle.operations), bundle.tiers) == []
    assert set(bundle.tiers) == {op.name for op in bundle.operations}
    for op in bundle.operations:
        tier = bundle.tiers[op.name]
        assert tier in policy.TIERS and tier not in policy.NEVER_TOOLS
        assert (op.effects == "read") == (tier == "read")
        assert op.annotations["openWorld"] is False
    assert bundle.tier_of("songs.delete") == "destructive"  # a name it does not know


def test_each_profile_has_its_own_tiers_and_shares_nothing():
    local, cloud, venue = (BUNDLES[name]() for name in ("local", "cloud", "venue"))
    assert set(venue.tiers.values()) == {"read", "propose"}
    assert venue.tiers["venue.rules.suggest"] == "propose"
    assert len({id(local.registry()), id(cloud.registry()), id(venue.registry())}) == 3
    assert not set(venue.tiers) & set(cloud.tiers)
    collections = {
        name: {spec.ref_meta["target"].name for op in BUNDLES[name]().operations
               for spec in op.input.shape.values()
               if getattr(spec, "ref_meta", None) and spec.ref_meta.get("target") is not None}
        for name in BUNDLES}
    assert collections["venue"] == {"venueSongs"}
    assert not collections["venue"] & (collections["cloud"] | collections["local"])
    # local tiers are read from its bundle, never from a shared table
    assert not hasattr(policy, "OPERATION_TIERS")
    assert policy.tier_of("proposals.plan") == local.tier_of("proposals.plan") == "propose"
    assert policy.tier_of("venue.rules.suggest") == "propose"


# Schemas and field errors ---------------------------------------------------------------------


@pytest.mark.parametrize(("profile", "name"), every_operation())
def test_each_operation_has_a_schema_its_examples_fit(profile, name):
    op = BUNDLES[profile]().registry().require(name)
    assert op.description.strip() and op.input.kind == "object"
    for example in op.examples:
        parsed = op.input.safe_parse(example.input)
        assert parsed.success, (name, example.input, parsed.issues)


@pytest.mark.parametrize(("profile", "name"), every_operation())
def test_a_missing_field_is_a_field_error_that_names_it(profile, name):
    bundle = BUNDLES[profile]()
    op = bundle.registry().require(name)
    required = {field for field, spec in op.input.shape.items()
                if spec.kind not in ("optional", "default")}
    result = run(bundle, [{"id": "s", "op": name, "input": {}}])
    if not required and op.input.safe_parse({}).success:
        return  # nothing is required: an empty input is a whole one
    assert not result["ok"] and result["steps"] == []
    invalid = [issue for issue in result["issues"] if issue["code"] == "step.invalid_input"]
    assert invalid and all(issue["message"] for issue in invalid)
    named = {issue["path"][0] for issue in invalid if issue.get("path")}
    # a field error names the field; a rule over several fields says what to give instead
    assert named <= required and (named or not required)


def _filled(op: Any, field: str) -> dict[str, Any]:
    """An input whose only fault is `field`: every other required field given a value of its
    kind, and every reference pointing at the same wrong result."""
    given: dict[str, Any] = {}
    for name, spec in op.input.shape.items():
        if spec.kind in ("optional", "default"):
            continue
        if name == field or getattr(spec, "ref_meta", None):
            given[name] = "$decoy"
        elif spec.kind == "array":
            given[name] = [1]
        elif spec.kind in ("number", "integer"):
            given[name] = 1
        else:
            given[name] = "title"
    return given


@pytest.mark.parametrize(("profile", "name", "field", "wanted"), every_reference())
def test_a_reference_of_the_wrong_kind_is_refused_before_anything_runs(profile, name, field,
                                                                       wanted):
    op = BUNDLES[profile]().registry().require(name)
    result = run(BUNDLES[profile](), [{"id": "s", "op": name, "input": _filled(op, field)}],
                 stored={"decoy": ("decoys", [])})
    assert not result["ok"] and result["steps"] == []
    mismatch = [issue for issue in result["issues"] if issue["code"] == "ref.type_mismatch"]
    at = [issue for issue in mismatch if issue["path"] == (field,)]
    assert at and wanted in at[0]["message"]


def test_a_nested_reference_of_the_wrong_kind_is_refused_too():
    song = Track(id=1, title="Ye", artist="Burna Boy")
    result = run(cloud_ops.bundle(), [
        {"id": "s", "op": "proposals.change", "input": {"move": {"from": "$found", "to": 1}}}],
        stored={"found": ("tracks", [song])})
    assert not result["ok"]
    assert any(issue["code"] == "ref.type_mismatch" for issue in result["issues"])


@pytest.mark.parametrize(("profile", "kind", "item", "unknown"), [
    ("cloud", "tracks", Track(id=1, title="Ye", artist="Burna Boy"), "genre"),
    ("local", "tracks", tools.Track(id=1, title="Ye", artist="Burna Boy"), "colour"),
    ("venue", "venueSongs", venue_bundle.VenueSong(song_id="1", title="Ye", artist="B"),
     "genre"),
])
def test_a_field_a_collection_does_not_have_says_which_it_has(profile, kind, item, unknown):
    result = run(BUNDLES[profile](), [
        {"id": "g", "op": f"{kind}.filter",
         "input": {"from": "$found", "filters": [{"field": unknown, "value": "x"}]}}],
        stored={"found": (kind, [item])})
    [step] = result["steps"]
    assert step["status"] != "ok"
    assert f"Unknown field '{unknown}' on {kind}. Available fields: title" in step["error"]


# Caps -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", sorted(BUNDLES))
def test_a_plan_longer_than_the_cap_is_refused_whole(profile):
    bundle = BUNDLES[profile]()
    first = next(op.name for op in bundle.operations if bundle.tiers[op.name] == "read")
    steps = [{"id": f"s{i}", "op": first, "input": {}} for i in range(4)]
    result = run(bundle, steps, limits={"maxParallel": 1, "maxSteps": 3})
    assert not result["ok"] and result["steps"] == []
    assert result["issues"][0]["code"] == "plan.too_many_steps"


class Catalogue:
    """A Cloud turn's context with a made-up catalogue and no database."""

    engine, workspace_id, conversation_id, turn_id = None, "w", "c", None

    def __init__(self, count: int) -> None:
        self.rows = [{"id": i, "title": f"Song {i}", "artist": "Artist", "album": None,
                      "duration_s": 60.0, "never": False} for i in range(1, count + 1)]
        self.seen_ids: set[int] = set()
        self.proposed: list[str] = []

    def songs(self) -> list[dict]:
        return self.rows

    def by_id(self) -> dict[int, dict]:
        return {row["id"]: row for row in self.rows}


def test_cloud_caps_the_songs_of_a_proposal_and_writes_nothing():
    data = CloudData(Catalogue(MAX_SONGS + 1))
    tracks = [Track(id=row["id"], title=row["title"], artist=row["artist"])
              for row in data.ctx.rows]
    with pytest.raises(Refused, match=f"at most {MAX_SONGS} songs"):
        data.propose_new(tracks, name="Too long")
    with pytest.raises(Refused, match="at least two songs"):
        data.propose_new(tracks[:1], name="Too short")
    assert data.done == {} and data.ctx.proposed == []


def test_cloud_runs_at_most_its_cap_of_searches_in_one_step(monkeypatch):
    monkeypatch.setattr(CloudData, "_place", lambda self, ids: None)
    data = CloudData(Catalogue(3))
    found, notices = data.search(queries=[f"Song {i}" for i in range(1, MAX_QUERIES + 3)])
    assert f"Only the first {MAX_QUERIES} searches ran" in notices[0]
    assert len(found) == 3


def test_a_zone_search_is_capped_and_the_zone_comes_from_the_turn(monkeypatch):
    from selecta.business.content import lucy_venue

    asked: list = []

    def tracks(conn, scope, text=""):
        asked.append((conn, scope, text))
        return [{"song_id": i, "title": f"Song {i}", "artist": "A", "bpm": 100.0,
                 "energy": 0.5} for i in range(venue_bundle.MAX_SONGS + 50)]

    monkeypatch.setattr(lucy_venue, "venue_tracks", tracks)
    zone = SimpleNamespace(conn="the zone's connection", scope="the zone's scope")
    result = run(venue_bundle.bundle(), [
        {"id": "s", "op": "venue.tracks.search",
         "input": {"text": "Song", "zone_id": "someone else's zone"}}], Ctx(venue=zone))
    assert result["ok"], result["text"]
    assert result["steps"][0]["count"] == venue_bundle.MAX_SONGS
    assert asked == [("the zone's connection", "the zone's scope", "Song")]


def test_venue_rule_suggestions_are_propose_tier_and_need_writes(monkeypatch):
    from selecta.business.content import lucy_venue

    monkeypatch.setattr(lucy_venue, "suggest_rule_change",
                        lambda conn, scope, words: {"status": "needs_manager_approval"})
    bundle = venue_bundle.bundle()
    runtime = bundle.runtime()
    zone = SimpleNamespace(conn=None, scope=None)
    refused = asyncio.run(runtime.execute(
        {"steps": [{"id": "s", "op": "venue.rules.suggest", "input": {"suggestion": "x"}}]},
        {"ctx": Ctx(venue=zone), "session": {"id": "s"}, "allowWrites": False}))
    assert not refused["ok"]
    allowed = run(bundle, [{"id": "s", "op": "venue.rules.suggest",
                            "input": {"suggestion": "Allow explicit songs after 10pm"}}],
                  Ctx(venue=zone))
    assert allowed["ok"] and allowed["steps"][0]["data"] == {
        "status": "needs_manager_approval"}


def test_the_cloud_port_names_its_measured_fields_only():
    assert cloud_port.MEASURED_FIELDS == (
        "bpm", "key", "energy", "blendable", "intro_bars", "outro_bars")
    assert cloud_port.TAG_FIELDS == ("genre", "family", "year")
