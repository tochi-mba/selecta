"""What Lucy can see is worked out from the data she is given (`cloud_cansee`, ADR-0490 task 6):
the prompt's paragraph and the settings page's list follow the bundle's collections, their
fields for the account, and the "Right now" block. Tempo and key are named only in a request
where the songs have them (flag `lucy.cloud_measured`).

Carol is on Free (`cloud_party`).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cloud_party import CAROL, auth
from test_lucy_cloud_ops import LIBRARY, cloud, songs, turn  # noqa: F401  (cloud is a fixture)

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
    assert set(cloud_port.BASE_FIELDS + cloud_port.MEASURED_FIELDS) == set(cloud_ops._TRACK_FIELDS)
    for name in (cloud_cansee.MIX_SONGS, cloud_cansee.MIXES):
        assert {spec.name for spec in found[name].fields(None)} == set(cloud_cansee.WORDS[name])


def test_a_new_field_cannot_be_sent_without_the_words_changing(monkeypatch):
    before = cloud_cansee.for_account()
    real = cloud_cansee.collections()

    def with_genre() -> dict:
        tracks = real[cloud_cansee.TRACKS]
        more = SimpleNamespace(
            name=tracks.name,
            fields=lambda ctx: [*tracks.fields(ctx), SimpleNamespace(name="genre")])
        return {**real, cloud_cansee.TRACKS: more}

    monkeypatch.setattr(cloud_cansee, "collections", with_genre)
    with pytest.raises(LookupError, match="genre"):
        cloud_cansee.for_account()
    worded = {**cloud_cansee.WORDS,
              cloud_cansee.TRACKS: {**cloud_cansee.WORDS[cloud_cansee.TRACKS], "genre": "genre"}}
    monkeypatch.setattr(cloud_cansee, "WORDS", worded)
    after = cloud_cansee.for_account()
    assert after.paragraph() != before.paragraph()
    assert after.data_classes() != before.data_classes()
    assert "genre" in after.paragraph().split(" You cannot see ")[0]
    assert "genre" not in after.unlabelled() and "genre" in before.unlabelled()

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

    measured = cloud_cansee.for_account(measured=True)
    can, cannot = measured.paragraph().split(" You cannot see ")
    assert "tempo (BPM) and musical key (tempo and key only where SelectaDJ measured" in can
    assert cannot.startswith("energy, genre, year, mood, lyrics")
    sent = {item["id"]: item["label"] for item in measured.data_classes() if item["sent"]}
    assert sent["measured"] == (
        "Your songs' tempo (BPM) and musical key, where SelectaDJ measured them")
    kept = {item["id"]: item["label"] for item in measured.data_classes() if not item["sent"]}
    assert kept["unmeasured"] == "Your songs' energy, genre, year and mood"
    assert measured.provider_receives() == [
        item["label"] for item in measured.data_classes() if item["sent"]]
    # what is never sent in Cloud is on every list, as not sent
    for view in (plain, measured):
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


def test_measured_for_reads_nothing_while_the_flag_is_off(monkeypatch):
    def never(*_):
        raise AssertionError("nothing measured is read with the flag off")

    monkeypatch.setattr(cloud_port, "read_measured", never)
    flag = cloud_cansee.MEASURED_FLAG
    registered = flags.registry()[flag]
    assert registered.default is False and registered.cloud_surface_kind == "headless"
    assert cloud_cansee.PLANS_FLAG in registered.requires
    for off in (None, {}, {flag: False}, set(), lambda _id: False):
        assert cloud_cansee.measured_for(None, "ws", off) is None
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
    assert cloud_cansee.measured_for("engine", "ws") is None


def lists(party, token: str) -> tuple[list, list, list]:
    status = party.client.get("/api/lucy-cloud/status", headers=auth(token))
    account = party.client.get("/api/account/lucy", headers=auth(token))
    memory = party.client.get("/api/lucy-cloud/memory", headers=auth(token))
    assert (status.status_code, account.status_code, memory.status_code) == (200, 200, 200)
    return (status.json()["privacy"]["data_classes"], account.json()["data_classes"],
            memory.json()["provider_receives"])


def test_the_settings_routes_return_the_generated_list_and_switch_with_the_flag(cloud):  # noqa: F811
    status, account, memory = lists(cloud, CAROL)
    assert status == account
    by_id = {item["id"]: item for item in status}
    assert "measured" not in by_id and by_id["unmeasured"]["sent"] is False
    assert by_id["catalogue"]["label"].startswith("Your songs: title, artist, album, length")
    assert memory == [item["label"] for item in status if item["sent"]]
    assert set(by_id["catalogue"]) == {"id", "label", "sent"}

    # the flag alone is not enough: tempo and key travel only on the plan path
    flags.use(f"{PLAN_PATH} +{cloud_cansee.MEASURED_FLAG}")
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
