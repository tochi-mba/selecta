"""What Lucy can see is worked out from the data she is given (`cloud_cansee`, ADR-0490 task 6):
the prompt's paragraph and the settings page's list follow the bundle's collections, their
fields for the account, and the "Right now" block. Tempo and key are named only in a request
where the songs have them (flag `lucy.cloud_measured`), and energy with them; genre, style
family and year only where the tags have them (flag `lucy.cloud_tags`). Both are on by default.

Carol is on Free (`cloud_party`).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cloud_party import CAROL, auth
from test_lucy_cloud_ops import LIBRARY, cloud, run, songs, step, turn  # noqa: F401  (a fixture)

from selecta import flags
from selecta.lucy import cloud_cansee, cloud_facts, cloud_ops, cloud_port, cloud_prompt, cloud_world
from selecta.persistence import transaction

pytest_plugins = ("cloud_party",)

PLAN_PATH = "+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans"


def test_every_field_of_every_collection_has_words():
    """A field added to a collection with no words here fails; so does a new collection that
    is neither worded nor listed as product facts."""
    found = cloud_cansee.collections()
    assert set(found) == set(cloud_cansee.WORDS) | set(cloud_cansee.NOT_PERSONAL)
    assert set(cloud_cansee.WORDS[cloud_cansee.TRACKS]) == set(cloud_ops._TRACK_FIELDS)
    every = cloud_port.BASE_FIELDS + cloud_port.TAG_FIELDS + cloud_port.MEASURED_FIELDS
    assert set(every) == set(cloud_ops._TRACK_FIELDS)
    full = SimpleNamespace(data=SimpleNamespace(track_fields=lambda: every))
    for name in (cloud_cansee.MIX_SONGS, cloud_cansee.MIXES):
        assert {spec.name for spec in found[name].fields(full)} == set(cloud_cansee.WORDS[name])
    # a mix song has tempo, key and energy exactly when the catalogue's songs do
    assert {spec.name for spec in found[cloud_cansee.MIX_SONGS].fields(None)} == {
        "position", "title", "artist", "minutes"}


def test_a_new_field_cannot_be_sent_without_the_words_changing(monkeypatch):
    before = cloud_cansee.for_account()
    real = cloud_cansee.collections()

    def with_mood() -> dict:
        tracks = real[cloud_cansee.TRACKS]
        more = SimpleNamespace(
            name=tracks.name,
            fields=lambda ctx: [*tracks.fields(ctx), SimpleNamespace(name="mood")])
        return {**real, cloud_cansee.TRACKS: more}

    monkeypatch.setattr(cloud_cansee, "collections", with_mood)
    with pytest.raises(LookupError, match="mood"):
        cloud_cansee.for_account()
    worded = {**cloud_cansee.WORDS,
              cloud_cansee.TRACKS: {**cloud_cansee.WORDS[cloud_cansee.TRACKS], "mood": "mood"}}
    monkeypatch.setattr(cloud_cansee, "WORDS", worded)
    after = cloud_cansee.for_account()
    assert after.paragraph() != before.paragraph()
    assert after.data_classes() != before.data_classes()
    assert "mood" in after.paragraph().split(" You cannot see ")[0]
    assert "mood" not in after.unlabelled() and "mood" in before.unlabelled()

    def with_crates() -> dict:
        return {**real, "crates": SimpleNamespace(name="crates", fields=lambda ctx: [])}

    monkeypatch.setattr(cloud_cansee, "collections", with_crates)
    with pytest.raises(LookupError, match="crates"):
        cloud_cansee.for_account()


def test_the_words_say_tempo_and_key_only_when_the_fields_are_there():
    plain = cloud_cansee.for_account()
    can, cannot = plain.paragraph().split(" You cannot see ")
    assert "each song's title, artist, album, length" in can
    assert "tempo" not in can and "key" not in can
    assert cannot.startswith("tempo, key, energy, genre, year, mood, lyrics")
    assert "measured" not in {item["id"] for item in plain.data_classes()}
    kept = {item["id"]: item["label"] for item in plain.data_classes() if not item["sent"]}
    assert kept["unmeasured"] == "Your songs' tempo, key, energy, genre, year and mood"

    words = cloud_cansee.WORDS[cloud_cansee.TRACKS]
    energy = words["energy"]
    runway = f"{words['blendable']}, {words['intro_bars']} and {words['outro_bars']}"
    measured = cloud_cansee.for_account(measured=True)
    can, cannot = measured.paragraph().split(" You cannot see ")
    assert (f"tempo (BPM), musical key, {energy}, {runway} (tempo, key, energy, steady beat, "
            "intro and outro only where SelectaDJ measured") in can
    assert cannot.startswith("genre, year, mood, lyrics")
    sent = {item["id"]: item["label"] for item in measured.data_classes() if item["sent"]}
    assert sent["measured"] == (
        f"Your songs' tempo (BPM), musical key, {energy}, {runway}, where SelectaDJ measured them")
    assert "beatmatch" not in sent["catalogue"]
    kept = {item["id"]: item["label"] for item in measured.data_classes() if not item["sent"]}
    assert kept["unmeasured"] == "Your songs' genre, year and mood"

    tagged = cloud_cansee.for_account(measured=True, tags=True)
    can, cannot = tagged.paragraph().split(" You cannot see ")
    assert "genre (as tagged)" in can and "release year" in can and "style family" in can
    assert cannot.startswith("mood, lyrics")
    sent = {item["id"]: item["label"] for item in tagged.data_classes() if item["sent"]}
    assert "genre (as tagged)" in sent["catalogue"] and "release year" in sent["catalogue"]
    kept = {item["id"]: item["label"] for item in tagged.data_classes() if not item["sent"]}
    assert kept["unmeasured"] == "Your songs' mood"
    assert measured.provider_receives() == [
        item["label"] for item in measured.data_classes() if item["sent"]]
    # what is never sent in Cloud is on every list, as not sent
    for view in (plain, measured, tagged):
        never = {item["label"] for item in view.data_classes() if not item["sent"]}
        assert {"Lyrics", "File names and folders", "Audio", "Listening history"} <= never
        for word in cloud_cansee.NEVER:
            assert word in view.paragraph().split(" You cannot see ")[1]
        assert all(set(item) == {"id", "label", "sent"} for item in view.data_classes())


def test_devices_and_rooms_follow_the_account():
    facts = cloud_facts.defaults()
    assert facts.devices_on and facts.rooms_on
    from dataclasses import replace

    bare = cloud_cansee.for_account(replace(facts, devices_on=False, rooms_on=False))
    full = cloud_cansee.for_account(facts)
    assert "the names and kinds of their devices" in full.paragraph()
    assert "open room" in full.paragraph()
    assert "the names and kinds of their devices" not in bare.paragraph()
    assert "open room" not in bare.paragraph()
    sent = {item["id"]: item["sent"] for item in bare.data_classes()}
    assert (sent["devices"], sent["room"], sent["playing"]) == (False, False, True)
    assert all(item["sent"] for item in full.data_classes()
               if item["id"] in ("devices", "room", "playing"))


def test_the_right_now_parts_cover_everything_the_block_reads(cloud):  # noqa: F811
    cloud.register(CAROL, "Laptop")
    workspace = cloud.workspaces[CAROL]
    with transaction(cloud.engine, workspace) as conn:
        state = cloud_world.snapshot(conn, workspace, "user_carol", None)
        devices = cloud_world._devices(conn, workspace)
    covered = [key for part in cloud_cansee.NOW for key in part.keys]
    assert sorted(covered) == sorted(state), "a new part of the block needs words in NOW"
    assert len(covered) == len(set(covered))
    assert devices and set(devices[0]) == {*cloud_cansee.DEVICE_SENT, "id", "user"}
    words = cloud_world.words(state)
    assert devices[0]["id"] not in words  # ids never leave; names, kinds and counts do


def test_a_turns_own_data_decides_what_the_prompt_says(cloud):  # noqa: F811
    ids = songs(cloud, CAROL, LIBRARY)
    facts = cloud_facts.defaults()
    bare = turn(cloud, CAROL)
    told = cloud_prompt.plan_instructions(facts, cloud_cansee.for_turn(bare.data, facts))
    assert "You cannot see tempo, key, energy" in told
    assert "you can't see tempo, key or energy from here" in told
    assert "are measured for some songs" not in told

    measured = turn(cloud, CAROL, measured={ids[0]: {"bpm": 98.0, "key": "8A"}})
    seen = cloud_cansee.for_turn(measured.data, facts)
    assert seen.tracks == (*cloud_port.BASE_FIELDS, "bpm", "key")
    told = cloud_prompt.plan_instructions(facts, seen)
    assert "Tempo (BPM) and musical key are measured for some songs (bpm and key" in told
    assert "You cannot see energy, genre" in told
    assert "you can't see energy from here" in told
    assert '"Slow" or "upbeat" can only be your guess' not in told
    # measurements of songs this account does not have change nothing
    stray = turn(cloud, CAROL, measured={424_242: {"bpm": 120.0, "key": "1B"}})
    assert cloud_cansee.for_turn(stray.data, facts) == cloud_cansee.for_turn(bare.data, facts)


def test_a_steady_beat_and_the_runways_reach_lucy_only_where_measured(cloud):  # noqa: F811
    """Whether a song's beat is steady enough to beatmatch, and how many bars its intro and
    outro run, are fields only where analysis found them: a runway of 0 bars (no intro or
    outro section, or no sections at all) is never sent as if it were measured."""
    from selecta.lucy import cloud_measured

    ids = songs(cloud, CAROL, LIBRARY)
    facts = cloud_facts.defaults()
    unmeasured = {"blendable": None, "intro_bars": 0, "outro_bars": 0}
    none = turn(cloud, CAROL, measured={ids[0]: {"bpm": 98.0, **unmeasured}})
    assert cloud_cansee.for_turn(none.data, facts).tracks == (*cloud_port.BASE_FIELDS, "bpm")

    measured = {ids[0]: {"bpm": 98.0, "key": "8A", "blendable": True, "intro_bars": 16,
                         "outro_bars": 0},
                ids[1]: {"bpm": 124.0, "key": "9A", "blendable": False, "intro_bars": 0,
                         "outro_bars": 8}}
    one = turn(cloud, CAROL, measured=measured)
    seen = cloud_cansee.for_turn(one.data, facts)
    assert seen.tracks == (*cloud_port.BASE_FIELDS, "bpm", "key", "blendable", "intro_bars",
                           "outro_bars")
    by_id = {track.id: track for track in one.data.songs()}
    assert (by_id[ids[0]].blendable, by_id[ids[0]].intro_bars, by_id[ids[0]].outro_bars) == (
        True, 16, None)
    assert (by_id[ids[1]].blendable, by_id[ids[1]].intro_bars, by_id[ids[1]].outro_bars) == (
        False, None, 8)
    told = cloud_prompt.plan_instructions(facts, seen)
    assert "intro length in bars and outro length in bars (tempo, key, steady beat" in told
    result = run(one, [
        {"id": "all", "op": "tracks.search"},
        {"id": "steady", "op": "tracks.filter",
         "input": {"from": "$all", "filters": [{"field": "blendable", "value": True}]}},
        {"id": "shown", "op": "tracks.details",
         "input": {"from": "$all", "fields": ["blendable", "intro", "outro_bars"]}},
    ])
    assert result["ok"], result["text"]
    assert [track.title for track in step(result, "steady")["items"]] == ["Ye"]
    assert "Burna Boy - Ye - blendable: true; intro_bars: 16; outro_bars: not recorded" in (
        result["text"])

    # analysis's own facts: no sections at all gives runways of 0, which are not sent
    row = {"bpm": 120.0, "override_bpm": None, "camelot": "8A", "override_camelot": None,
           "energy": 0.5, "lufs": -9.0, "constant_tempo": True, "grid_confidence": 0.9,
           "key_confidence": 0.8, "sections": None}
    fact = cloud_measured.fact_of(row)
    assert (fact["intro_bars"], fact["outro_bars"]) == (0, 0)
    assert [cloud_port.measured_value(fact, name) for name in
            ("blendable", "intro_bars", "outro_bars")] == [True, None, None]
    sections = [{"label": "intro", "start_bar": 0, "end_bar": 16},
                {"label": "drop", "start_bar": 16, "end_bar": 80},
                {"label": "outro", "start_bar": 80, "end_bar": 96}]
    fact = cloud_measured.fact_of({**row, "sections": sections})
    assert [cloud_port.measured_value(fact, name) for name in
            ("intro_bars", "outro_bars")] == [16, 16]


def test_energy_is_a_rank_in_the_library_and_reaches_the_mix(cloud):  # noqa: F811
    """Energy has no fixed scale, so Lucy reads it as 1 (calmest) to 10 (most intense) within
    the person's own library; the current mix's songs carry it too."""
    ranks = cloud_port.energy_ranks({1: {"energy": 0.9}, 2: {"energy": 0.1}, 3: {"energy": 0.5},
                                     4: {"energy": None}, 5: {}})
    assert ranks == {2: 1, 3: 6, 1: cloud_port.ENERGY_STEPS}
    assert cloud_port.energy_ranks({7: {"energy": 0.3}}) == {7: 1}
    assert cloud_port.energy_ranks({}) == {}

    ids = songs(cloud, CAROL, LIBRARY)
    measured = {ids[0]: {"bpm": 98.0, "key": "8A", "energy": 0.2},
                ids[1]: {"bpm": 124.0, "key": "9A", "energy": 0.8}}
    facts = cloud_facts.defaults()
    one = turn(cloud, CAROL, measured=measured)
    seen = cloud_cansee.for_turn(one.data, facts)
    assert seen.tracks == (*cloud_port.BASE_FIELDS, "bpm", "key", "energy")
    by_id = {track.id: track for track in one.data.songs()}
    assert (by_id[ids[0]].energy, by_id[ids[1]].energy) == (1, cloud_port.ENERGY_STEPS)
    told = cloud_prompt.plan_instructions(facts, seen)
    assert "you can't see tempo, key or energy from here" not in told
    assert "you can't see energy from here" not in told
    assert "You cannot see genre" in told


def test_tags_give_genre_family_and_year_only_with_the_flag(cloud):  # noqa: F811
    from selecta.local_media.schema import local_songs

    ids = songs(cloud, CAROL, LIBRARY)
    workspace = cloud.workspaces[CAROL]
    with transaction(cloud.engine, workspace) as conn:
        conn.execute(local_songs.update().where(local_songs.c.id == ids[0])
                     .values(genre="Afrobeats", release_year=2019))
        conn.execute(local_songs.update().where(local_songs.c.id == ids[1])
                     .values(genre="Ambient"))
    facts = cloud_facts.defaults()
    plain = turn(cloud, CAROL)
    assert cloud_cansee.for_turn(plain.data, facts).tracks == cloud_port.BASE_FIELDS
    assert all(track.genre is None for track in plain.data.songs())

    tagged = turn(cloud, CAROL, tags=True)
    seen = cloud_cansee.for_turn(tagged.data, facts)
    assert seen.tracks == (*cloud_port.BASE_FIELDS, "genre", "family", "year")
    by_id = {track.id: track for track in tagged.data.songs()}
    assert (by_id[ids[0]].genre, by_id[ids[0]].family, by_id[ids[0]].year) == (
        "Afrobeats", "afro", 2019)
    # a genre outside every family keeps its tag and no family; no year tag, no year
    assert (by_id[ids[1]].genre, by_id[ids[1]].family, by_id[ids[1]].year) == (
        "Ambient", None, None)
    told = cloud_prompt.plan_instructions(facts, seen)
    assert "You cannot see tempo, key, energy, mood" in told


def test_measured_for_reads_nothing_while_the_flag_is_off(monkeypatch):
    def never(*_):
        raise AssertionError("nothing measured is read with the flag off")

    monkeypatch.setattr(cloud_port, "read_measured", never)
    flag = cloud_cansee.MEASURED_FLAG
    registered = flags.registry()[flag]
    assert registered.default is True and registered.cloud_surface_kind == "headless"
    assert cloud_cansee.PLANS_FLAG in registered.requires
    tags = flags.registry()[cloud_cansee.TAGS_FLAG]
    assert tags.default is True and cloud_cansee.PLANS_FLAG in tags.requires
    for off in ({}, {flag: False}, set(), lambda _id: False):
        assert cloud_cansee.measured_for(None, "ws", off) is None
    flags.use(f"-{flag}")
    try:
        assert cloud_cansee.measured_for(None, "ws") is None
    finally:
        flags.use(None)
    assert cloud_cansee.flag_on(lambda _id: {}["missing"], flag) is False

    asked = []

    def read(engine, workspace_id):
        asked.append((engine, workspace_id))
        return {7: {"bpm": 120.0, "key": "8A"}}

    monkeypatch.setattr(cloud_port, "read_measured", read)
    for on in ({flag: True}, {flag}, lambda flag_id: flag_id == flag):
        assert cloud_cansee.measured_for("engine", "ws", on) == {7: {"bpm": 120.0, "key": "8A"}}
    assert asked == [("engine", "ws")] * 3
    flags.use(f"{PLAN_PATH} +{flag}")
    try:
        assert cloud_cansee.measured_for("engine", "ws") == {7: {"bpm": 120.0, "key": "8A"}}
    finally:
        flags.use(None)
    # on by default (owner, 2026-12-01)
    assert cloud_cansee.measured_for("engine", "ws") == {7: {"bpm": 120.0, "key": "8A"}}


def lists(party, token: str) -> tuple[list, list, list]:
    status = party.client.get("/api/lucy-cloud/status", headers=auth(token))
    account = party.client.get("/api/account/lucy", headers=auth(token))
    memory = party.client.get("/api/lucy-cloud/memory", headers=auth(token))
    assert (status.status_code, account.status_code, memory.status_code) == (200, 200, 200)
    return (status.json()["privacy"]["data_classes"], account.json()["data_classes"],
            memory.json()["provider_receives"])


def test_the_settings_routes_return_the_generated_list_and_switch_with_the_flag(cloud):  # noqa: F811
    off = f"-{cloud_cansee.MEASURED_FLAG} -{cloud_cansee.TAGS_FLAG}"
    flags.use(off)
    try:
        status, account, memory = lists(cloud, CAROL)
    finally:
        flags.use(None)
    assert status == account
    by_id = {item["id"]: item for item in status}
    assert "measured" not in by_id and by_id["unmeasured"]["sent"] is False
    assert by_id["catalogue"]["label"].startswith("Your songs: title, artist, album, length")
    assert memory == [item["label"] for item in status if item["sent"]]
    assert set(by_id["catalogue"]) == {"id", "label", "sent"}

    # the flag alone is not enough: tempo and key travel only on the plan path
    flags.use(f"-lucy.cloud_plans +{cloud_cansee.MEASURED_FLAG} +{cloud_cansee.TAGS_FLAG}")
    try:
        status, _account, _memory = lists(cloud, CAROL)
    finally:
        flags.use(None)
    assert "measured" not in {item["id"] for item in status}
    flags.use(f"{PLAN_PATH} +{cloud_cansee.MEASURED_FLAG} +{cloud_cansee.TAGS_FLAG}")
    try:
        status, account, memory = lists(cloud, CAROL)
        saved = cloud.client.put("/api/lucy-cloud/settings", headers=auth(CAROL), json={})
    finally:
        flags.use(None)
    assert status == account == saved.json()["privacy"]["data_classes"]
    by_id = {item["id"]: item for item in status}
    assert by_id["measured"]["sent"] is True
    assert by_id["measured"]["label"] in memory
    assert "tempo" not in by_id["unmeasured"]["label"]
    assert "genre (as tagged)" in by_id["catalogue"]["label"]
    assert "genre" not in by_id["unmeasured"]["label"]


def test_the_house_rules_are_listed_as_sent_exactly_while_lucy_keeps_them(cloud):  # noqa: F811
    """What Lucy remembers in Cloud is the house rules kept on its card; every plan-path turn
    carries them while `learning.lucy_memory` is on (`cloud_seeds.house_rules`), so the list
    of what the AI provider is sent says so then, and only then (T-20261129-457a)."""
    assert all(item["id"] != "memory" for item in cloud_cansee.for_account().data_classes())
    kept = cloud_cansee.for_account(memory=True).data_classes()
    assert {"id": "memory", "sent": True, "label": cloud_cansee._MEMORY} in kept
    assert "What Lucy remembers" in cloud_cansee.STATIC_TEXT

    flags.use(f"{PLAN_PATH} +{cloud_cansee.MEMORY_FLAG}")
    try:
        status, account, memory = lists(cloud, CAROL)
    finally:
        flags.use(None)
    assert status == account
    assert {item["id"]: item["sent"] for item in status}["memory"] is True
    assert cloud_cansee._MEMORY in memory
    for off in (f"{PLAN_PATH} -{cloud_cansee.MEMORY_FLAG}",
                f"-lucy.cloud_plans +{cloud_cansee.MEMORY_FLAG}"):
        flags.use(off)
        try:
            status, _account, memory = lists(cloud, CAROL)
        finally:
            flags.use(None)
        assert "memory" not in {item["id"] for item in status}, off
        assert cloud_cansee._MEMORY not in memory
