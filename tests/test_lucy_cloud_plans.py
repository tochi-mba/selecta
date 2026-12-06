"""Cloud Lucy's plan path (`lucy.cloud_plans`, ADR-0490): one WeftAI tool, one plan per round.

A scripted provider stands in for the model, so every turn is exact and costs nothing. Carol is
on Free, Alice and Bob on Premium (`cloud_party`). The plan path is the default; each fixture
still names its path (`lucy_cloud_paths`), so no test here depends on the build's default. The
tests under "Off" hold the flag-off path, the way back, to what it was before the plan path
existed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import lucy_cloud_paths
import pytest
import sqlalchemy as sa
from cloud_party import ALICE, BOB, CAROL, auth

from selecta import flags
from selecta.ai.registry import DEFAULT_DEPLOYMENTS
from selecta.ai.schema import ai_runs
from selecta.lucy import (
    cloud_agent,
    cloud_cards,
    cloud_port,
    cloud_prompt,
    cloud_tools,
    cloud_weft,
)
from selecta.lucy.cloud_schema import lucy_cloud_messages, lucy_cloud_proposals
from selecta.lucy.providers import ScriptedProvider
from selecta.persistence import transaction

pytest_plugins = ("cloud_party",)
BASE = "/api/lucy-cloud"
GOLDEN = Path(__file__).parent / "lucy_cloud_plans" / "flag_off_events.json"
PRICES = {deployment.id: deployment.prices for deployment in DEFAULT_DEPLOYMENTS}
LIBRARY = [("Ye", "Burna Boy"), ("Last Last", "Burna Boy"), ("Anybody", "Burna Boy"),
           ("Essence", "Wizkid"), ("Rain", "Someone")]
THREE_STEPS = {"steps": [
    {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
    {"id": "two", "op": "tracks.pick", "input": {"from": "$found", "ordinals": [1, 2]}},
    {"id": "made", "op": "proposals.new",
     "input": {"from": "$two", "name": "Afro night", "summary": "Two by Burna Boy."}},
]}
FAIL = {"error": "The provider took too long.", "code": "timeout"}


def _party(party, monkeypatch, flag_text: str):
    flags.use(flag_text)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv(cloud_weft.DIALECT_ENV, raising=False)
    monkeypatch.delenv(cloud_weft.OPS_ENV, raising=False)
    scripted = {"provider": ScriptedProvider([])}
    party.app.state.lucy_cloud_provider = lambda settings, plan: scripted["provider"]
    party.extra["script"] = scripted
    return party


@pytest.fixture
def lucy(party, monkeypatch):
    """Cloud Lucy with the plan path on, and a scripted model."""
    yield _party(party, monkeypatch,
                 lucy_cloud_paths.flag_text(path=lucy_cloud_paths.PLANS))
    cloud_agent.RUNNER.wait()
    flags.use(None)


@pytest.fixture
def plain(party, monkeypatch):
    """Cloud Lucy as she was: the plan path named off, which is the way back."""
    yield _party(party, monkeypatch,
                 lucy_cloud_paths.flag_text(path=lucy_cloud_paths.PLAIN))
    cloud_agent.RUNNER.wait()
    flags.use(None)


class Watched(ScriptedProvider):
    """A scripted model that also keeps the tools and system blocks it was given."""

    def __init__(self, steps: list[dict]) -> None:
        super().__init__(steps)
        self.tools: list[list[dict]] = []
        self.systems: list[list[str]] = []

    async def turn(self, system, messages, tools, on_text):
        self.tools.append(list(tools))
        self.systems.append(list(system))
        return await super().turn(system, messages, tools, on_text)


def script(party, steps: list[dict]) -> Watched:
    provider = Watched(steps)
    party.extra["script"]["provider"] = provider
    return provider


def plan(steps: dict | Any, **more: Any) -> dict:
    return {"calls": [{"name": "selecta", "input": steps}], **more}


def songs(party, token: str, rows: list[tuple[str, str]]) -> list[int]:
    made = party.client.post(
        "/api/local-media/songs", headers=auth(token),
        json={"songs": [
            {"content_sha256": f"{abs(hash((token, t, a))) % 16**8:08x}" * 8, "title": t,
             "artist": a, "duration_s": 240.0}
            for t, a in rows
        ]},
    )
    assert made.status_code == 200, made.text
    return [entry["song_id"] for entry in made.json()["songs"]]


def a_mix(party, token: str, ids: list[int]) -> dict:
    made = party.client.post("/api/local-media/recipes", headers=auth(token),
                             json={"name": "Friday", "song_ids": ids})
    assert made.status_code == 200, made.text
    return made.json()["mix"]


def converse(party, token: str) -> str:
    made = party.client.post(f"{BASE}/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def send(party, token: str, conversation: str, text: str, client_id: str = "c1"):
    answer = party.client.post(
        f"{BASE}/conversations/{conversation}/turns", headers=auth(token),
        json={"client_id": client_id, "text": text, "expected_revision": None},
    )
    assert answer.status_code == 200, answer.text
    cloud_agent.RUNNER.wait()
    return answer


def events(party, token: str, conversation: str) -> list[dict]:
    answer = party.client.get(f"{BASE}/conversations/{conversation}/events.json?after=0",
                              headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["events"]


def of(found: list[dict], kind: str) -> list[dict]:
    return [event for event in found if event["type"] == kind]


def reply(party, token: str, conversation: str) -> dict:
    answer = party.client.get(f"{BASE}/conversations/{conversation}", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["messages"][-1]


def revisions(party, token: str) -> list[Any]:
    with transaction(party.engine, party.workspaces[token]) as conn:
        return conn.execute(
            sa.select(lucy_cloud_proposals)
            .where(lucy_cloud_proposals.c.workspace_id == party.workspaces[token])
            .order_by(lucy_cloud_proposals.c.number)
        ).all()


def runs(party) -> list[Any]:
    with transaction(party.engine) as conn:
        return conn.execute(sa.select(ai_runs).order_by(ai_runs.c.started_at)).mappings().all()


def kept(party, token: str, conversation: str) -> dict:
    """What the last answer kept for the next turn (never sent to the page)."""
    with transaction(party.engine, party.workspaces[token]) as conn:
        rows = conn.execute(
            sa.select(lucy_cloud_messages.c.meta)
            .where(lucy_cloud_messages.c.conversation_id == conversation)
            .where(lucy_cloud_messages.c.role == "assistant")
            .order_by(lucy_cloud_messages.c.seq)
        ).all()
    return (rows[-1].meta or {}).get(cloud_weft.KEPT_KEY) or {}


# One plan, one round ----------------------------------------------------------------------


def test_a_three_step_plan_makes_one_proposal_in_one_round_of_work(lucy):
    ids = songs(lucy, CAROL, LIBRARY)
    provider = script(lucy, [
        plan(THREE_STEPS, chunks=["Let me look. "], tokens_in=1000, tokens_out=80),
        {"chunks": ["I proposed two by Burna Boy."], "tokens_in": 1300, "tokens_out": 20},
    ])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")

    said = reply(lucy, CAROL, conversation)
    assert said["status"] == "complete"
    # "Let me look." came beside the plan: a working note, not the answer (cloud_turns.Round)
    assert said["content"] == "I proposed two by Burna Boy."
    assert said["meta"]["followups"] == ["Make it shorter", "Leave out the slowest songs"]
    [stored] = revisions(lucy, CAROL)
    assert stored.name == "Afro night" and set(stored.song_ids) <= set(ids[:3])

    # the model was given exactly one tool, and wrote one plan
    assert [[tool["name"] for tool in tools] for tools in provider.tools] == [["selecta"]] * 2
    found = events(lucy, CAROL, conversation)
    assert len(of(found, "plan.started")) == 1 and len(of(found, "run.usage")) == 2
    [began] = of(found, "plan.started")
    assert [step["op"] for step in began["payload"]["steps"]] == [
        "tracks.search", "tracks.pick", "proposals.new"]
    [ended] = of(found, "plan.completed")
    assert ended["payload"]["ok"] is True and ended["payload"]["invalid"] is False
    cards = [e for e in found if e["type"].startswith("step.")]
    assert all(card["plan"] == began["plan"] for card in cards)
    assert [card["type"] for card in cards] == [
        "step.queued"] * 3 + ["step.started", "step.completed"] * 3
    done = of(found, "step.completed")
    # each Cloud step carries a person-safe mini view so cards expand to real results
    assert [(c["payload"]["op"], c["payload"]["title"], c["payload"]["family"]) for c in done] == [
        ("tracks.search", "Searching your library", "search"),
        ("tracks.pick", "Picking songs", "search"),
        ("proposals.new", "Proposing a new mix", "planning")]
    assert done[0]["payload"]["count"] == 3
    assert done[0]["payload"]["visual"]["filters"] == [
        {"field": "search", "op": "contains", "value": "Burna Boy"}]
    assert len(done[0]["payload"]["visual"]["items"]) == 3
    assert done[2]["payload"]["visual"]["name"] == "Afro night"
    assert done[2]["payload"]["visual"]["count"] == 2
    # the card's sentence is the person's; the model's own, which tells it what to say, is not
    assert done[2]["payload"]["notices"] == [
        "It is in the Your mix pane. Nothing is saved until you press Save."]
    states = [e["payload"]["state"] for e in of(found, "run.state")]
    assert states == ["interpreting", "streaming", "running_tools", "evaluating", "streaming",
                      "completed"]
    assert of(found, "run.state")[-1]["payload"]["steps"] == 3
    # the plan's result went back to the model as text, with no song id for it to copy
    answer = json.dumps(provider.seen[1][-1])
    assert "Burna Boy - Anybody" in answer and "Nothing is saved" in answer


def test_the_answer_keeps_a_note_read_from_the_typed_results(lucy):
    songs(lucy, CAROL, LIBRARY)
    script(lucy, [plan(THREE_STEPS), {"chunks": ["Done."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")
    provider = script(lucy, [{"chunks": ["Sure."]}])
    send(lucy, CAROL, conversation, "Thanks", client_id="c2")
    earlier = provider.seen[0][1]["content"]
    assert "tracks.search $found: 3 songs: Burna Boy - Anybody" in earlier
    assert "proposals.new: proposed 2 songs, about 8 minutes (new mix)" in earlier


# Invalid plans ----------------------------------------------------------------------------


def test_a_plan_that_cannot_be_read_is_marked_invalid_and_no_step_starts(lucy):
    songs(lucy, CAROL, LIBRARY)
    broken = {"steps": [{"id": "found", "op": "tracks.search", "input": {"text": "Burna"}},
                        {"id": "two", "op": "tracks.pick", "input": "not an object"}]}
    provider = script(lucy, [plan(broken), {"chunks": ["Sorry, let me say it plainly."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Any Burna Boy?")

    found = events(lucy, CAROL, conversation)
    [began] = of(found, "plan.started")
    assert [step["id"] for step in began["payload"]["steps"]] == ["found", "two"]
    [ended] = of(found, "plan.completed")
    assert ended["payload"] == {"ok": False, "invalid": True, "duration_ms": 0}
    assert not of(found, "step.started") and not of(found, "step.queued")
    failed = of(found, "step.failed")
    assert [card["step"] for card in failed] == ["found", "two"]
    assert all(card["payload"]["error"] == cloud_cards.NOT_FOLLOWED
               and card["payload"]["title"] and card["plan"] == began["plan"] for card in failed)
    # the model is told what was wrong, in its own words, and nothing was searched
    assert "Could not read this plan." in json.dumps(provider.seen[1][-1])
    assert "Could not read this plan." not in json.dumps(found)
    assert of(found, "run.state")[-1]["payload"]["steps"] == 0


def test_a_plan_naming_an_operation_that_is_not_there_is_invalid_too(lucy):
    songs(lucy, CAROL, LIBRARY)
    script(lucy, [plan({"steps": [{"id": "a", "op": "tracks.delete", "input": {}}]}),
                  {"chunks": ["I can't do that."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Delete everything")
    found = events(lucy, CAROL, conversation)
    assert of(found, "plan.completed")[0]["payload"]["invalid"] is True
    assert [card["type"] for card in found if card["type"].startswith("step.")] == [
        "step.queued", "step.failed"]
    assert not of(found, "step.started")


def test_a_plan_over_the_step_limit_is_refused_for_its_size_not_its_shape(lucy):
    songs(lucy, CAROL, LIBRARY)
    many = {"steps": [{"id": f"s{n}", "op": "tracks.search", "input": {"text": "Burna"}}
                      for n in range(cloud_weft.PLAN_STEPS[cloud_agent.Tier.FREE] + 1)]}
    provider = script(lucy, [plan(many), {"chunks": ["Shorter, then."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Search a lot")
    found = events(lucy, CAROL, conversation)
    assert not of(found, "plan.started")
    [limit] = of(found, "run.limit")
    assert limit["payload"]["limit"] == "steps" and limit["payload"]["max"] == 6
    assert "at most 6 steps" in json.dumps(provider.seen[1][-1])


# The sweep --------------------------------------------------------------------------------


def test_a_failed_step_and_a_skipped_step_each_get_a_final_card(lucy):
    songs(lucy, CAROL, LIBRARY)
    provider = script(lucy, [plan({"steps": [
        {"id": "all", "op": "tracks.search", "input": {}},
        {"id": "g", "op": "tracks.filter",
         "input": {"from": "$all", "filters": [{"field": "genre", "value": "afrobeats"}]}},
        {"id": "p", "op": "tracks.pick", "input": {"from": "$g", "ordinals": [1]}},
    ]}), {"chunks": ["I can't see genres."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Only the afrobeats")
    found = events(lucy, CAROL, conversation)
    final = {card["step"]: card for card in found
             if card["type"] in ("step.completed", "step.failed", "step.skipped")}
    assert {name: card["type"] for name, card in final.items()} == {
        "all": "step.completed", "g": "step.failed", "p": "step.skipped"}
    # the model reads exactly what was wrong; the person's card says it plainly, with no
    # field, operation or step name
    assert "Unknown field 'genre' on tracks." in json.dumps(provider.seen[1][-1])
    assert final["g"]["payload"]["error"] == cloud_cards.DID_NOT_WORK
    assert final["g"]["payload"]["title"] == "Filtering songs"
    assert final["p"]["payload"]["skipped_because"] == cloud_cards.EARLIER_FAILED
    assert final["all"]["payload"]["notices"] == ["Your whole library: 5 songs."]
    assert [card["step"] for card in of(found, "step.started")] == ["all", "g"]
    [ended] = of(found, "plan.completed")
    assert ended["payload"]["ok"] is False and ended["payload"]["invalid"] is False


# Names: $mix, and results kept across turns ------------------------------------------------


def test_the_current_mix_is_there_as_mix_and_a_named_result_comes_back_next_turn(lucy):
    ids = songs(lucy, CAROL, LIBRARY)
    a_mix(lucy, CAROL, ids[:3])
    first = script(lucy, [plan({"steps": [
        {"id": "wiz", "op": "tracks.search", "input": {"text": "Wizkid"}},
        {"id": "second", "op": "mixSongs.pick", "input": {"from": "$mix", "ordinals": [2]}},
    ]}), {"chunks": ["Found Essence, and the second song of your mix."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Do I have any Wizkid?")
    assert "$mix (the current mix, 3 songs)" in first.systems[0][-1]
    assert reply(lucy, CAROL, conversation)["meta"]["followups"] == ["Make a mix from these"]
    saved = kept(lucy, CAROL, conversation)
    assert saved["wiz"] == {"type": "tracks", "op": "tracks.search", "ids": [ids[3]],
                            "count": 1}
    assert saved["second"]["type"] == "mixSongs" and "mix" not in saved

    # the next turn has its own store, and the names are in it before the model runs
    second = script(lucy, [plan({"steps": [{"id": "made", "op": "proposals.change", "input": {
        "add": "$wiz", "remove": "$second", "summary": "Swaps the second song for Essence."}}]}),
        {"chunks": ["Swapped."]}])
    send(lucy, CAROL, conversation, "Swap the second song for it", client_id="c2")
    line = second.systems[0][-1]
    assert "Results you can still use: $second (1 song), $wiz (1 song), $mix" in line
    [stored] = revisions(lucy, CAROL)
    assert list(stored.song_ids) == [ids[0], ids[2], ids[3]]
    # still kept for the turn after, beside nothing new
    assert set(kept(lucy, CAROL, conversation)) == {"wiz", "second"}
    assert "results" not in reply(lucy, CAROL, conversation)["meta"]


def test_a_kept_name_does_not_cross_conversations_or_workspaces(lucy):
    songs(lucy, ALICE, LIBRARY)
    songs(lucy, BOB, LIBRARY)
    script(lucy, [plan({"steps": [THREE_STEPS["steps"][0]]}), {"chunks": ["Three."]}])
    mine = converse(lucy, ALICE)
    send(lucy, ALICE, mine, "Any Burna Boy?")
    assert "found" in kept(lucy, ALICE, mine)

    use_found = {"steps": [{"id": "two", "op": "tracks.pick",
                            "input": {"from": "$found", "ordinals": [1]}}]}
    for token, conversation in ((BOB, converse(lucy, BOB)), (ALICE, converse(lucy, ALICE))):
        provider = script(lucy, [plan(use_found), {"chunks": ["Nothing to pick from."]}])
        send(lucy, token, conversation, "Pick the first")
        assert "$found" not in provider.systems[0][-1]
        found = events(lucy, token, conversation)
        assert not of(found, "step.completed")
        assert of(found, "plan.completed")[0]["payload"]["ok"] is False
        assert kept(lucy, token, conversation) == {}


def test_each_turn_has_its_own_runtime_and_store(lucy):
    songs(lucy, ALICE, LIBRARY)
    songs(lucy, BOB, LIBRARY)
    made = []
    start = cloud_weft.start

    def watched(*args, **kwargs):
        made.append(start(*args, **kwargs))
        return made[-1]

    cloud_weft.start = watched
    try:
        for token in (ALICE, BOB):
            script(lucy, [plan({"steps": [THREE_STEPS["steps"][0]]}), {"chunks": ["Ok."]}])
            send(lucy, token, converse(lucy, token), "Any Burna Boy?")
    finally:
        cloud_weft.start = start
    one, other = made
    assert one.runtime is not other.runtime and one.runtime.store is not other.runtime.store
    assert one.data is not other.data and one.session != other.session
    # and nothing outlives the turn
    assert one.runtime.store.list(one.session) == [] == other.runtime.store.list(other.session)


# Step-down --------------------------------------------------------------------------------


def test_a_step_down_mid_turn_makes_one_proposal_and_keeps_the_same_tool(lucy):
    # the plain plan tool: lucy.actions_own's own binding is tested in test_lucy_cloud_actions_turns
    flags.use("-lucy.actions_own")
    songs(lucy, ALICE, LIBRARY)
    first = Watched([plan(THREE_STEPS, tokens_in=1000, tokens_out=50), FAIL])
    second = Watched([plan(THREE_STEPS, tokens_in=900, tokens_out=40),
                      {"chunks": ["I proposed two by Burna Boy."]}])
    models: list[str] = []
    providers = [first, second]

    def factory(settings, turn_plan):
        models.append(turn_plan.deployment.id)
        return providers[len(models) - 1]

    lucy.app.state.lucy_cloud_provider = factory
    conversation = converse(lucy, ALICE)
    send(lucy, ALICE, conversation, "Make a mix with Burna Boy")

    # Premium plans on Sonnet since 2026-11-30, stepping down to Haiku
    assert models == ["sonnet-medium", "haiku-medium"]
    assert reply(lucy, ALICE, conversation)["content"] == "I proposed two by Burna Boy."
    assert len(revisions(lucy, ALICE)) == 1
    # the second model is told what already ran, in its first message
    told = second.seen[0][-1]["content"]
    assert "Work already done for this message" in told
    assert "proposals.new: proposed 2 songs" in told and "tracks.search $found: 3 songs" in told
    # the tool was bound once, at admission: both models read the very same text
    assert first.tools[0] == second.tools[0]
    [run] = runs(lucy)
    # What Lucy remembers is on by default (learning.lucy_memory): her memory tools are bound too
    assert run["tool_schema_version"] == cloud_weft.binding(proposals_on=True, memory=True).version


# The cost cap -----------------------------------------------------------------------------


def test_the_cap_reached_with_a_plan_in_hand_runs_it_and_the_host_says_what_it_did(lucy):
    songs(lucy, CAROL, LIBRARY)
    cap = 0.01
    tokens = int(cap / PRICES["haiku-low"].cost(1, 0)) + 1000
    provider = script(lucy, [plan(THREE_STEPS, tokens_in=tokens, tokens_out=10),
                             {"chunks": ["never called"]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")

    assert len(provider.seen) == 1 and len(revisions(lucy, CAROL)) == 1
    said = reply(lucy, CAROL, conversation)["content"]
    assert said == ("I proposed a new mix: 2 songs, about 8 minutes. It is in the Your mix "
                    "pane, and nothing is saved until you press Save.\n\n(I stopped here: that "
                    "was as much work as one message allows.)")
    found = events(lucy, CAROL, conversation)
    [limit] = of(found, "run.limit")
    assert limit["payload"]["limit"] == "spend" and limit["payload"]["max"] == cap
    assert limit["payload"]["text"] == "Lucy reached the cost limit for one message."
    assert len(of(found, "step.completed")) == 3 and len(of(found, "run.usage")) == 1


def test_the_cap_is_checked_before_a_model_call_not_after(lucy):
    songs(lucy, CAROL, LIBRARY)
    tokens = int(0.01 / PRICES["haiku-low"].cost(1, 0)) + 1000
    provider = script(lucy, [{"stop": "max_tokens", "tokens_in": tokens},
                             {"chunks": ["never called"]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Tell me everything")
    assert len(provider.seen) == 1
    assert "as much work as one message allows" in reply(lucy, CAROL, conversation)["content"]
    assert of(events(lucy, CAROL, conversation), "run.limit")[0]["payload"]["limit"] == "spend"


# Stop -------------------------------------------------------------------------------------


def test_stop_pressed_while_a_plan_runs_cancels_the_steps_that_had_not_started(
        lucy, monkeypatch):
    songs(lucy, CAROL, LIBRARY)
    conversation = converse(lucy, CAROL)
    search = cloud_port.CloudData.search

    def search_then_stop(self, text=None, queries=None):
        assert cloud_agent.RUNNER.stop(conversation)
        return search(self, text, queries)

    monkeypatch.setattr(cloud_port.CloudData, "search", search_then_stop)
    provider = script(lucy, [plan(THREE_STEPS), {"chunks": ["never called"]}])
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")

    said = reply(lucy, CAROL, conversation)
    assert said["status"] == "cancelled" and said["content"] == "(Stopped. Nothing was changed.)"
    assert revisions(lucy, CAROL) == [] and len(provider.seen) == 1
    found = events(lucy, CAROL, conversation)
    final = {card["step"]: card["type"] for card in found
             if card["type"] in ("step.completed", "step.failed", "step.skipped",
                                 "step.cancelled")}
    assert final == {"found": "step.completed", "two": "step.cancelled",
                     "made": "step.cancelled"}
    assert [card["step"] for card in of(found, "step.started")] == ["found"]
    assert of(found, "plan.completed")[0]["payload"]["ok"] is False
    assert of(found, "run.state")[-1]["payload"]["state"] == "cancelled"
    assert runs(lucy)[0]["outcome"] == "cancelled"


# Versions and settings --------------------------------------------------------------------


def test_the_tool_and_prompt_versions_are_pinned_at_admission(lucy, monkeypatch):
    # the plain plan tool: lucy.actions_own's own binding is tested in test_lucy_cloud_actions_turns
    flags.use("-lucy.actions_own")
    songs(lucy, CAROL, LIBRARY)
    # What Lucy remembers is on by default (learning.lucy_memory): her memory tools are bound too
    loose = cloud_weft.binding(proposals_on=True, memory=True)
    assert loose.dialect == "loose" and loose.ops == "trimmed"
    assert re.fullmatch(r"plans-[0-9a-f]{16}", loose.version)
    provider = script(lucy, [{"chunks": ["Hello."]}])
    send(lucy, CAROL, converse(lucy, CAROL), "hi")
    [run] = runs(lucy)
    assert run["tool_schema_version"] == loose.version
    assert run["prompt_version"] == cloud_weft.prompt_version() != cloud_prompt.PROMPT_VERSION
    described = provider.tools[0][0]["description"]
    assert described == loose.text.description and "tracks.search" in described
    for hidden in cloud_weft.TRIMMED_OUT:
        assert hidden not in described

    # each choice is its own version, and a pinned version finds its own tool again whatever
    # the environment says by the time the turn runs
    every = {(dialect, ops): cloud_weft.binding(proposals_on=True, dialect=dialect, ops=ops)
             for dialect in cloud_weft.DIALECTS for ops in cloud_weft.OPS}
    assert len({one.version for one in every.values()}) == 4
    assert "tracks.details" in every["loose", "minimal"].text.description
    monkeypatch.setenv(cloud_weft.DIALECT_ENV, "anthropic")
    monkeypatch.setenv(cloud_weft.OPS_ENV, "minimal")
    assert cloud_weft.binding(proposals_on=True).version == every["anthropic", "minimal"].version
    again = cloud_weft.binding_for(loose.version, True)
    assert (again.dialect, again.ops) == ("loose", "trimmed")


def test_with_proposals_off_the_proposal_operations_are_hidden_and_refused(lucy):
    songs(lucy, CAROL, LIBRARY)
    lucy.client.put(f"{BASE}/settings", headers=auth(CAROL), json={"phases": {"proposals": False}})
    provider = script(lucy, [plan(THREE_STEPS), {"chunks": ["Proposals are off."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")
    [tool] = provider.tools[0]
    assert "proposals." not in tool["description"] and "proposals." not in json.dumps(tool)
    assert "tracks.search" in tool["description"]
    assert revisions(lucy, CAROL) == []
    found = events(lucy, CAROL, conversation)
    assert of(found, "plan.completed")[0]["payload"] == {
        "ok": False, "invalid": True, "duration_ms": of(found, "plan.completed")[0][
            "payload"]["duration_ms"]}
    assert not of(found, "step.started")
    # the version pinned at admission is the one for the tool she was really given
    assert runs(lucy)[0]["tool_schema_version"] == cloud_weft.binding(
        proposals_on=False, memory=True).version


def test_a_proposal_made_by_a_plan_is_saved_once_through_the_same_approval(lucy):
    ids = songs(lucy, CAROL, LIBRARY)
    script(lucy, [plan(THREE_STEPS), {"chunks": ["Proposed."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Make a mix with Burna Boy")
    shown = lucy.client.get(f"{BASE}/conversations/{conversation}", headers=auth(CAROL)).json()
    revision = shown["proposal"]["current"]
    assert revision["snapshot"]["title"] == "Afro night"
    assert {song["song_id"] for song in revision["snapshot"]["songs"]} <= set(ids[:3])

    def save(key: str):
        approved = lucy.client.post(f"{BASE}/approvals", headers=auth(CAROL), json={
            "revision": revision["id"], "hash": revision["hash"], "action": "draft"})
        assert approved.status_code == 200 and approved.json()["preflight"]["ok"], approved.text
        return lucy.client.post(f"{BASE}/commits", headers=auth(CAROL), json={
            "token": approved.json()["token"], "idempotency_key": key})

    first = save("k1")
    assert first.status_code == 200, first.text
    assert save("k1").json()["repeat"] is True
    after = lucy.client.get(f"{BASE}/revisions/{revision['id']}", headers=auth(CAROL)).json()
    assert after["snapshot"]["versions"]["saved"] is True


def test_a_refusal_reaches_the_card_in_the_persons_words_and_the_model_in_its_own(lucy):
    songs(lucy, CAROL, LIBRARY)
    provider = script(lucy, [plan({"steps": [
        {"id": "wiz", "op": "tracks.search", "input": {"text": "Wizkid"}},
        {"id": "made", "op": "proposals.change", "input": {"add": "$wiz"}},
    ]}), {"chunks": ["There is no mix yet."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "Add Wizkid to my mix")
    [failed] = of(events(lucy, CAROL, conversation), "step.failed")
    assert failed["payload"]["error"] == (
        "There is no current mix to change, so nothing was proposed.")
    assert "Use proposals.new to make one." in json.dumps(provider.seen[1][-1])


def test_a_rule_switches_one_account_back_to_the_plain_tools(lucy):
    from selecta.flags.matching import Rule, RuleKind
    from selecta.flags.rules import RuleSnapshot

    rule = Rule(RuleKind.WORKSPACES, {"ids": [lucy.workspaces[CAROL]], "on": False})
    lucy.app.state.flag_rules = RuleSnapshot(1, {cloud_weft.FLAG: (rule,)})
    for token, tools in ((CAROL, "search_songs"), (ALICE, "selecta")):
        provider = script(lucy, [{"chunks": ["Hello."]}])
        send(lucy, token, converse(lucy, token), "hi")
        assert tools in [tool["name"] for tool in provider.tools[0]], token


# With no model ----------------------------------------------------------------------------


def test_with_no_model_the_turn_still_runs_on_its_own_runtime_and_says_why(lucy, monkeypatch):
    from selecta.ai import allowance
    from selecta.ai.registry import RequestClass, Tier

    monkeypatch.setitem(allowance.ALLOWANCES, Tier.FREE, {RequestClass.EVERYDAY: 0})
    songs(lucy, CAROL, LIBRARY)
    provider = script(lucy, [{"chunks": ["never called"]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "do I have anything by Wizkid?")
    said = reply(lucy, CAROL, conversation)
    assert provider.seen == [] and said["status"] == "complete"
    assert said["content"].startswith("You've used this month's share of Lucy on your plan")
    assert "Essence" in said["content"]
    assert runs(lucy)[0]["tool_schema_version"].startswith("plans-")


# Off: exactly as before -------------------------------------------------------------------

_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{19,63}$")
_VOLATILE = {"duration_ms", "at", "created_at", "updated_at"}


def _scrub(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _scrub(inner, name) for name, inner in value.items()}
    if isinstance(value, list):
        return [_scrub(inner, key) for inner in value]
    if key in _VOLATILE:
        return f"<{key}>"
    if isinstance(value, str) and _ID.match(value):
        return "<id>"
    return value


def normalised(found: list[dict]) -> list[dict]:
    """A conversation's events with ids and times taken out: the types, in order, which of
    them belong to a plan or a step, and every payload."""
    return [{"type": event["type"], "plan": bool(event["plan"]), "step": event["step"],
             "payload": _scrub(event["payload"])} for event in found]


def flag_off_turns(party) -> list[dict]:
    """Two scripted turns on the plain tools: a search, a proposal and an answer; then a
    follow-up with a failed tool call. Returns the conversation's normalised events."""
    ids = songs(party, CAROL, LIBRARY)
    script(party, [
        {"chunks": ["Let me look. "],
         "calls": [{"name": "search_songs", "input": {"query": "Burna Boy"}}],
         "tokens_in": 1000, "tokens_out": 50},
        {"calls": [{"name": "propose_new_mix",
                    "input": {"name": "Afro night", "song_ids": ids[:2], "summary": "Two"}}],
         "tokens_in": 1200, "tokens_out": 40},
        {"chunks": ["I proposed ", "a mix of two songs."], "tokens_in": 1300, "tokens_out": 20},
    ])
    conversation = converse(party, CAROL)
    send(party, CAROL, conversation, "Make a mix with Afrobeats")
    script(party, [
        {"calls": [{"name": "propose_new_mix",
                    "input": {"name": "One", "song_ids": ids[:1], "summary": "One"}},
                   {"name": "list_mixes", "input": {}}],
         "tokens_in": 900, "tokens_out": 30},
        {"chunks": ["A mix needs two songs."], "tokens_in": 950, "tokens_out": 10},
    ])
    send(party, CAROL, conversation, "Now just the first one", client_id="c2")
    return normalised(events(party, CAROL, conversation))


def test_with_the_flag_off_a_turn_writes_exactly_the_events_it_always_did(plain):
    """The golden file was recorded from `flag_off_turns`; set `SELECTA_RECORD_LUCY_EVENTS=1` to
    update it after a deliberate change to the step card payload."""
    import os

    found = flag_off_turns(plain)
    if os.environ.get(RECORD_ENV) == "1":
        GOLDEN.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    assert found == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_with_the_flag_off_admission_pins_the_plain_tools_and_nothing_is_kept(plain):
    songs(plain, CAROL, LIBRARY)
    provider = script(plain, [
        {"calls": [{"name": "search_songs", "input": {"query": "Burna Boy"}}]},
        {"chunks": ["Three."]}])
    conversation = converse(plain, CAROL)
    send(plain, CAROL, conversation, "Any Burna Boy?")
    [run] = runs(plain)
    assert run["tool_schema_version"] == cloud_tools.TOOL_SCHEMA_VERSION
    assert run["prompt_version"] == cloud_prompt.PROMPT_VERSION
    assert "search_songs" in [tool["name"] for tool in provider.tools[0]]
    assert kept(plain, CAROL, conversation) == {}


# The page's own copy of a plan-path conversation -------------------------------------------

PAGE_EVENTS = (Path(__file__).parents[1] / "web" / "src" / "lucy" / "fixtures"
               / "planPathEvents.json")
"""What the page's reducer test is fed (`web/src/lucy/planPath.test.ts`): two real turns on the
plan path, exactly as the events route returns them, with ids and times made stable."""
RECORD_ENV = "SELECTA_RECORD_LUCY_EVENTS"
"""Set to 1 to write `PAGE_EVENTS` again from this code, after a deliberate change."""
NO_GENRE = {"steps": [
    {"id": "all", "op": "tracks.search", "input": {"text": "Burna Boy"}},
    {"id": "afro", "op": "tracks.filter",
     "input": {"from": "$all", "filters": [{"field": "genre", "value": "afrobeats"}]}},
    {"id": "one", "op": "tracks.pick", "input": {"from": "$afro", "ordinals": [1]}},
]}
NOT_AN_OPERATION = {"steps": [{"id": "gone", "op": "tracks.delete", "input": {}}]}


def stable(found: list[dict]) -> list[dict]:
    """A conversation's events as the page receives them, with every id replaced by a name
    that says what it is and when it first appeared (`plan-2`, `id-3`), event ids counted from
    1, and times and durations fixed. Two recordings of the same turns are then identical."""
    names: dict[tuple[str, str], str] = {}

    def named(kind: str, value: str | None) -> str | None:
        if value is None:
            return None
        made = names.get((kind, value))
        if made is None:
            made = f"{kind}-{sum(1 for known, _value in names if known == kind) + 1}"
            names[kind, value] = made
        return made

    def scrub(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {name: scrub(inner, name) for name, inner in value.items()}
        if isinstance(value, list):
            return [scrub(inner, key) for inner in value]
        if key == "duration_ms":
            return 12
        if key in _VOLATILE:
            return ""
        if isinstance(value, str) and _ID.match(value):
            return named("id", value)
        return value

    return [{
        "id": number, "v": event["v"], "type": event["type"], "conversation": "conversation-1",
        "turn": named("turn", event["turn"]), "run": named("run", event["run"]),
        "plan": named("plan", event["plan"]), "step": event["step"],
        "payload": scrub(event["payload"]), "at": "",
    } for number, event in enumerate(found, start=1)]


def plan_path_turns(party) -> list[dict]:
    """Two scripted turns on the plan path. The first plan's second step fails (no song has a
    genre), so its third is skipped. The second turn's first plan names an operation that is
    not there, so nothing of it runs; its second plan searches, picks and proposes a mix."""
    songs(party, CAROL, LIBRARY)
    script(party, [
        plan(NO_GENRE, chunks=["Let me look. "], tokens_in=1000, tokens_out=60),
        {"chunks": ["I can't see genres, only titles, artists and albums."],
         "tokens_in": 1200, "tokens_out": 20},
    ])
    conversation = converse(party, CAROL)
    send(party, CAROL, conversation, "Only the afrobeats ones by Burna Boy")
    script(party, [
        plan(NOT_AN_OPERATION, tokens_in=1300, tokens_out=30),
        plan(THREE_STEPS, tokens_in=1400, tokens_out=70),
        {"chunks": ["I proposed two by Burna Boy."], "tokens_in": 1600, "tokens_out": 20},
    ])
    send(party, CAROL, conversation, "Make a mix with Burna Boy", client_id="c2")
    return stable(events(party, CAROL, conversation))


def test_the_pages_recorded_plan_path_events_are_what_a_turn_writes_today(lucy):
    """The page's reducer test reads a recording, so the recording has to stay true: a change
    to an event's shape, a card's title or a sentence fails here until it is recorded again
    (`SELECTA_RECORD_LUCY_EVENTS=1`) and the page's test is read against the new one."""
    import os

    found = plan_path_turns(lucy)
    if os.environ.get(RECORD_ENV) == "1":
        PAGE_EVENTS.parent.mkdir(parents=True, exist_ok=True)
        # one event a line: a change to one event is one changed line
        lines = ",\n".join(json.dumps(event, ensure_ascii=False) for event in found)
        PAGE_EVENTS.write_bytes(f"[\n{lines}\n]\n".encode())
    assert found == json.loads(PAGE_EVENTS.read_text(encoding="utf-8"))
    kinds = {event["type"] for event in found}
    assert {"plan.started", "step.queued", "step.started", "step.completed", "step.failed",
            "step.skipped", "plan.completed", "proposal.revision"} <= kinds
    ended = [event["payload"] for event in found if event["type"] == "plan.completed"]
    assert [(one["ok"], one["invalid"]) for one in ended] == [
        (False, False), (False, True), (True, False)]


def test_the_turns_product_facts_reach_the_facts_operations(lucy):
    songs(lucy, CAROL, LIBRARY)
    script(lucy, [plan({"steps": [{"id": "plans", "op": "plans.list", "input": {}},
                                  {"id": "me", "op": "account.me", "input": {}}]}),
                  {"chunks": ["You are on Free."]}])
    conversation = converse(lucy, CAROL)
    send(lucy, CAROL, conversation, "What plan am I on?")
    found = events(lucy, CAROL, conversation)
    assert [card["payload"]["op"] for card in of(found, "step.completed")] == [
        "plans.list", "account.me"]
    assert of(found, "plan.completed")[0]["payload"]["ok"] is True


def test_asked_what_she_can_do_lucy_is_shown_an_answer_that_names_only_what_she_can(lucy):
    """To-do T-20261201-28e6, with the scripted model: the turn's instructions carry the worked
    answer, and the model's reply reaches the person as written."""
    provider = script(lucy, [{"chunks": ["I can make you a mix from your library. Want one?"]}])
    talk = converse(lucy, ALICE)
    send(lucy, ALICE, talk, "what can you do?")
    system = provider.systems[0][0]
    assert "Asked what you can do" in system and "Name nothing you can't do." in system
    assert "I can make you a mix from your library" in system
