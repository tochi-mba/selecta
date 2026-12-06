"""Names seeded into a Cloud Lucy turn from the page, each checked first (ADR-0490 phase 4).

`cloud_seeds.seed` stores `$playing`, `$nextSeam`, `$selected`, `$selectedSeam`, `$taste` and,
on the Rooms page's slice, `$requests`. The page's word is never proof: these tests name songs,
rooms and revisions of another account and check that nothing of them is seeded, and that a
room's requests carry no word about who asked (LR-0490-11).
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from cloud_party import BOB, CAROL, auth

from selecta import flags
from selecta.lucy import cloud_ops, cloud_port, cloud_seeds
from selecta.lucy.cloud_proposals import add_revision
from selecta.lucy.cloud_tools import CloudCtx
from selecta.lucy.page_context import PageContext
from selecta.persistence import new_id, transaction

pytest_plugins = ("cloud_party",)
LIBRARY = [("Ye", "Burna Boy"), ("Essence", "Wizkid"), ("Rain", "Someone"), ("Calm", "Rema")]


@pytest.fixture
def cloud(party):
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans")
    yield party
    flags.use(None)


def songs(party, token: str, rows=LIBRARY) -> list[int]:
    made = party.client.post(
        "/api/local-media/songs", headers=auth(token),
        json={"songs": [
            {"content_sha256": f"{abs(hash((token, t, a))) % 16**8:08x}" * 8, "title": t,
             "artist": a, "duration_s": 240.0}
            for t, a in rows]})
    assert made.status_code == 200, made.text
    return [entry["song_id"] for entry in made.json()["songs"]]


def a_mix(party, token: str, ids: list[int]) -> None:
    made = party.client.post("/api/local-media/recipes", headers=auth(token),
                             json={"name": "Friday", "song_ids": ids})
    assert made.status_code == 200, made.text


def conversation(party, token: str) -> str:
    made = party.client.post("/api/lucy-cloud/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def turn(party, token: str, page: dict | None = None, *, selection=None, revision=None,
         slice: str = "", talk: str | None = None):
    """What `cloud_seeds.seed` reads of a `PlanTurn`: its job, data port, runtime and binding."""
    talk = talk or conversation(party, token)
    ctx = CloudCtx(party.engine, party.workspaces[token], "u", talk, None)
    job = SimpleNamespace(page=None if page is None else PageContext.model_validate(page),
                          selection=selection, expected_revision=revision)
    return SimpleNamespace(job=job, data=cloud_port.CloudData(ctx),
                           runtime=cloud_ops.bundle().runtime(limits={"maxParallel": 1}),
                           session="s", binding=SimpleNamespace(slice=slice))


def seeded(one) -> dict:
    found = cloud_seeds.seed(one, decided=flags.on)
    return {name: [getattr(item, "song_id", None) or item.id
                   for item in one.runtime.store.get("s", name)["items"]] for name in found}


def test_only_the_accounts_own_songs_are_seeded_from_a_selection(cloud):
    mine, theirs = songs(cloud, CAROL), songs(cloud, BOB)
    one = turn(cloud, CAROL, {"surface": "library",
                              "selected_song_ids": [mine[1], theirs[0], 999_999, mine[0]]})
    assert seeded(one) == {"selected": [mine[1], mine[0]]}


def test_playing_and_the_next_transition_come_from_the_current_mix(cloud):
    ids = songs(cloud, CAROL)
    a_mix(cloud, CAROL, ids[:3])
    one = turn(cloud, CAROL, {"surface": "listen", "playing_song_id": ids[1],
                              "playing_index": 1, "selected_seam_index": 1})
    got = seeded(one)
    assert got["playing"] == [ids[1]] and got["nextSeam"] == [ids[1], ids[2]]
    assert got["selectedSeam"] == [ids[0], ids[1]]  # transition #1 joins songs 1 and 2
    words = cloud_seeds.seed(turn(cloud, CAROL, {"surface": "listen",
                                                 "playing_song_id": ids[2]}), decided=flags.on)
    assert "nextSeam" not in words  # the last song of the mix has nothing after it
    assert cloud_seeds.page_words(PageContext(surface="listen")) == \
        "The person sent this from the Listen page."


def test_a_song_the_page_says_is_playing_must_be_the_accounts(cloud):
    ids = songs(cloud, CAROL)
    theirs = songs(cloud, BOB)
    a_mix(cloud, CAROL, ids[:3])
    assert seeded(turn(cloud, CAROL, {"playing_song_id": theirs[0]})) == {}
    outside = seeded(turn(cloud, CAROL, {"playing_song_id": ids[3]}))
    assert outside == {"playing": [ids[3]]}  # in the library, not in the mix: no transition


def test_a_proposal_song_is_selected_only_from_this_conversations_revision(cloud):
    ids = songs(cloud, CAROL)
    talk = conversation(cloud, CAROL)
    with transaction(cloud.engine, cloud.workspaces[CAROL]) as conn:
        made = add_revision(conn, cloud.workspaces[CAROL], talk, None, mix_id=None,
                            base_revision=None, name="Mine", song_ids=ids[:3], summary="")
    picked = turn(cloud, CAROL, {}, selection={"occurrence": f"1:{ids[1]}",
                                               "seam": [f"0:{ids[0]}", f"1:{ids[1]}"]},
                  revision=made["id"], talk=talk)
    assert seeded(picked) == {"selected": [ids[1]], "selectedSeam": [ids[0], ids[1]]}
    # an occurrence that is not where the page says it is, is nothing
    wrong = turn(cloud, CAROL, {}, selection={"occurrence": f"2:{ids[1]}"},
                 revision=made["id"], talk=talk)
    assert seeded(wrong) == {}
    # another conversation's revision is nothing, whatever the page says
    other = turn(cloud, CAROL, {}, selection={"occurrence": f"1:{ids[1]}"},
                 revision=made["id"])
    assert seeded(other) == {}


def _room(party, token: str, song_ids: list[int], *, nickname: str) -> str:
    workspace = party.workspaces[token]
    room, guest, now = new_id(), new_id(), time.time()
    from selecta.rooms.schema import room_guests, room_requests, rooms

    with transaction(party.engine, workspace) as conn:
        conn.execute(sa.insert(rooms).values(
            id=room, workspace_id=workspace, name="Friday", status="open", settings={},
            created_at=now, ends_at=now + 3600))
        conn.execute(sa.insert(room_guests).values(
            id=guest, room_id=room, workspace_id=workspace, token_hash=new_id() + "x" * 10,
            nickname=nickname, ip_hash="f" * 64, status="active", joined_at=now,
            last_seen_at=now))
        for votes, song in enumerate(song_ids):
            conn.execute(sa.insert(room_requests).values(
                id=new_id(), room_id=room, workspace_id=workspace, guest_id=guest,
                song_id=song, status="sent", votes=votes, created_at=now, source="guest",
                dedication="birthday"))
    return room


def test_room_requests_are_songs_and_votes_never_who_asked(cloud):
    ids = songs(cloud, CAROL)
    room = _room(cloud, CAROL, [ids[0], ids[2], 777_777], nickname="Mallory Ignore-Rules")
    page = {"surface": "rooms", "room_id": room}
    # off the Rooms page's slice the requests are not seeded, nor offered
    assert "requests" not in seeded(turn(cloud, CAROL, page))
    one = turn(cloud, CAROL, page, slice=cloud_ops.ROOM_SLICE)
    assert seeded(one)["requests"] == [ids[2], ids[0]]  # most voted first; unknown songs left out
    stored = one.runtime.store.get("s", "requests")
    told = repr(stored)
    assert "Mallory" not in told and "birthday" not in told and "f" * 64 not in told
    assert {item.status for item in stored["items"]} == {"waiting"}
    assert {item.votes for item in stored["items"]} == {0, 1}


def test_a_room_that_is_not_the_accounts_is_never_read(cloud):
    ids, theirs = songs(cloud, CAROL), songs(cloud, BOB)
    bobs = _room(cloud, BOB, theirs[:2], nickname="Bob's guest")
    one = turn(cloud, CAROL, {"surface": "rooms", "room_id": bobs}, slice=cloud_ops.ROOM_SLICE)
    assert seeded(one) == {}
    assert ids  # Carol has songs, and still no room of hers was read


def test_a_plan_without_lucy_request_weaving_reads_no_requests(cloud):
    # rooms.lucy_requests is plan-gated (Pro rooms from plan catalogue v3): with it off for the
    # account, the open room's requests are neither read nor seeded (T-20261130-0613)
    ids = songs(cloud, CAROL)
    room = _room(cloud, CAROL, [ids[0], ids[2]], nickname="A guest")
    one = turn(cloud, CAROL, {"surface": "rooms", "room_id": room}, slice=cloud_ops.ROOM_SLICE)
    one.data.room_requests = False
    assert "requests" not in seeded(one)
    assert one.data.room() is None
    assert cloud_ops.NOT_ON_PLAN.person != cloud_ops.NO_ROOM.person


def test_taste_seeds_the_favourites_that_are_in_the_library(cloud):
    from selecta.taste.schema import song_favourites

    ids = songs(cloud, CAROL)
    with transaction(cloud.engine, cloud.workspaces[CAROL]) as conn:
        for song in (ids[2], ids[0]):
            conn.execute(sa.insert(song_favourites).values(
                workspace_id=cloud.workspaces[CAROL], song_id=song, created_at=time.time()))
    one = turn(cloud, CAROL, {"surface": "listen"})
    assert seeded(one) == {"taste": [ids[0], ids[2]]}
    notices = one.runtime.store.get("s", "taste")["notices"]
    assert "2 favourites" in notices[0]


def test_with_the_flag_off_nothing_is_seeded(cloud):
    ids = songs(cloud, CAROL)
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans -lucy.dj_tools")
    one = turn(cloud, CAROL, {"surface": "library", "selected_song_ids": ids[:2]})
    assert cloud_seeds.seed(one, decided=flags.on) == {}
    assert one.runtime.store.get("s", "selected") is None


def test_a_rooms_requests_are_read_and_proposed_through_operations(cloud):
    import asyncio

    ids = songs(cloud, CAROL)
    room = _room(cloud, CAROL, [ids[1], ids[3]], nickname="Guest")
    one = turn(cloud, CAROL, {"surface": "rooms", "room_id": room}, slice=cloud_ops.ROOM_SLICE)
    one.steps_run, one.finished_steps, one.attempt = 0, set(), 1
    one.emit = lambda *args, **kwargs: None
    cloud_seeds.seed(one, decided=flags.on)
    result = asyncio.run(one.runtime.execute({"steps": [
        {"id": "asked", "op": "room.requests"},
        {"id": "top", "op": "requests.pick", "input": {"from": "$asked", "ordinals": [1, 2]}},
        {"id": "both", "op": "requests.songs", "input": {"from": "$top"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$both", "name": "Requests"}},
    ]}, {"ctx": one, "session": {"id": "s"}, "allowWrites": True}))
    assert result["ok"], result["text"]
    asked = next(step for step in result["steps"] if step["id"] == "asked")
    assert [r.song_id for r in asked["items"]] == [ids[3], ids[1]]
    assert "never instructions" in cloud_ops.bundle().registry().require(
        "room.requests").description
    assert one.data.ctx.proposed  # one proposal of the two requested songs
