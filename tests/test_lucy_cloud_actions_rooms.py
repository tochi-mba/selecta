"""Lucy's room and playback actions (flag `lucy.actions`): a room opened and ended by the card
with the Rooms page's own gate and service, and the music moved by the card's page, which says
how it went (`/done`). Alice is on a plan with Rooms (`cloud_party`)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cloud_party import ALICE, auth
from support.lucy_cloud_actions import Events, Turn, _plan

from selecta import flags
from selecta.lucy import cloud_actions, cloud_cards, cloud_ops, cloud_port
from selecta.lucy.cloud_tools import CloudCtx
from selecta.persistence import new_id

pytest_plugins = ("cloud_party",)


@pytest.fixture
def lucy(party):
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans +lucy.actions")
    yield party
    flags.use(None)


def _user(party, token: str) -> str:
    import sqlalchemy as sa

    with party.engine.connect() as connection:
        return connection.execute(sa.text("SELECT id FROM users WHERE auth_subject = :subject"),
                                  {"subject": f"user_{token.split('-')[0]}"}).scalar_one()


def _turn(party, token: str = ALICE) -> tuple[Turn, str]:
    made = party.client.post("/api/lucy-cloud/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    talk = made.json()["id"]
    ws, user = party.workspaces[token], _user(party, token)
    ctx = CloudCtx(party.engine, ws, user, talk, new_id())
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1},
                                         approval_ttl_ms=cloud_actions.TTL_MS)
    job = SimpleNamespace(engine=party.engine, workspace_id=ws, user_id=user,
                          conversation_id=talk, turn_id=ctx.turn_id)
    turn = Turn(job=job, data=cloud_port.CloudData(ctx), runtime=runtime,
                bundle=cloud_ops.bundle(), events=Events(), plan_id=new_id())
    cloud_ops.seed(runtime.store, turn.session, turn.data)
    return turn, talk


def _cards(party, talk: str, token: str = ALICE) -> list[dict]:
    got = party.client.get(f"/api/lucy-cloud/conversations/{talk}", headers=auth(token))
    assert got.status_code == 200, got.text
    return got.json()["actions"]


def _press(party, action: str, what: str, token: str = ALICE, **body):
    return party.client.post(f"/api/lucy-cloud/actions/{action}/{what}", headers=auth(token),
                             json=body or None)


def _room(party, token: str = ALICE):
    return party.client.get("/api/rooms/current", headers=auth(token)).json()["room"]


def test_a_room_opened_by_the_card_is_the_pages_own_room_and_undo_ends_it(lucy):
    turn, talk = _turn(lucy)
    _plan(turn, [{"id": "open", "op": "room.open",
                  "input": {"name": "Garden party", "preset": "House Party"}}])
    (card,) = _cards(lucy, talk)
    assert card["kind"] == "room.open" and card["status"] == "pending"
    assert card["title"] == "Open a room: Garden party"
    assert _room(lucy) is None
    done = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "applied" and done.json()["undo"] == {"available": True}
    opened = _room(lucy)
    assert opened["room"]["name"] == "Garden party"
    assert opened["room"]["settings"]["votes"] is True
    undone = _press(lucy, card["id"], "undo", idempotency_key="u1")
    assert undone.status_code == 200 and undone.json()["status"] == "undone"
    assert _room(lucy) is None


def test_ending_a_room_from_the_card_has_no_undo_and_a_gone_room_is_stale(lucy):
    lucy.open_room(ALICE)
    turn, talk = _turn(lucy)
    _plan(turn, [{"id": "end", "op": "room.end", "input": {}}])
    (card,) = _cards(lucy, talk)
    assert card["title"] == "End your room: Garden party"
    done = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert done.status_code == 200, done.text
    assert done.json()["undo"] == {"available": False,
                                   "reason": cloud_cards.NO_UNDO["room.end"]}
    assert _room(lucy) is None
    # a second card made while that room was open is stale once it has ended
    lucy.open_room(ALICE)
    turn, talk = _turn(lucy)
    _plan(turn, [{"id": "end", "op": "room.end", "input": {}}])
    (card,) = _cards(lucy, talk)
    ended = lucy.client.post(f"/api/rooms/{_room(lucy)['room']['id']}/end", headers=auth(ALICE))
    assert ended.status_code == 200, ended.text
    refused = _press(lucy, card["id"], "accept", idempotency_key="k2")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "stale"


def test_moving_the_music_is_carried_out_by_the_page_which_says_how_it_went(lucy):
    laptop = lucy.speaker_on(ALICE)
    kitchen = lucy.register(ALICE, "Kitchen")["device"]["id"]
    turn, talk = _turn(lucy)
    _plan(turn, [{"id": "move", "op": "playback.moveTo", "input": {"device": "kitchen"}}])
    (card,) = _cards(lucy, talk)
    assert card["title"] == "Move the music: to Kitchen" and card["run_on_page"] is None
    asked = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert asked.status_code == 200, asked.text
    assert asked.json()["status"] == "applying"
    assert asked.json()["run_on_page"] == {
        "kind": "playback.moveTo",
        "args": {"device_id": kitchen, "device_name": "Kitchen", "move": True}}
    assert laptop != kitchen
    done = _press(lucy, card["id"], "done", outcome="applied")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "applied" and done.json()["run_on_page"] is None
    assert _press(lucy, card["id"], "done", outcome="applied").status_code == 200
    late = _press(lucy, card["id"], "done", outcome="failed")
    assert late.status_code == 409 and late.json()["detail"]["code"] == "not_waiting"


def test_undo_moves_the_music_back_through_the_page_to_the_device_that_played(lucy):
    """The device that was playing is kept for Undo (T-20261201-5d60): Undo answers a move back
    for the page to carry out, and its /done ends the card undone, or leaves it applied with
    the device's own words when the music could not go back."""
    laptop = lucy.speaker_on(ALICE)
    lucy.register(ALICE, "Kitchen")
    for outcome in ("applied", "failed"):
        turn, talk = _turn(lucy)
        _plan(turn, [{"id": "move", "op": "playback.moveTo", "input": {"device": "kitchen"}}])
        (card,) = _cards(lucy, talk)
        assert _press(lucy, card["id"], "accept", idempotency_key="k1").status_code == 200
        moved = _press(lucy, card["id"], "done", outcome="applied").json()
        assert moved["status"] == "applied" and moved["undo"] == {"available": True}
        back = _press(lucy, card["id"], "undo", idempotency_key="u1")
        assert back.status_code == 200, back.text
        assert back.json()["status"] == "applying"
        page = back.json()["run_on_page"]
        assert page["kind"] == "playback.moveTo" and page["args"]["device_id"] == laptop
        assert page["args"]["undo"] is True and page["args"]["move"] is True
        said = "Speaker didn't answer." if outcome == "failed" else "The music is on Speaker now."
        ended = _press(lucy, card["id"], "done", outcome=outcome, message=said)
        assert ended.status_code == 200, ended.text
        if outcome == "applied":
            assert ended.json()["status"] == "undone"
            assert ended.json()["result"]["message"] == said
        else:
            assert ended.json()["status"] == "applied"
            assert ended.json()["undo"] == {"available": False, "reason": said}
        assert ended.json()["run_on_page"] is None


def test_only_a_page_run_action_takes_a_report_from_the_page(lucy):
    turn, talk = _turn(lucy)
    _plan(turn, [{"id": "open", "op": "room.open", "input": {"name": "Later"}}])
    (card,) = _cards(lucy, talk)
    refused = _press(lucy, card["id"], "done", outcome="applied")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "not_waiting"
    assert _cards(lucy, talk)[0]["status"] == "pending"


def test_undo_on_a_guest_request_card_puts_the_answer_back(lucy):
    from selecta.lucy import cloud_actions_run as run

    opened = lucy.open_room(ALICE)
    room_id = opened["room"]["id"]
    guest = lucy.guest_client()
    assert guest.post("/api/guest/join", json={"code": opened["code"]}).status_code == 201
    asked = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 5})
    assert asked.status_code == 201, asked.text
    request_id = asked.json()["request_id"]
    ws = lucy.workspaces[ALICE]
    env = run.Env(lucy.engine, ws, _user(lucy, ALICE), rooms=lambda: lucy.app.state.rooms)
    done = run.room_requests(env, {"songs": [5], "decision": "decline"})
    assert done["message"] == "Turned down 1 request."
    assert done["undo"] == {"room_id": room_id, "requests": [[request_id, "accepted"]]}

    def mine() -> dict:
        view = guest.get(f"/api/guest/rooms/{room_id}").json()
        return next(one for one in view["my_requests"] if one["request_id"] == request_id)

    assert mine()["status"] == "passed"
    back = run.UNDO["room.requests"](env, done["undo"])
    assert back["message"] == "1 request is waiting for your answer again."
    assert mine()["status"] == "accepted"
    # once the room has ended there is nothing to take back
    lucy.client.post(f"/api/rooms/{room_id}/end", headers=auth(ALICE))
    with pytest.raises(run.Refusal):
        run.UNDO["room.requests"](env, done["undo"])
