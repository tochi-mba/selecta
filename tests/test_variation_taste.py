"""The listener's ratings learned per variation of a move (T-20261204-9482).

The memory keeps Good and Bad by move and by variation name (a seam record's `variations`), a
disliked variation gives way to the next best before the planner leans away from the move, and
every studio's seam record names the variations it was made with.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest
from support.move_variations import _at, _cue, _song
from support.reel import _vocals_out

from selecta import flags
from selecta import seams as seams_module
from selecta.audit.checks import AuditReport
from selecta.cloud_brain import planning
from selecta.config import Settings
from selecta.planner_core import variations
from selecta.planner_core.memory import VARIATION_SHARE, SeamMemory, _taste
from selecta.planner_core.variations import exits
from selecta.seam_kinds import SeamRequest
from selecta.workers import engine_handlers

DRAGGED = _at(a_sings_end=0.8, a_trend=-0.1, outro=True)
"""A pair whose facts call hard for a dragged, gently thrown backspin: A sings into its end and
falls away into an outro."""


@pytest.fixture(autouse=True)
def _fresh_cache():
    variations._CACHE.clear()
    yield
    variations._CACHE.clear()


def _record(key: str, rating: str, variation: str | None = None, move: str = "backspin", a=1):
    listed = {"variations": {move: {"name": variation, "words": "w"}}} if variation else {}
    return {
        "key": key,
        "status": "ready",
        "request": {"a": a, "b": 2, "move": move},
        "style": move,
        "passed": True,
        "rules": 1,
        "rating": rating,
        **listed,
    }


def _after(bads: int, name: str) -> variations.Variation:
    memory = SeamMemory.from_states([_record(f"k{n}", "bad", name, a=10 + n) for n in range(bads)])
    with memory.tasting():
        return exits.backspin(DRAGGED)


def test_a_bad_on_a_variation_costs_it_more_than_its_move_and_a_bare_one_costs_the_move():
    dragged = exits.backspin(DRAGGED).name
    memory = SeamMemory.from_states([_record("k1", "bad", dragged)])
    assert memory.variation_taste("backspin", dragged) == pytest.approx(_taste(0, 1))
    assert memory.taste("backspin") == pytest.approx(_taste(0, VARIATION_SHARE))
    assert memory.variation_taste("backspin", dragged) < memory.taste("backspin") < 1.0
    bare = SeamMemory.from_states([_record("k1", "bad")])
    assert bare.taste("backspin") == pytest.approx(_taste(0, 1))
    assert not bare.variation_tastes()
    # every rating of the move is still counted as one (Lucy's facts read these)
    assert memory.bad_moves["backspin"] == bare.bad_moves["backspin"] == 1
    liked = SeamMemory.from_states([_record("k1", "good", dragged)])
    assert liked.variation_taste("backspin", dragged) > liked.taste("backspin") > 1.0


def test_a_disliked_variation_gives_way_leaning_away_from_what_set_it_apart():
    today = exits.backspin(DRAGGED)
    assert today["drag"] > 0.0 and today["throw"] == 2.0
    assert _after(1, today.name).name == today.name  # one Bad leans; these facts still call for it
    two = _after(2, today.name)
    assert two.name != today.name and two["drag"] > 0.0  # the less called-for half gives way
    assert _after(5, today.name).name == "standard"
    assert exits.backspin(DRAGGED).name == today.name  # outside the ratings, as before
    with SeamMemory.from_states([_record("k1", "good", today.name)]).tasting():
        assert exits.backspin(DRAGGED).name == today.name
    # a voice alone calls for the drag less: one Bad is enough there
    voiced = _at(a_sings_end=0.8)
    disliked = exits.backspin(voiced)
    brake = exits.vinyl_brake(voiced)
    memory = SeamMemory.from_states([_record("k1", "bad", disliked.name)])
    with memory.tasting():
        assert exits.backspin(voiced).name == "standard"
        # ratings of one move never lean another's
        assert variations.taste_of("vinyl_brake") == {} and exits.vinyl_brake(voiced) == brake
    assert variations.taste_of("backspin") == {}


def test_a_kept_variation_is_not_reused_under_other_ratings():
    a, b = _song(1), _song(2, bpm=140.0)
    cues = (_cue(a, 32), _cue(b, 8))
    with flags.bound({"move.backspin": True, "vary.backspin": True}):
        first = variations.choose("backspin", a, b, *cues, 0)
        with variations.tasting({("backspin", first.name): 0.2}):
            other = variations.choose("backspin", a, b, *cues, 0)
        again = variations.choose("backspin", a, b, *cues, 0)
    assert other.name != first.name and again == first


def test_the_account_plans_and_scripts_leaning_by_its_ratings(monkeypatch):
    a, b = _song(1), _song(2, bpm=140.0)
    memory = SeamMemory.from_states([_record("k1", "bad", "standard")])
    seen = []
    script_of, enumerate_candidates = planning.script_of, planning.enumerate_candidates

    def scripted(*args, **kwargs):
        seen.append(("script", variations.taste_of("backspin")))
        return script_of(*args, **kwargs)

    def ranked(*args, **kwargs):
        seen.append(("rank", variations.taste_of("backspin")))
        return enumerate_candidates(*args, **kwargs)

    monkeypatch.setattr(planning, "script_of", scripted)
    monkeypatch.setattr(planning, "enumerate_candidates", ranked)
    planning.candidates(a, b, memory=memory)
    assert {kind for kind, _ in seen} == {"rank", "script"}
    assert all(taste == {"standard": pytest.approx(0.8)} for _, taste in seen)
    seen.clear()
    planning.candidates(a, b)
    assert seen and all(taste == {} for _, taste in seen)


def test_every_studio_s_seam_record_names_its_variations(tmp_path, monkeypatch):
    _a, _b, rendered = _vocals_out()
    listed = {"acapella_out": {"name": "line-echo", "words": "its whole last line"}}
    script = dataclasses.replace(
        rendered.script, meta={**rendered.script.meta, variations.META_KEY: listed}
    )
    rendered = dataclasses.replace(rendered, script=script)
    quiet = (np.zeros((480, 2), np.float32), 16.0)
    monkeypatch.setattr(seams_module, "in_context", lambda *_: quiet)
    store = seams_module.SeamStore(Settings(tmp_path / "home"))
    saved = store._save(SeamRequest(1, 2, "acapella_out"), rendered, AuditReport(), "why", False)
    assert saved["variations"] == listed
    rated = SeamMemory.from_states([{**saved, "rating": "bad"}])
    assert rated.variation_tastes() == {("acapella_out", "line-echo"): pytest.approx(0.8)}
    assert engine_handlers._variations(SimpleNamespace(rendered=rendered)) == listed
    bare = dataclasses.replace(rendered, script=dataclasses.replace(script, meta={}))
    assert engine_handlers._variations(SimpleNamespace(rendered=bare)) == {}
