"""Cloud Lucy's WeftAI bundle (`cloud_ops`) over its data port (`cloud_port`).

Plans are written by hand, so no model is called. Each turn gets its own runtime, result store
and `CloudData`, the way a turn loop makes them. Carol is on Free, Alice on Premium
(`cloud_party`).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest
import sqlalchemy as sa
from cloud_party import ALICE, CAROL, auth

from selecta import flags
from selecta.lucy import cloud_ops, cloud_port
from selecta.lucy.cloud_schema import lucy_cloud_proposals
from selecta.lucy.cloud_tools import CloudCtx
from selecta.persistence import transaction

pytest_plugins = ("cloud_party",)


@dataclass
class Turn:
    """What the core asks of a turn (`selecta.lucy.core.port.TurnCtx`)."""

    data: cloud_port.CloudData
    bundle: Any
    steps_run: int = 0
    finished_steps: set = field(default_factory=set)
    attempt: int = 1
    events: list = field(default_factory=list)
    runtime: Any = None
    session: str = "s"

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        self.events.append((type, payload, step))


@pytest.fixture
def cloud(party):
    flags.use("+cloud.local_media +lucy.cloud_conversation")
    yield party
    flags.use(None)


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


def turn(party, token: str, *, measured: dict | None = None, session: str = "s",
         tags: bool = False) -> Turn:
    """A new turn: its own conversation, context, data port, runtime and store."""
    made = party.client.post("/api/lucy-cloud/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    ctx = CloudCtx(party.engine, party.workspaces[token], "u", made.json()["id"], None)
    data = cloud_port.CloudData(ctx, measured={} if measured is None else measured, tags=tags)
    bundle = cloud_ops.bundle()
    runtime = bundle.runtime(limits={"maxParallel": 1})
    cloud_ops.seed(runtime.store, session, data)
    return Turn(data=data, bundle=bundle, runtime=runtime, session=session)


def run(one: Turn, steps: list[dict], *, proposals_on: bool = True) -> dict:
    include, _variant = cloud_ops.include_for(proposals_on=proposals_on)
    return asyncio.run(one.runtime.execute(
        {"steps": steps},
        {"ctx": one, "session": {"id": one.session}, "include": include,
         "allowWrites": proposals_on}))


def revisions(party, token: str) -> list[Any]:
    with transaction(party.engine, party.workspaces[token]) as conn:
        return conn.execute(
            sa.select(lucy_cloud_proposals)
            .where(lucy_cloud_proposals.c.workspace_id == party.workspaces[token])
            .order_by(lucy_cloud_proposals.c.number)
        ).all()


def step(result: dict, name: str) -> dict:
    return next(s for s in result["steps"] if s["id"] == name)


LIBRARY = [("Ye", "Burna Boy"), ("Last Last", "Burna Boy"), ("Anybody", "Burna Boy"),
           ("Essence", "Wizkid"), ("Rain", "Someone")]


def test_search_narrow_and_propose_run_as_one_plan(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
        {"id": "two", "op": "tracks.pick", "input": {"from": "$found", "ordinals": [1, 2]}},
        {"id": "p", "op": "proposals.new",
         "input": {"from": "$two", "name": "Afro night", "summary": "Two by Burna Boy."}},
    ])
    assert result["ok"], result["text"]
    assert step(result, "found")["count"] == 3
    assert step(result, "p")["data"] == {"songs": 2, "minutes": 8, "kind": "new mix"}
    assert "Burna Boy - Anybody" in result["text"] and "Nothing is saved" in result["text"]
    [stored] = revisions(cloud, CAROL)
    picked = [t.id for t in step(result, "two")["items"]]
    assert list(stored.song_ids) == picked and set(picked) <= set(ids[:3])
    assert stored.name == "Afro night" and stored.mix_id is None
    assert one.data.ctx.proposed == [stored.id]
    # the runtime's own hooks reported each step, with this bundle's card words
    started = [(payload["title"], payload["family"]) for kind, payload, _ in one.events
               if kind == "step.started"]
    assert started == [("Searching your library", "search"), ("Picking songs", "search"),
                       ("Proposing a new mix", "planning")]
    assert one.finished_steps == {"found", "two", "p"}


def test_search_needs_every_word_folds_accents_and_joins_queries(cloud):
    songs(cloud, CAROL, [("Halo", "Beyoncé"), ("Black Skinhead", "Kanye West"),
                         ("Coffee", "Miguel"), ("Essence", "Wizkid")])
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "b", "op": "tracks.search", "input": {"text": "beyonce"}},
        {"id": "absent", "op": "tracks.search", "input": {"text": "Black Coffee"}},
        {"id": "both", "op": "tracks.search", "input": {"queries": ["Wizkid", "Miguel", "Zzz"]}},
        {"id": "all", "op": "tracks.search"},
        {"id": "n", "op": "tracks.countBy", "input": {"from": "$all", "field": "artist"}},
    ])
    assert result["ok"], result["text"]
    assert [t.title for t in step(result, "b")["items"]] == ["Halo"]
    # an artist who is not there is an empty result, never songs that share one word
    assert step(result, "absent")["count"] == 0
    assert "black: 1, coffee: 1" in step(result, "absent")["notices"][0]
    assert [t.title for t in step(result, "both")["items"]] == ["Essence", "Coffee"]
    assert step(result, "both")["notices"] == ("Nothing in this library matches 'Zzz'.",)
    assert step(result, "all")["count"] == 4
    assert {g.key: g.count for g in step(result, "n")["data"]}["Wizkid"] == 1
    refused = run(turn(cloud, CAROL), [
        {"id": "x", "op": "tracks.search", "input": {"text": "some songs"}}])
    assert not refused["ok"] and "Give a title, an artist or an album" in refused["text"]


def test_the_current_mix_is_there_as_mix_with_no_step(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    a_mix(cloud, CAROL, ids[:3])
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "second", "op": "mixSongs.pick", "input": {"from": "$mix", "ordinals": [2]}},
        {"id": "new", "op": "tracks.search", "input": {"text": "Essence"}},
        {"id": "p", "op": "proposals.change",
         "input": {"remove": "$mix[2]", "add": "$new", "position": 2, "summary": "Swap"}},
        {"id": "m", "op": "proposals.change", "input": {"move": {"from": "$mix[3]", "to": 1}}},
    ])
    assert result["ok"], result["text"]
    assert [s.song_id for s in step(result, "second")["items"]] == [ids[1]]
    assert "Burna Boy - Last Last (position 2)" in result["text"]
    assert step(result, "p")["data"] == {"songs": 3, "minutes": 12,
                                         "kind": "change to the current mix"}
    swapped, moved = revisions(cloud, CAROL)
    assert list(swapped.song_ids) == [ids[0], ids[3], ids[2]]
    assert list(moved.song_ids) == [ids[2], ids[0], ids[1]]
    assert swapped.mix_id is not None and swapped.base_revision


def test_no_mix_is_an_honest_empty_result(cloud):
    songs(cloud, CAROL, LIBRARY)
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "now", "op": "mix.current"},
        {"id": "n", "op": "mixSongs.count", "input": {"from": "$mix"}},
        {"id": "saved", "op": "mixes.list"},
    ])
    assert result["ok"], result["text"]
    assert step(result, "now")["count"] == 0 and step(result, "n")["data"] == 0
    assert step(result, "now")["notices"] == (cloud_ops.NO_MIX,)
    changed = run(one, [{"id": "f", "op": "tracks.search", "input": {"text": "Ye"}},
                        {"id": "c", "op": "proposals.change", "input": {"add": "$f"}}])
    assert "There is no current mix to change" in step(changed, "c")["error"]
    nothing = run(one, [{"id": "c", "op": "proposals.change", "input": {"summary": "x"}}])
    assert not nothing["ok"] and "Say what to change" in nothing["text"]
    assert revisions(cloud, CAROL) == []


def test_too_few_songs_is_refused_in_one_sentence_and_nothing_is_written(cloud):
    songs(cloud, CAROL, LIBRARY)
    one = turn(cloud, CAROL)
    empty = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Asake"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found", "name": "Asake"}},
    ])
    assert not empty["ok"]
    assert step(empty, "p")["error"] == ("A mix needs at least two songs and this one would "
                                         "have none, so nothing was proposed.")
    single = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Wizkid"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found", "name": "Wizkid"}},
    ])
    assert step(single, "p")["error"] == ("A mix needs at least two songs and this one would "
                                          "have only one, so nothing was proposed.")
    assert revisions(cloud, CAROL) == [] and one.data.ctx.proposed == []
    # a failed step's final card is the host's to emit, once the plan returns (core.cards)
    assert "p" not in one.finished_steps and "found" in one.finished_steps


def test_never_play_songs_are_named_and_songs_no_longer_there_are_refused(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    never = cloud.client.post(
        "/api/local-media/songs/never", headers=auth(CAROL),
        json={"never": True, "entries": [{"id": ids[0], "expected": False}]})
    assert never.status_code == 200, never.text
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found", "name": "Burna"}},
        {"id": "ok", "op": "tracks.filter",
         "input": {"from": "$found", "filters": [{"field": "never_play", "value": False}]}},
        {"id": "q", "op": "proposals.new", "input": {"from": "$ok", "name": "Burna"}},
    ])
    # as today: allowed (the person may have named it), and said so Lucy can say it
    assert step(result, "p")["status"] == "ok"
    assert step(result, "p")["notices"][0].startswith(
        "Marked never play and included: Burna Boy - Ye.")
    assert step(result, "q")["status"] == "ok" and len(revisions(cloud, CAROL)) == 2
    assert step(result, "q")["notices"] == (cloud_ops.SHOWN,)
    # a song deleted after the turn read it
    gone = cloud_port.Track(id=999_999, title="Ghost", artist="Nobody")
    kept = one.data.songs()[-1]
    with pytest.raises(cloud_port.Refused, match="Not in this library any more: Nobody - Ghost"):
        one.data.propose_new([kept, gone], name="x")
    assert len(revisions(cloud, CAROL)) == 2


def test_the_same_proposal_twice_in_a_turn_writes_one_revision(cloud):
    songs(cloud, CAROL, LIBRARY)
    one = turn(cloud, CAROL)
    plan = [
        {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found", "name": "Burna"}},
    ]
    first = run(one, plan)
    # the turn starts again on another model: a new runtime and store, the same data port
    one.runtime = one.bundle.runtime(limits={"maxParallel": 1})
    again = run(one, plan)
    assert first["ok"] and again["ok"]
    assert step(again, "p")["data"] == step(first, "p")["data"]
    assert len(revisions(cloud, CAROL)) == 1 and len(one.data.ctx.proposed) == 1
    other = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found[2,1]", "name": "Burna"}},
    ])
    assert other["ok"] and len(revisions(cloud, CAROL)) == 2  # another order is another mix


def test_with_proposals_off_the_proposal_operations_are_not_there(cloud):
    songs(cloud, CAROL, LIBRARY)
    bundle = cloud_ops.bundle()
    include, variant = cloud_ops.include_for(proposals_on=False)
    text = bundle.bound(include=include, variant=variant, allow_writes=False)
    assert "proposals." not in text.description and "proposals." not in str(text.schema)
    assert "tracks.search" in text.description
    every, name = cloud_ops.include_for(proposals_on=True)
    on = bundle.bound(include=every, variant=name)
    assert "proposals.new" in on.description and on.hash != text.hash
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
        {"id": "p", "op": "proposals.new", "input": {"from": "$found", "name": "Burna"}},
    ], proposals_on=False)
    assert not result["ok"] and "Unknown operation 'proposals.new'" in result["text"]
    assert revisions(cloud, CAROL) == []


def test_a_wrong_field_name_says_which_fields_there_are(cloud):
    songs(cloud, CAROL, LIBRARY)
    result = run(turn(cloud, CAROL), [
        {"id": "all", "op": "tracks.search"},
        {"id": "g", "op": "tracks.filter",
         "input": {"from": "$all", "filters": [{"field": "genre", "value": "afrobeats"}]}},
    ])
    assert step(result, "g")["error"] == (
        "Unknown field 'genre' on tracks. Available fields: title, artist, album, minutes, "
        "never_play, where.")


def test_tempo_and_key_are_fields_only_for_an_account_that_measured_them(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    bare = turn(cloud, CAROL)
    assert bare.data.track_fields() == cloud_port.BASE_FIELDS
    assert [f.name for f in cloud_ops.Tracks.fields(bare)] == list(cloud_port.BASE_FIELDS)
    # nothing measured is read unless the caller passes it in
    ctx = CloudCtx(cloud.engine, cloud.workspaces[CAROL], "u", "c", None)
    assert cloud_port.CloudData(ctx).track_fields() == cloud_port.BASE_FIELDS
    assert cloud_port.read_measured(cloud.engine, cloud.workspaces[CAROL]) == {}
    measured = turn(cloud, CAROL, measured={ids[0]: {"bpm": 98.04, "key": "8A"},
                                            424_242: {"bpm": 120.0, "key": "1B"}})
    assert measured.data.track_fields() == (*cloud_port.BASE_FIELDS, "bpm", "key")
    result = run(measured, [
        {"id": "all", "op": "tracks.search"},
        {"id": "slow", "op": "tracks.filter",
         "input": {"from": "$all", "filters": [{"field": "bpm", "op": "lt", "value": 100}]}},
        {"id": "shown", "op": "tracks.details", "input": {"from": "$all", "fields": ["key"]}},
    ])
    assert result["ok"], result["text"]
    assert [(t.title, t.bpm, t.key) for t in step(result, "slow")["items"]] == [("Ye", 98.0, "8A")]
    assert "Burna Boy - Last Last - key: not recorded" in result["text"]  # unknown, not a guess


def test_two_workspaces_never_see_each_others_songs(cloud):
    mine = songs(cloud, CAROL, [("Ye", "Burna Boy"), ("Essence", "Wizkid")])
    theirs = songs(cloud, ALICE, [("Halo", "Beyonce"), ("Ye", "Other Artist")])
    carol, alice = turn(cloud, CAROL), turn(cloud, ALICE)
    assert carol.runtime is not alice.runtime and carol.runtime.store is not alice.runtime.store
    plan = [{"id": "all", "op": "tracks.search"},
            {"id": "ye", "op": "tracks.search", "input": {"text": "Ye"}}]
    seen_c, seen_a = run(carol, plan), run(alice, plan)
    assert {t.id for t in step(seen_c, "all")["items"]} == set(mine)
    assert {t.id for t in step(seen_a, "all")["items"]} == set(theirs)
    assert [t.artist for t in step(seen_a, "ye")["items"]] == ["Other Artist"]
    # one person's result is not another's to reference
    stray = run(alice, [{"id": "n", "op": "tracks.count", "input": {"from": "$all"}}])
    assert stray["ok"] and step(stray, "n")["data"] == 2
    with pytest.raises(cloud_port.Refused, match="Not in this library any more"):
        alice.data.propose_new(step(seen_c, "all")["items"], name="Not mine")
    assert revisions(cloud, ALICE) == []


def test_the_tool_text_is_the_same_every_time(cloud):
    bundle = cloud_ops.bundle()
    assert cloud_ops.bundle() is bundle
    include, variant = cloud_ops.include_for(proposals_on=True)
    one = bundle.bound(include=include, variant=variant)
    two = cloud_ops._build().bound(include=include, variant=variant)
    assert one.hash == two.hash and one.description == two.description
    assert chr(8212) not in "".join(op.description for op in bundle.operations)
    # the standard examples name fields these collections really have
    assert '"field":"artist"' in one.description and "Aurora" not in one.description
    for dialect in ("loose", "anthropic"):
        assert bundle.bound(include=include, variant=variant, dialect=dialect).schema


def test_where_says_cloud_device_or_nothing(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    device = cloud.register(CAROL)["device"]["id"]
    reported = cloud.client.post(
        "/api/local-media/availability", headers=auth(CAROL),
        json={"device_id": device, "present": [ids[0]]})
    assert reported.status_code == 200, reported.text
    one = turn(cloud, CAROL)
    result = run(one, [{"id": "all", "op": "tracks.search"},
                       {"id": "by", "op": "tracks.countBy", "input": {"from": "$all",
                                                                       "field": "where"}}])
    places = {t.id: t.where for t in step(result, "all")["items"]}
    assert places[ids[0]] == "device" and all(places[i] is None for i in ids[1:])
    assert {g.key: g.count for g in step(result, "by")["data"]} == {"not recorded": 4,
                                                                    "device": 1}


def test_the_order_of_a_change_follows_todays_rules():
    order, did = cloud_port.changed_order([1, 2, 3, 4], add=[9, 2, 8], position=2, remove=[3, 7],
                                          move=[4], to=1)
    assert order == [4, 1, 9, 8, 2]
    assert did == {"added": [9, 8], "already": 1, "absent": [7], "removing": 2, "moved": 1}
    assert cloud_port.changed_order([1, 2], add=[5])[0] == [1, 2, 5]
    assert cloud_port.changed_order([1, 2, 3], move=[1, 2], to=9)[0] == [3, 1, 2]


def test_a_block_goes_right_after_a_song_even_when_songs_before_it_go():
    assert cloud_port.changed_order([1, 2, 3, 4], add=[9, 8], after_song=2)[0] == [1, 2, 9, 8, 3, 4]
    # the incident: position 2 puts the block in front of song 2, after_song 2 after it
    assert cloud_port.changed_order([1, 2, 3], add=[9], position=2)[0] == [1, 9, 2, 3]
    removed = cloud_port.changed_order([1, 2, 3, 4], add=[9], remove=[1], after_song=3)
    assert removed[0] == [2, 3, 9, 4]
    # the song itself removed: the block goes where it was
    assert cloud_port.changed_order([1, 2, 3], add=[9], remove=[2], after_song=2)[0] == [1, 9, 3]


def _playing(index: int, song: int) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(playing_song_id=song, playing_index=index)


def test_after_playing_adds_after_the_song_playing_now_and_a_position_in_front_of_it_is_said(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    a_mix(cloud, CAROL, ids[:3])
    one = turn(cloud, CAROL)
    one.data.page = _playing(1, ids[1])  # nothing on the session: the page's word, checked
    result = run(one, [
        {"id": "new", "op": "tracks.search", "input": {"queries": ["Essence", "Rain"]}},
        {"id": "p", "op": "proposals.change", "input": {"add": "$new", "after_playing": True}},
    ])
    assert result["ok"], result["text"]
    assert list(revisions(cloud, CAROL)[-1].song_ids) == [ids[0], ids[1], ids[3], ids[4], ids[2]]
    notices = step(result, "p")["notices"]
    assert not any("in front of the song playing now" in str(n) for n in notices)

    early = run(turn_with(cloud, one), [
        {"id": "new", "op": "tracks.search", "input": {"queries": ["Essence", "Rain"]}},
        {"id": "p", "op": "proposals.change", "input": {"add": "$new", "position": 2}},
    ])
    said = [str(n) for n in step(early, "p")["notices"]]
    assert any(n.startswith("2 of the added songs go in front of the song playing now (song 2, "
                            "Burna Boy - Last Last)") and "after_playing: true" in n for n in said)


def turn_with(party, before: Turn) -> Turn:
    """A fresh turn that sees the same song playing as `before`."""
    again = turn(party, CAROL)
    again.data.page = before.data.page
    return again


def test_after_playing_with_nothing_playing_is_refused_in_plain_words(cloud):
    ids = songs(cloud, CAROL, LIBRARY)
    a_mix(cloud, CAROL, ids[:3])
    one = turn(cloud, CAROL)
    result = run(one, [
        {"id": "new", "op": "tracks.search", "input": {"text": "Essence"}},
        {"id": "p", "op": "proposals.change", "input": {"add": "$new", "after_playing": True}},
    ])
    assert "Nothing is playing, so there is no song to add after" in step(result, "p")["error"]
    both = run(one, [{"id": "new", "op": "tracks.search", "input": {"text": "Rain"}},
                     {"id": "p", "op": "proposals.change",
                      "input": {"add": "$new", "after_playing": True, "position": 2}}])
    assert not both["ok"] and "after_playing or position, not both" in both["text"]


def test_genre_tags_are_searched_and_dnb_reads_as_drum_and_bass(cloud):
    made = cloud.client.post("/api/local-media/songs", headers=auth(CAROL), json={"songs": [
        {"content_sha256": "a" * 64, "title": "Roller", "artist": "Calibre",
         "genre": "Drum & Bass"},
        {"content_sha256": "b" * 64, "title": "Beautiful Places", "artist": "Tiesto"},
    ]})
    assert made.status_code == 200, made.text
    one = turn(cloud, CAROL, tags=True)
    for asked in ("dnb", "drum and bass", "D&B"):
        found = run(one, [{"id": "f", "op": "tracks.search", "input": {"text": asked}}])
        assert [t.title for t in step(found, "f")["items"]] == ["Roller"], asked
    assert one.data.library()["genre_known"] == 1
    plain = turn(cloud, CAROL)
    nothing = run(plain, [{"id": "f", "op": "tracks.search", "input": {"text": "dnb"}}])
    assert step(nothing, "f")["count"] == 0  # with tags off the genre is never read


def test_transition_ops_mixable_sequence_preview_and_auto_order_proposal(cloud):
    ids = songs(cloud, CAROL, [
        ("Warmup", "DJ One"),
        ("Peak Bang", "DJ Two"),
        ("Groove Two", "DJ Three"),
        ("Mid Bridge", "DJ Four"),
    ])
    measured = {
        ids[0]: {
            "bpm": 100.0, "key": "8A", "energy": 0.45, "grid_confidence": 0.92, "blendable": True,
        },
        ids[1]: {
            "bpm": 128.0, "key": "2A", "energy": 0.92, "grid_confidence": 0.90, "blendable": True,
        },
        ids[2]: {
            "bpm": 102.0, "key": "9A", "energy": 0.55, "grid_confidence": 0.90, "blendable": True,
        },
        ids[3]: {
            "bpm": 115.0, "key": "10A", "energy": 0.72, "grid_confidence": 0.90, "blendable": True,
        },
    }
    one = turn(cloud, CAROL, measured=measured)
    result = run(one, [
        {"id": "all", "op": "tracks.search"},
        {"id": "matches", "op": "tracks.mixableWith",
         "input": {"song": "$all[1]", "mode": "seamless", "limit": 3}},
        {"id": "ordered", "op": "mix.sequence",
         "input": {"from": "$all", "arc": "build", "feel": "balanced"}},
        {"id": "preview", "op": "seams.preview", "input": {"from": "$ordered"}},
        {"id": "prop", "op": "proposals.new",
         "input": {"from": "$all", "name": "Smooth Build", "auto_order": True, "arc": "build"}},
    ])
    assert result["ok"], result["text"]
    # Closest seamless match to Warmup (100 BPM / 8A) must be Groove Two (102 BPM / 9A)
    match_titles = [t.title for t in step(result, "matches")["items"]]
    assert match_titles[0] == "Groove Two"
    # Sequenced order must beat naive alternating order
    seq_ids = [t.id for t in step(result, "ordered")["items"]]
    assert set(seq_ids) == set(ids)
    preview_data = step(result, "preview")["data"]
    assert preview_data["seam_count"] == 3
    assert preview_data["flow_score"] >= 60
    # Proposal auto_order stored the optimized order
    [stored] = revisions(cloud, CAROL)
    assert list(stored.song_ids) == seq_ids

