"""Lucy's one-click actions inside a whole turn (flag `lucy.actions`), with a scripted model.

With the actions on and the account mix in use, admission pins the tool and prompt that offer
them; a plan's action step waits for the person and becomes a card in the conversation, the
model reads that nothing has happened yet, a proposed change gets its Apply card from the host,
and Lucy's next turn is told what the person did with it. With `lucy.actions` off, or the
account mix not in use, the turn is exactly the one before: the same tool and prompt, the
recipes, and no cards. Alice is on Premium (`cloud_party`)."""

from __future__ import annotations

import lucy_cloud_paths
import pytest
from cloud_helpers import grant_hosted_media
from cloud_party import ALICE, auth
from test_lucy_cloud_plans import (
    _party,
    converse,
    events,
    of,
    plan,
    runs,
    script,
    send,
    songs,
)

from selecta import flags
from selecta.lucy import cloud_agent, cloud_prompt, cloud_weft

pytest_plugins = ("cloud_party",)
BASE = "/api/lucy-cloud"
LIBRARY = [("Ye", "Burna Boy"), ("Last Last", "Burna Boy"), ("Essence", "Wizkid"),
           ("Rain", "Someone")]


def _use(party, monkeypatch, extra: str = "") -> None:
    _party(party, monkeypatch, lucy_cloud_paths.flag_text(extra, path=lucy_cloud_paths.PLANS))


@pytest.fixture
def lucy(party, monkeypatch):
    grant_hosted_media(party.engine, party.app)  # the account mix: it needs the cloud library
    _use(party, monkeypatch)
    yield party
    cloud_agent.RUNNER.wait()
    flags.use(None)


def _mix_of(party, ids: list[int]) -> None:
    made = party.client.put("/api/mix/order", headers=auth(ALICE),
                            json={"song_ids": ids, "name": "Friday"})
    assert made.status_code == 200, made.text


def _now(party) -> list[int]:
    got = party.client.get("/api/mix", headers=auth(ALICE))
    assert got.status_code == 200, got.text
    return [item["song_id"] for item in got.json()["mix"]]


def _snapshot(party, talk: str) -> dict:
    got = party.client.get(f"{BASE}/conversations/{talk}", headers=auth(ALICE))
    assert got.status_code == 200, got.text
    return got.json()


def test_a_turn_asks_with_a_card_the_model_is_told_it_waits_and_the_next_turn_learns(lucy):
    ye, last, essence, rain = songs(lucy, ALICE, LIBRARY)
    _mix_of(lucy, [ye, last, rain])
    provider = script(lucy, [
        plan({"steps": [{"id": "found", "op": "tracks.search", "input": {"text": "Wizkid"}},
                        {"id": "next", "op": "mix.playNext", "input": {"song": "$found[1]"}}]}),
        {"chunks": ["I asked to play Essence next; it waits for your click."]}])
    talk = converse(lucy, ALICE)
    send(lucy, ALICE, talk, "Play Essence next")
    [run] = runs(lucy)
    # What Lucy remembers is on by default (learning.lucy_memory): her memory tools are bound too
    acting = cloud_weft.binding(proposals_on=True, actions=True, memory=True)
    assert run["tool_schema_version"] == acting.version
    assert run["prompt_version"] == cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS
    assert "mix.playNext" in provider.tools[0][0]["description"]
    assert "ask with an action" in provider.systems[0][0]
    told = provider.seen[1][-1]["content"]
    told = told if isinstance(told, str) else str(told)
    assert "waiting for approval" in told and "Nothing has happened until they click" in told
    (card,) = _snapshot(lucy, talk)["actions"]
    assert card["kind"] == "mix.playNext" and card["status"] == "pending"
    assert card["title"] == "Play a song next: Wizkid - Essence"
    found = events(lucy, ALICE, talk)
    (proposed,) = of(found, "action.proposed")
    assert proposed["payload"]["action"]["id"] == card["id"]
    assert of(found, "step.waiting")[0]["payload"]["approval"] == card["id"]
    assert _now(lucy) == [ye, last, rain]  # nothing changed before the click

    done = lucy.client.post(f"{BASE}/actions/{card['id']}/accept", headers=auth(ALICE),
                            json={"idempotency_key": "k1"})
    assert done.status_code == 200, done.text
    assert _now(lucy) == [essence, ye, last, rain]  # nothing plays, so it goes first
    (updated,) = [one for one in of(events(lucy, ALICE, talk), "action.updated")
                  if one["payload"]["action"]["status"] == "applied"]
    assert updated["payload"]["action"]["id"] == card["id"]

    later = script(lucy, [{"chunks": ["Glad it is in."]}])
    send(lucy, ALICE, talk, "Thanks", client_id="c2")
    assert "the person accepted 'Play a song next: Wizkid - Essence'" in later.systems[0][2]


def test_a_proposed_change_in_a_turn_gets_its_apply_card(lucy):
    ye, last, _essence, rain = songs(lucy, ALICE, LIBRARY)
    _mix_of(lucy, [ye, last, rain])
    script(lucy, [plan({"steps": [{"id": "cut", "op": "proposals.change",
                                   "input": {"remove": "$mix[3]"}}]}),
                  {"chunks": ["I proposed taking Rain out."]}])
    talk = converse(lucy, ALICE)
    send(lucy, ALICE, talk, "Take the last song out")
    (card,) = _snapshot(lucy, talk)["actions"]
    assert card["kind"] == "mix.apply" and card["status"] == "pending"
    assert card["preview"]["before"] == 3 and card["preview"]["after"] == 2
    assert _snapshot(lucy, talk)["proposal"]["current"]["snapshot"]["versions"]["target"] == (
        "current mix")
    done = lucy.client.post(f"{BASE}/actions/{card['id']}/accept", headers=auth(ALICE),
                            json={"idempotency_key": "k1", "option": "apply"})
    assert done.status_code == 200, done.text
    assert _now(lucy) == [ye, last]
    # the pane's proposal reads as saved now, so its Save is not offered twice
    assert _snapshot(lucy, talk)["proposal"]["current"]["snapshot"]["versions"]["saved"]


@pytest.mark.parametrize("off", ["-lucy.actions", "no account mix"])
def test_with_actions_off_or_no_account_mix_the_turn_is_the_one_before(party, monkeypatch, off):
    if off == "no account mix":
        # no cloud library granted: no account mix, and without lucy.actions_own (on by default)
        _use(party, monkeypatch, "-lucy.actions_own")
    else:
        grant_hosted_media(party.engine, party.app)
        _use(party, monkeypatch, "-lucy.actions")
    try:
        songs(party, ALICE, LIBRARY)
        provider = script(party, [
            plan({"steps": [{"id": "found", "op": "tracks.search", "input": {"text": "Wizkid"}},
                            {"id": "next", "op": "mix.playNext",
                             "input": {"song": "$found[1]"}}]}),
            {"chunks": ["Done."]}])
        talk = converse(party, ALICE)
        send(party, ALICE, talk, "Play Essence next")
        [run] = runs(party)
        assert run["tool_schema_version"] == cloud_weft.binding(proposals_on=True,
                                                                memory=True).version
        assert run["prompt_version"] == cloud_prompt.PLAN_PROMPT_VERSION
        assert "mix.playNext" not in provider.tools[0][0]["description"]
        assert "ask with an action" not in provider.systems[0][0]
        assert _snapshot(party, talk)["actions"] == []
        assert of(events(party, ALICE, talk), "action.proposed") == []
    finally:
        cloud_agent.RUNNER.wait()
        flags.use(None)


def test_an_action_left_applying_by_a_stopped_process_offers_try_again(lucy):
    """Accept claims the row (applying) before it runs. A claim older than a minute that never
    ended (its process stopped) is failed in plain words when the card is next read or pressed,
    so Try again works (T-20261201-c5be); a page-run kind is left to its page."""
    import sqlalchemy as sa

    from selecta.lucy import cloud_actions, cloud_actions_store
    from selecta.lucy.cloud_action_schema import lucy_cloud_actions as actions
    from selecta.persistence import transaction

    assert cloud_actions_store.PAGE_RUN_KINDS == cloud_actions.PAGE_KINDS
    ye, last, _essence, rain = songs(lucy, ALICE, LIBRARY)
    _mix_of(lucy, [ye, last, rain])
    script(lucy, [plan({"steps": [{"id": "found", "op": "tracks.search",
                                   "input": {"text": "Wizkid"}},
                                  {"id": "next", "op": "mix.playNext",
                                   "input": {"song": "$found[1]"}}]}),
                  {"chunks": ["It waits for your click."]}])
    talk = converse(lucy, ALICE)
    send(lucy, ALICE, talk, "Play Essence next")
    (card,) = _snapshot(lucy, talk)["actions"]
    ws = lucy.workspaces[ALICE]

    def claim(age: float) -> None:
        with transaction(lucy.engine, ws) as conn:
            conn.execute(actions.update().where(actions.c.id == card["id"]).values(
                status="applying", accept_key="lost",
                updated_at=sa.select(actions.c.created_at).where(
                    actions.c.id == card["id"]).scalar_subquery() - age))

    claim(5)  # a claim still in its first minute is left running
    assert _snapshot(lucy, talk)["actions"][0]["status"] == "applying"
    claim(cloud_actions_store.STUCK_AFTER_S + 30)
    (stuck,) = _snapshot(lucy, talk)["actions"]
    assert (stuck["status"], stuck["error"]) == ("failed", cloud_actions_store.STUCK_WORDS)
    assert any(one["payload"]["action"]["status"] == "failed"
               for one in of(events(lucy, ALICE, talk), "action.updated"))
    again = lucy.client.post(f"{BASE}/actions/{card['id']}/accept", headers=auth(ALICE),
                             json={"idempotency_key": "k2"})
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "applied"


def test_without_the_account_mix_lucy_actions_own_offers_the_actions_that_leave_it_alone(
        party, monkeypatch):
    _use(party, monkeypatch, "+lucy.actions_own")  # no cloud library granted: no account mix
    try:
        songs(party, ALICE, LIBRARY)
        provider = script(party, [
            plan({"steps": [{"id": "found", "op": "tracks.search", "input": {"text": "Wizkid"}},
                            {"id": "love", "op": "songs.favourite",
                             "input": {"songs": "$found[1]"}}]}),
            {"chunks": ["I asked to favourite Essence; it waits for your click."]}])
        talk = converse(party, ALICE)
        send(party, ALICE, talk, "Favourite Essence")
        [run] = runs(party)
        own = cloud_weft.binding(proposals_on=True, actions=True, account=False, memory=True)
        assert run["tool_schema_version"] == own.version
        assert run["prompt_version"] == cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS_OWN
        offered = provider.tools[0][0]["description"]
        assert "songs.favourite" in offered and "mix.playNext" not in offered
        assert "ask with an action" in provider.systems[0][0]
        (card,) = _snapshot(party, talk)["actions"]
        assert card["kind"] == "songs.favourite" and card["status"] == "pending"
    finally:
        cloud_agent.RUNNER.wait()
        flags.use(None)
