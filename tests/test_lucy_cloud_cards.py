"""What a plan step's card says to the person (`cloud_cards`, ADR-0490).

A step's result is written for the model. These tests hold the other half: every sentence that
can reach a card was written for a person, names no operation, field or stored result, and the
model's own text is not changed by it. Plans are written by hand, so no model is called.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pytest
from cloud_party import CAROL
from support.lucy_cloud_ops import (
    LIBRARY,
    Turn,
    a_mix,
    fixture_cloud,  # noqa: F401
    run,
    songs,
    step,
    turn,
)

from selecta.lucy import cloud_cards, cloud_facts_ops, cloud_ops, cloud_port
from selecta.lucy.core import cards

pytest_plugins = ("cloud_party",)

FOR_THE_MODEL = re.compile(
    r"\b[a-z][A-Za-z]*\.[a-zA-Z]+\b"  # an operation: tracks.search, proposals.new
    r"|\$\w"                           # a stored result: $found
    r"|\bthe person\b|\bthey press\b|\btell them\b|\boffer to\b"  # speaks about the person
    r"|\bnever_play\b|\bqueries\b|\bordinals\b"  # a field or an input by its name
    r"|\bweftai\b|\btool\b|\boperation\b",
    re.IGNORECASE,
)
"""What a sentence written for the model can hold, and one for a person never does."""
EM_DASH = chr(0x2014)
"""Never in anything a person reads."""


@dataclass
class Kept(Turn):
    """A turn that keeps each step's words for the person, as `cloud_weft.PlanTurn` does."""

    said: dict = field(default_factory=dict)
    refusals: dict = field(default_factory=dict)


def kept(party, token: str = CAROL) -> Kept:
    made = turn(party, token)
    return Kept(data=made.data, bundle=made.bundle, runtime=made.runtime, session=made.session)


def card(one: Kept, result: dict, name: str) -> dict:
    """The card the page gets for one step, as the plan turn makes it."""
    return cloud_cards.for_person(
        cards.card_payload(one.bundle, None, step(result, name)),
        refusal=one.refusals.get(name), notices=one.said.get(name, ()))


def sentences(made: dict) -> list[str]:
    return [text for text in (made.get("error"), made.get("skipped_because"),
                              *made.get("notices", ())) if text]


# The transform on its own -----------------------------------------------------------------


def test_a_failed_card_says_the_operations_own_plain_sentence_or_one_written_here():
    failed = {"op": "tracks.filter", "family": "search", "title": "Filtering songs",
              "status": "failed", "notices": ["Use $found."], "visual": {},
              "error": "Unknown field 'genre' on tracks. Available fields: never_play, where."}
    plain = cloud_cards.for_person(failed)
    assert plain["error"] == cloud_cards.DID_NOT_WORK and plain["notices"] == []
    told = cloud_cards.for_person(failed, refusal="A mix needs at least two songs.")
    assert told["error"] == "A mix needs at least two songs."
    assert failed["error"].startswith("Unknown field")  # the runtime's own card is not changed


@pytest.mark.parametrize(("reason", "words"), [
    ("Skipped because step 'afro' failed.", cloud_cards.EARLIER_FAILED),
    ("Skipped because step 'afro' was skipped.", cloud_cards.EARLIER_SKIPPED),
    ("Skipped because the plan was cancelled.", cloud_cards.STOPPED),
    ("Something this build has not seen.", cloud_cards.NOT_REACHED),
])
def test_why_a_step_never_ran_follows_skipped_because_and_names_no_step(reason, words):
    made = cloud_cards.for_person({"status": "skipped", "skipped_because": reason,
                                   "notices": [], "visual": {}})
    assert made["skipped_because"] == words and "'" not in words
    assert not words.lower().startswith("skipped") and not words.endswith(".")
    assert cloud_cards.for_person({"status": "completed", "skipped_because": None,
                                   "notices": [], "visual": {}})["skipped_because"] is None


def test_a_card_counts_the_whole_result_and_never_what_the_model_was_shown():
    made = cloud_cards.for_person({"status": "completed", "count": 400, "returned": 30,
                                   "capped": True, "notices": [], "visual": {}})
    assert (made["count"], made["returned"], made["capped"]) == (400, None, False)


def test_a_card_that_cannot_be_worded_is_shown_bare_and_the_turn_goes_on(monkeypatch):
    from selecta.lucy import cloud_weft

    failed = {"op": "tracks.filter", "family": "search", "title": "Filtering songs",
              "status": "failed", "attempt": 1, "count": None, "note": "the model's own note",
              "notices": ["Use $found."], "visual": {"items": []},
              "error": "Unknown field 'genre' on tracks."}
    bare = cloud_cards.bare(failed)
    assert bare == {"op": "tracks.filter", "family": "other", "title": "Filtering songs",
                    "status": "failed", "attempt": 1, "count": None, "note": None,
                    "notices": [], "visual": {}, "error": cloud_cards.DID_NOT_WORK}
    assert cloud_cards.bare({"status": "completed", "count": 3})["error"] is None

    # the turn's own emit: a fault in the wording writes the bare card and does not raise
    written = []

    class Events:
        def emit(self, kind, payload, *, plan=None, step=None):
            written.append((kind, payload, step))

    def broken(*_args, **_kwargs):
        raise RuntimeError("no words")

    monkeypatch.setattr(cloud_cards, "for_person", broken)
    one = cloud_weft.PlanTurn(
        job=None, events=Events(), stopped=lambda: False, data=None, bundle=None, runtime=None,
        binding=None, notes=[], session="s", facts=None, allowance="", plan_steps=6,
        turn_steps=12)
    one.emit("step.failed", failed, step="g")
    assert written == [("step.failed", bare, "g")]


def test_a_card_with_nothing_to_draw_is_a_plain_card_and_one_with_a_view_keeps_its_family():
    empty = cloud_cards.for_person({"status": "completed", "family": "planning", "visual": {},
                                    "notices": []})
    assert empty["family"] == cloud_cards.NO_VIEW == "other"
    drawn = cloud_cards.for_person({"status": "completed", "family": "planning",
                                    "visual": {"count": 2}, "notices": []})
    assert drawn["family"] == "planning"
    assert cloud_cards.listed({"id": "a", "op": "tracks.search", "family": "search",
                               "title": "Searching your library", "note": None})["family"] == \
        cloud_cards.NO_VIEW


def test_only_notices_written_for_a_person_reach_a_card():
    both = cloud_port.Said("For the model. Tell them.", "For you.")
    model_only = cloud_port.Said("Search again with tracks.search.")
    assert both == "For the model. Tell them." and both.person == "For you."
    assert cloud_port.for_person([both, model_only, "A plain string."]) == ["For you."]
    refused = cloud_port.Refused("No. Use proposals.new.", person="No.")
    assert (refused.message, refused.person) == ("No. Use proposals.new.", "No.")
    assert cloud_port.Refused("Plain.").person == "Plain."


def test_the_two_sentences_written_here_are_plain_too():
    for words in (cloud_cards.NOT_FOLLOWED, cloud_cards.DID_NOT_WORK, cloud_ops.NOT_READ,
                  cloud_facts_ops.NO_FACTS_PERSON, cloud_ops.SHOWN.person,
                  cloud_ops.NO_MIX.person):
        assert not FOR_THE_MODEL.search(words), words
        assert EM_DASH not in words


# Every sentence the operations can put on a card ---------------------------------------------


def test_every_notice_and_refusal_of_the_cloud_operations_has_plain_words_for_the_card(
        cloud):
    ids = songs(cloud, CAROL, [*LIBRARY, ("Black Coffee", "Someone")])
    cloud.client.post("/api/local-media/songs/never", headers={
        "Authorization": f"Bearer {CAROL}", "Origin": "https://app.test"},
        json={"never": True, "entries": [{"id": ids[4], "expected": False}]})
    seen: list[tuple[str, dict, dict]] = []

    def ran(steps: list[dict]) -> tuple[Kept, dict]:
        one = kept(cloud)
        result = run(one, steps)
        for item in result["steps"]:
            seen.append((item["id"], card(one, result, item["id"]), item))
        return one, result

    # with no mix yet
    _one, first = ran([
        {"id": "everything", "op": "tracks.search", "input": {}},
        {"id": "nothing", "op": "tracks.search", "input": {"text": "Zzz"}},
        {"id": "halves", "op": "tracks.search", "input": {"text": "black tea"}},
        {"id": "many", "op": "tracks.search",
         "input": {"queries": [f"name{n}" for n in range(9)]}},
        {"id": "now", "op": "mix.current", "input": {}},
        {"id": "mixes", "op": "mixes.list", "input": {}},
        {"id": "rain", "op": "tracks.search", "input": {"text": "Rain"}},
        {"id": "burna", "op": "tracks.search", "input": {"text": "Burna Boy"}},
    ])
    ran([{"id": "rain", "op": "tracks.search", "input": {"text": "Rain"}},
         {"id": "one", "op": "proposals.new", "input": {"from": "$rain", "name": "One"}}])
    ran([{"id": "wiz", "op": "tracks.search", "input": {"text": "Wizkid"}},
         {"id": "none", "op": "proposals.change", "input": {"add": "$wiz"}}])
    ran([{"id": "all", "op": "tracks.search", "input": {}},
         {"id": "with", "op": "proposals.new", "input": {"from": "$all", "name": "All"}}])
    ran([{"id": "blank", "op": "tracks.search", "input": {"text": "the"}}])
    # with a mix
    a_mix(cloud, CAROL, ids[:3])
    ran([{"id": "now", "op": "mix.current", "input": {}},
         {"id": "burna", "op": "tracks.search", "input": {"text": "Burna Boy"}},
         {"id": "same", "op": "proposals.change", "input": {"add": "$burna"}}])
    ran([{"id": "wiz", "op": "tracks.search", "input": {"text": "Wizkid"}},
         {"id": "burna", "op": "tracks.search", "input": {"text": "Ye"}},
         {"id": "more", "op": "proposals.change", "input": {"add": "$wiz"}}])
    ran([{"id": "gone", "op": "proposals.change",
          "input": {"remove": "$mix", "summary": "Empties it."}}])
    assert first["text"]  # the model's own text is still made

    said = {name: made for name, made, _raw in seen}
    assert said["everything"]["notices"] == ["Your whole library: 6 songs."]
    assert said["nothing"]["notices"] == ["Nothing in your library matches 'Zzz'."]
    assert said["halves"]["notices"] == ["No song in your library has every word of "
                                         "'black tea'."]
    assert said["many"]["notices"][0] == "Only the first 8 names were searched for in this step."
    assert said["mixes"]["notices"] == ["You have no saved mixes yet."]
    assert said["one"]["error"].startswith("A mix needs at least two songs")
    assert said["none"]["error"] == "There is no current mix to change, so nothing was proposed."
    assert said["with"]["notices"] == [
        "Includes songs you marked never play: Someone - Rain.",
        "It is in the Your mix pane. Nothing is saved until you press Save."]
    assert said["blank"]["error"] == "There was no title, artist or album to search for."
    assert said["same"]["error"] == "That changes nothing in the mix, so nothing was proposed."
    assert said["more"]["notices"][-1] == cloud_ops.SHOWN.person
    assert said["gone"]["error"].startswith("A mix needs at least two songs and that change")

    for name, made, _raw in seen:
        for words in sentences(made):
            assert not FOR_THE_MODEL.search(words), (name, words)
            assert EM_DASH not in words
    # the model still gets its own guidance, which the card leaves out
    told = {name: raw for name, _made, raw in seen}
    assert "Use proposals.new to make one." in told["none"]["error"]
    assert any("Tell them in one or two sentences" in notice
               for notice in told["with"]["notices"])
    assert "one name per entry of queries" in told["halves"]["notices"][0]


def test_a_turn_that_keeps_no_words_is_not_asked_to(cloud):
    """The ops tests' own `Turn` has nowhere to keep them, and its steps run as before."""
    songs(cloud, CAROL, LIBRARY)
    one = turn(cloud, CAROL)
    result = run(one, [{"id": "now", "op": "mix.current", "input": {}}])
    assert result["ok"] and step(result, "now")["notices"] == (cloud_ops.NO_MIX,)
