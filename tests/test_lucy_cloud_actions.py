"""Lucy's one-click actions, end to end on a Cloud account (flag `lucy.actions`).

A turn's plan asks for an action; WeftAI holds the step at `waiting` (ADR-0016) and the end of
the plan keeps it as a card (`cloud_actions.after_plan`). The card's Accept resumes the step in
another request, which re-checks the account mix it changes and refuses a stale one in words;
the same key again answers the same; Not now runs nothing; Undo puts the mix back while the
change is still the latest. A newer action of the same kind replaces an older one, another
person's action answers like a made-up id, and the flag or Lucy off refuses. With the account
mix in use, Lucy reads the mix that plays, not the browser's recipes. Synthetic songs only.
"""

# ruff: noqa: F811  (each test takes the `cloud` fixture imported below)
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
import sqlalchemy as sa
from cloud_helpers import grant_hosted_media
from test_cloud_brain_routes import ALICE, BOB, _auth, cloud  # noqa: F401  (the fixture)

from selecta import flags, mix
from selecta.lucy import cloud_actions, cloud_cards, cloud_ops, cloud_port
from selecta.lucy import cloud_actions_run as run
from selecta.lucy.cloud_tools import CloudCtx
from selecta.persistence import new_id, transaction
from selecta.work.schema import outbox_events

ON = "+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans +lucy.actions"


@pytest.fixture
def lucy(cloud):
    grant_hosted_media(cloud["engine"], cloud["app"])  # account mixes need the cloud library
    flags.use(ON)
    yield cloud
    flags.use(None)


def _who(cloud, token: str) -> tuple[str, str]:
    """The token's own workspace and user."""
    with cloud["engine"].connect() as connection:
        row = connection.execute(sa.text(
            "SELECT w.id, u.id FROM workspaces w JOIN users u ON u.id = w.owner_user_id"
            " WHERE u.auth_subject = :subject ORDER BY w.created_at"),
            {"subject": f"user_{token}"}).first()
    assert row is not None
    return row[0], row[1]


def _order(cloud, songs: list[int], token: str = ALICE) -> None:
    made = cloud["client"].put("/api/mix/order", headers=_auth(token),
                               json={"song_ids": songs, "name": "Friday"})
    assert made.status_code == 200, made.text


def _mix(cloud, token: str = ALICE) -> list[int]:
    got = cloud["client"].get("/api/mix", headers=_auth(token))
    assert got.status_code == 200, got.text
    return [item["song_id"] for item in got.json()["mix"]]


def _talk(cloud, token: str = ALICE) -> str:
    made = cloud["client"].post("/api/lucy-cloud/conversations", headers=_auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def _actions(cloud, talk: str, token: str = ALICE) -> list[dict]:
    got = cloud["client"].get(f"/api/lucy-cloud/conversations/{talk}", headers=_auth(token))
    assert got.status_code == 200, got.text
    return got.json()["actions"]


def _read_only(cloud, talk: str, token: str = ALICE) -> dict[str, str]:
    got = cloud["client"].get(f"/api/lucy-cloud/conversations/{talk}", headers=_auth(token))
    assert got.status_code == 200, got.text
    return got.json()["actions_read_only"]


def _press(cloud, action: str, what: str, token: str = ALICE, **body: Any):
    return cloud["client"].post(f"/api/lucy-cloud/actions/{action}/{what}",
                                headers=_auth(token), json=body or None)


class Events:
    def __init__(self) -> None:
        self.seen: list[tuple[str, dict]] = []

    def emit(self, kind: str, payload: dict, *, plan: str | None = None,
             step: str | None = None) -> None:
        self.seen.append((kind, payload))


@dataclass
class Turn:
    """What `cloud_actions.after_plan` and the card hooks ask of a turn (`cloud_weft.PlanTurn`)."""

    job: Any
    data: Any
    runtime: Any
    bundle: Any
    events: Events
    session: str = "s"
    plan_id: str | None = None
    attempt: int = 1
    steps_run: int = 0
    auto_apply: bool = False
    finished_steps: set[str] = field(default_factory=set)
    said: dict[str, list[str]] = field(default_factory=dict)
    refusals: dict[str, str] = field(default_factory=dict)
    action_results: dict[str, dict] = field(default_factory=dict)
    action_outcomes: dict[str, dict] = field(default_factory=dict)
    cards: list[tuple[str, dict]] = field(default_factory=list)

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        self.cards.append((type, payload))


def _turn(cloud, talk: str, token: str = ALICE, *, auto: bool = False) -> Turn:
    ws, user = _who(cloud, token)
    ctx = CloudCtx(cloud["engine"], ws, user, talk, new_id(), account=True)
    data = cloud_port.CloudData(ctx)
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1},
                                         approval_ttl_ms=cloud_actions.TTL_MS)
    job = SimpleNamespace(engine=cloud["engine"], workspace_id=ws, user_id=user,
                          conversation_id=talk, turn_id=ctx.turn_id)
    made = Turn(job=job, data=data, runtime=runtime, bundle=cloud_ops.bundle(),
                events=Events(), plan_id=new_id(), auto_apply=auto)
    cloud_ops.seed(runtime.store, made.session, data)
    return made


def _plan(turn: Turn, steps: list[dict]) -> tuple[dict, str]:
    before = len(turn.data.ctx.proposed)
    result = asyncio.run(turn.runtime.execute({"steps": steps}, {
        "ctx": turn, "session": {"id": turn.session}, "allowWrites": True}))
    said = asyncio.run(cloud_actions.after_plan(turn, result, steps, before))
    return result, said


def _items(cloud, token: str = ALICE) -> list[tuple]:
    ws, _user = _who(cloud, token)
    with run.account(cloud["engine"], ws, write=False) as mixes:
        return mix._items(mixes)


def _env(cloud, token: str = ALICE, **extra: Any) -> run.Env:
    ws, user = _who(cloud, token)
    ctx = CloudCtx(cloud["engine"], ws, user, extra.pop("talk", None), None, account=True)
    return run.Env(engine=cloud["engine"], workspace_id=ws, user_id=user,
                   conversation_id=ctx.conversation_id, data=cloud_port.CloudData(ctx), **extra)


def _mix_events(cloud, token: str = ALICE) -> list[dict]:
    ws, _user = _who(cloud, token)
    with cloud["engine"].connect() as connection:
        return list(connection.execute(
            sa.select(outbox_events.c.payload).where(outbox_events.c.topic == "mix.current",
                                                     outbox_events.c.workspace_id == ws)
            .order_by(outbox_events.c.id)).scalars())


def _speaker(cloud, token: str = ALICE, at: int = 0) -> str:
    """A device of the person's playing the account mix, at song `at` (from 0)."""
    client = cloud["client"]
    made = client.post("/api/devices", headers=_auth(token),
                       json={"name": "Speaker", "kind": "laptop", "device_id": new_id()})
    assert made.status_code == 201, made.text
    device = made.json()["device"]["id"]
    took = client.post("/api/playback/take-over", headers=_auth(token), json={"device_id": device})
    assert took.status_code == 200, took.text
    ws, _user = _who(cloud, token)
    from selecta.playback.schema import playback_sessions

    with transaction(cloud["engine"], ws) as conn:
        conn.execute(playback_sessions.update().where(playback_sessions.c.workspace_id == ws)
                     .values(song_index=at))
    return device


# Lucy reads the mix that plays -------------------------------------------------------------------


def test_lucy_reads_the_account_mix_that_plays_not_the_recipes(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    current = _turn(lucy, talk).data.current_mix()
    assert current.mix_id == run.ACCOUNT and current.name == "Friday"
    assert [song.song_id for song in current.songs] == [a, b, c]
    assert current.revision == run.order_hash(f"{a},{b},{c}")
    ws, user = _who(lucy, ALICE)
    recipes = cloud_port.CloudData(CloudCtx(lucy["engine"], ws, user, talk, None))
    assert recipes.current_mix() is None  # no recipe: the browser's mixes, read as before


# Accept, replay, undo ----------------------------------------------------------------------------


def test_a_proposed_change_waits_on_a_card_and_accepting_it_keeps_the_seams(lucy):
    a, b, c, d, e, *_rest = lucy["ids"]
    _order(lucy, [a, b, c, d, e])
    seam = lucy["client"].post("/api/mix/2/seam", headers=_auth(ALICE),
                               json={"move": "auto", "bars": 8})
    assert seam.status_code == 200, seam.text
    talk = _talk(lucy)
    turn = _turn(lucy, talk)
    result, said = _plan(turn, [{"id": "cut", "op": "proposals.change",
                                 "input": {"remove": "$mix[5]", "summary": "Cut the last one."}}])
    assert result["steps"][0]["status"] == "ok", result["text"]
    assert "Nothing has happened until they click it" in said
    assert _mix(lucy) == [a, b, c, d, e]  # nothing changes before the click
    (card,) = _actions(lucy, talk)
    assert card["kind"] == "mix.apply" and card["status"] == "pending"
    assert card["preview"]["before"] == 5 and card["preview"]["after"] == 4
    assert card["preview"]["removed"] == 1 and card["preview"]["added"] == 0
    assert [one["id"] for one in card["options"]] == ["apply"]
    assert card["summary"] == "Cut the last one."
    assert [kind for kind, _payload in turn.events.seen] == ["action.proposed"]
    assert any(kind == "step.waiting" for kind, _payload in turn.cards)

    done = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "applied" and done.json()["undo"] == {"available": True}
    assert "4 songs" in done.json()["result"]["message"]
    assert _mix(lucy) == [a, b, c, d]
    kept = {song: seam for song, seam, _lock in _items(lucy)}
    assert '"bars": 8' in (kept[c] or "")  # the seam into c survived: its pair did
    assert _mix_events(lucy)[-1]["origin"] == "lucy"
    assert _mix_events(lucy)[-1]["keep_playing"] is True

    again = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert again.status_code == 200 and again.json()["status"] == "applied"
    other = _press(lucy, card["id"], "accept", idempotency_key="k2")
    assert other.status_code == 409 and other.json()["detail"]["code"] == "not_waiting"
    assert _mix(lucy) == [a, b, c, d]

    undone = _press(lucy, card["id"], "undo", idempotency_key="u1")
    assert undone.status_code == 200, undone.text
    assert undone.json()["status"] == "undone" and _mix(lucy) == [a, b, c, d, e]
    assert _mix_events(lucy)[-1]["origin"] == "undo"
    assert _press(lucy, card["id"], "undo", idempotency_key="u1").status_code == 200
    late = _press(lucy, card["id"], "undo", idempotency_key="u2")
    assert late.status_code == 409 and late.json()["detail"]["code"] == "not_waiting"
    assert _mix(lucy) == [a, b, c, d, e]


def test_a_change_made_against_a_mix_that_moved_on_is_refused_as_stale(lucy):
    a, b, c, d, e, *_rest = lucy["ids"]
    _order(lucy, [a, b, c, d])
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [{"id": "cut", "op": "proposals.change",
                               "input": {"remove": "$mix[4]"}}])
    (card,) = _actions(lucy, talk)
    _order(lucy, [a, b, c, d, e])  # another device changed the mix meanwhile
    refused = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "stale", "message": cloud_cards.STALE_WORDS}
    (after,) = _actions(lucy, talk)
    assert after["status"] == "stale" and after["error"] == cloud_cards.STALE_WORDS
    assert _mix(lucy) == [a, b, c, d, e]
    again = _press(lucy, card["id"], "accept", idempotency_key="k2")
    assert again.status_code == 409 and again.json()["detail"]["code"] == "stale"


def test_a_newer_action_replaces_an_older_one_and_not_now_runs_nothing(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    _result, said = _plan(_turn(lucy, talk), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 6"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    assert "waiting for the person" in said
    _plan(_turn(lucy, talk), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 7"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    older, newer = _actions(lucy, talk)
    assert older["status"] == "replaced" and newer["status"] == "pending"
    assert newer["title"] == "Play a song next: Artist 7 - Song 7"
    gone = _press(lucy, older["id"], "accept", idempotency_key="k0")
    assert gone.status_code == 409 and gone.json()["detail"]["code"] == "not_waiting"

    no = _press(lucy, newer["id"], "decline")
    assert no.status_code == 200 and no.json()["status"] == "declined"
    assert _press(lucy, newer["id"], "decline").json()["status"] == "declined"
    late = _press(lucy, newer["id"], "accept", idempotency_key="k1")
    assert late.status_code == 409 and late.json()["detail"]["code"] == "not_waiting"
    assert _mix(lucy) == [a, b, c]


def test_play_next_puts_the_song_after_the_one_playing_and_undo_takes_it_out(lucy):
    a, b, c, d, *_rest = lucy["ids"]
    six = lucy["ids"][5]
    _order(lucy, [a, b, c, d])
    _speaker(lucy, at=1)
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 6"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    (card,) = _actions(lucy, talk)
    assert card["preview"]["next_up"] == {"title": "Song 6", "artist": "Artist 6"}
    done = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert done.status_code == 200, done.text
    assert done.json()["result"]["next_up"] == {"title": "Song 6", "artist": "Artist 6"}
    assert _mix(lucy) == [a, b, six, c, d]
    assert _press(lucy, card["id"], "undo", idempotency_key="u1").json()["status"] == "undone"
    assert _mix(lucy) == [a, b, c, d]


def test_undo_is_refused_with_the_reason_once_the_mix_moved_on(lucy):
    a, b, c, d, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 4"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    (card,) = _actions(lucy, talk)
    assert _press(lucy, card["id"], "accept", idempotency_key="k1").status_code == 200
    assert _mix(lucy) == [d, a, b, c]  # nothing plays, so it goes first
    _order(lucy, [d, a, b])  # a later change from the editor
    refused = _press(lucy, card["id"], "undo", idempotency_key="u1")
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "stale", "message": cloud_cards.NOT_LATEST}
    (after,) = _actions(lucy, talk)
    assert after["status"] == "applied"
    assert after["undo"] == {"available": False, "reason": cloud_cards.NOT_LATEST}
    assert _mix(lucy) == [d, a, b]


def test_with_auto_apply_a_mix_change_arrives_applied_with_undo(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    result, said = _plan(_turn(lucy, talk, auto=True), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 6"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    assert result["steps"][1]["status"] == "ok", result["text"]
    assert "applied at once by the person's setting" in said
    (card,) = _actions(lucy, talk)
    assert card["status"] == "applied" and card["undo"] == {"available": True}
    assert _mix(lucy) == [lucy["ids"][5], a, b, c]
    # a later mix change ends the earlier one's Undo
    _plan(_turn(lucy, talk, auto=True), [
        {"id": "f", "op": "tracks.search", "input": {"text": "Artist 7"}},
        {"id": "next", "op": "mix.playNext", "input": {"song": "$f[1]"}}])
    first, second = _actions(lucy, talk)
    assert first["undo"] == {"available": False, "reason": cloud_cards.REPLACED_UNDO}
    assert second["undo"] == {"available": True}
    # skipping always asks, whatever the setting says
    _result, said = _plan(_turn(lucy, talk, auto=True), [
        {"id": "skip", "op": "mix.skipTo", "input": {"song": "$mix[2]"}}])
    assert _actions(lucy, talk)[-1]["status"] == "pending"


# Who may press it --------------------------------------------------------------------------------


def test_another_persons_action_answers_like_a_made_up_one(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [{"id": "cut", "op": "proposals.change",
                               "input": {"remove": "$mix[3]"}}])
    (card,) = _actions(lucy, talk)
    theirs = _press(lucy, card["id"], "accept", BOB, idempotency_key="k1")
    made_up = _press(lucy, new_id(), "accept", BOB, idempotency_key="k1")
    assert theirs.status_code == 404
    assert (theirs.status_code, theirs.json()) == (made_up.status_code, made_up.json())
    for what, body in (("decline", {}), ("undo", {"idempotency_key": "u"}),
                       ("done", {"outcome": "applied"})):
        assert _press(lucy, card["id"], what, BOB, **body).status_code == 404
    assert _actions(lucy, talk)[0]["status"] == "pending" and _mix(lucy) == [a, b, c]


def test_the_kind_permission_lucy_off_and_the_flag_each_refuse(lucy, monkeypatch):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [{"id": "cut", "op": "proposals.change",
                               "input": {"remove": "$mix[3]"}}])
    (card,) = _actions(lucy, talk)
    assert _read_only(lucy, talk) == {}
    monkeypatch.setitem(cloud_actions.PERMISSIONS, "mix.apply", "members.nothing")
    # the snapshot says so before any press, in the words a press would get
    assert _read_only(lucy, talk) == {"mix.apply": cloud_actions.NOT_ALLOWED_WORDS}
    refused = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "not_allowed"
    assert refused.json()["detail"]["message"] == cloud_actions.NOT_ALLOWED_WORDS
    monkeypatch.undo()
    off = lucy["client"].put("/api/lucy-cloud/settings", headers=_auth(ALICE),
                             json={"enabled": False})
    assert off.status_code == 200, off.text
    refused = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "lucy_off"
    lucy["client"].put("/api/lucy-cloud/settings", headers=_auth(ALICE), json={"enabled": True})
    flags.use(ON.replace("+lucy.actions", "-lucy.actions"))
    refused = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert refused.status_code == 403 and refused.json()["code"] == "flag_off"
    assert _actions(lucy, talk) == []  # the snapshot carries no cards with the flag off
    assert _read_only(lucy, talk) == {}
    assert _mix(lucy) == [a, b, c]


# Each action and its Undo ------------------------------------------------------------------------


def test_a_transition_move_and_a_lock_apply_and_undo(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    env = _env(lucy, base=f"{a},{b},{c}")
    moved = run.DO["mix.transition"](env, {"from": a, "into": b, "move": "auto"})
    assert "auto" in moved["message"]
    assert '"move": "auto"' in (_items(lucy)[1][1] or "")
    run.undo_mix(env, moved["undo"])
    assert _items(lucy)[1][1] is None
    locked = run.DO["mix.lock"](env, {"song": c, "position": 3, "locked": True})
    assert bool(_items(lucy)[2][2]) and "stays where it is" in locked["message"]
    again = run.DO["mix.lock"](env, {"song": c, "position": 3, "locked": True})
    assert again["undo"] is None and "already locked" in again["message"]
    run.undo_mix(env, locked["undo"])
    assert not bool(_items(lucy)[2][2])
    with pytest.raises(run.Refusal) as stale:
        run.DO["mix.lock"](_env(lucy, base=f"{a},{c}"), {"song": c, "position": 3,
                                                        "locked": True})
    assert stale.value.stale and stale.value.message == cloud_cards.STALE_WORDS


def test_never_play_and_favourites_mark_and_unmark_through_the_pages_own_code(lucy):
    a, b, *_rest = lucy["ids"]
    env = _env(lucy)
    never = run.DO["songs.neverPlay"](env, {"songs": [a, b], "never": True})
    assert never["message"] == "2 songs marked never play."
    ws, _user = _who(lucy, ALICE)
    from selecta.local_media.schema import local_songs
    from selecta.taste import favourites

    def marked() -> set[int]:
        with transaction(lucy["engine"], ws) as conn:
            return set(conn.execute(sa.select(local_songs.c.id).where(
                local_songs.c.workspace_id == ws, local_songs.c.never_play.is_(True))).scalars())

    assert marked() == {a, b}
    run.UNDO["songs.neverPlay"](env, never["undo"])
    assert marked() == set()
    shown_on = _env(lucy, base=json.dumps({str(a): True}))  # the card showed it marked; it is not
    with pytest.raises(run.Refusal) as stale:
        run.DO["songs.neverPlay"](shown_on, {"songs": [a], "never": False})
    assert stale.value.stale
    loved = run.DO["songs.favourite"](env, {"songs": [a], "favourite": True})
    with transaction(lucy["engine"], ws) as conn:
        assert favourites.is_favourite(conn, ws, a)
    assert run.DO["songs.favourite"](env, {"songs": [a]})["message"] == "Nothing needed changing."
    run.UNDO["songs.favourite"](env, loved["undo"])
    with transaction(lucy["engine"], ws) as conn:
        assert not favourites.is_favourite(conn, ws, a)


def test_a_draft_is_saved_and_its_undo_deletes_it(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    env = _env(lucy)
    saved = run.DO["mix.saveDraft"](env, {"songs": [b, c], "name": "Later"})
    assert saved["message"] == "Saved as the draft Later in My Mixes."
    names = lucy["client"].get("/api/drafts/names", headers=_auth(ALICE)).json()["drafts"]
    assert "Later" in [one["name"] for one in names]
    run.UNDO["mix.saveDraft"](env, saved["undo"])
    names = lucy["client"].get("/api/drafts/names", headers=_auth(ALICE)).json()["drafts"]
    assert "Later" not in [one["name"] for one in names]
    with pytest.raises(run.Refusal):
        run.UNDO["mix.saveDraft"](env, saved["undo"])
    assert _mix(lucy) == [a, b, c]


def test_a_new_mix_plays_after_this_song_and_undo_puts_the_old_one_back(lucy):
    a, b, c, d, e, f, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    _speaker(lucy, at=1)
    talk = _talk(lucy)
    ws, _user = _who(lucy, ALICE)
    from selecta.lucy import cloud_proposals

    with transaction(lucy["engine"], ws) as conn:
        made = cloud_proposals.add_revision(conn, ws, talk, None, mix_id=None,
                                            base_revision=None, name="Fresh",
                                            song_ids=[d, e, f], summary="")
    env = _env(lucy, talk=talk, option="after_this_song")
    played = run.DO["mix.playNew"](env, {"revision": made["id"]})
    assert _mix(lucy) == [b, d, e, f]  # the playing song first, so Fresh's first comes next
    assert played["next_up"] == {"title": "Song 4", "artist": "Artist 4"}
    names = [one["name"] for one in lucy["client"].get(
        "/api/drafts/names", headers=_auth(ALICE)).json()["drafts"]]
    assert "Friday" in names  # the old mix became a draft
    run.undo_mix(env, played["undo"])
    assert _mix(lucy) == [a, b, c]


def test_skip_to_queues_the_skip_on_the_playback_session_and_has_no_undo(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    env = _env(lucy, base=f"{a},{b},{c}")
    with pytest.raises(run.Refusal, match="Nothing is playing"):
        run.DO["mix.skipTo"](env, {"song": c, "position": 3})
    _speaker(lucy, at=0)
    skipped = run.DO["mix.skipTo"](env, {"song": c, "position": 3})
    assert skipped["undo"] is None and skipped["message"] == "Skipping to Artist 3 - Song 3."
    ws, _user = _who(lucy, ALICE)
    from selecta.playback import store as playback_store

    with transaction(lucy["engine"], ws) as conn:
        assert playback_store.load_session(conn, ws).song_index == 2
    with pytest.raises(run.Refusal) as stale:
        run.DO["mix.skipTo"](env, {"song": b, "position": 3})
    assert stale.value.stale


def test_steering_and_rating_refuse_in_words_when_they_cannot_be_done(lucy):
    a, b, c, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    with pytest.raises(run.Refusal, match="aren't measured"):
        run.DO["mix.steer"](_env(lucy), {"direction": "lift", "songs": 2})
    with pytest.raises(run.Refusal, match="hasn't been prepared yet"):
        run.DO["transitions.rate"](_env(lucy), {"from": a, "into": b, "rating": "good"})


# Save and play keeps the transitions -------------------------------------------------------------


def test_save_and_play_keeps_each_seam_whose_two_songs_still_meet(lucy):
    from selecta.engine_store import mix_import

    a, b, c, d, *_rest = lucy["ids"]
    _order(lucy, [a, b, c])
    seam = lucy["client"].post("/api/mix/1/seam", headers=_auth(ALICE),
                               json={"move": "auto", "bars": 4})
    assert seam.status_code == 200, seam.text
    ws, _user = _who(lucy, ALICE)
    with transaction(lucy["engine"], ws) as conn:
        mix_import.sync_committed_mix(conn, ws, new_id(), "Saved", [a, b, d], played=True)
    seams = {song: one for song, one, _lock in _items(lucy)}
    assert _mix(lucy) == [a, b, d]
    assert '"bars": 4' in (seams[b] or "") and seams[d] is None


def test_the_panes_save_and_play_of_an_account_proposal_changes_the_mix_that_plays(lucy):
    a, b, c, d, *_rest = lucy["ids"]
    _order(lucy, [a, b, c, d])
    talk = _talk(lucy)
    _plan(_turn(lucy, talk), [{"id": "cut", "op": "proposals.change",
                               "input": {"remove": "$mix[4]"}}])
    got = lucy["client"].get(f"/api/lucy-cloud/conversations/{talk}", headers=_auth(ALICE))
    current = got.json()["proposal"]["current"]
    assert current["snapshot"]["diff"]["counts"]["removed"] == 1
    approved = lucy["client"].post("/api/lucy-cloud/approvals", headers=_auth(ALICE), json={
        "revision": current["id"], "hash": current["hash"], "action": "draft_and_play"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["preflight"]["ok"] is True
    saved = lucy["client"].post("/api/lucy-cloud/commits", headers=_auth(ALICE), json={
        "token": approved.json()["token"], "idempotency_key": "save-1", "confirm_play": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["played"] is True and _mix(lucy) == [a, b, c]
    # the card for the same proposal is stale now: the mix it was made against moved on
    (card,) = _actions(lucy, talk)
    refused = _press(lucy, card["id"], "accept", idempotency_key="k1")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "stale"
