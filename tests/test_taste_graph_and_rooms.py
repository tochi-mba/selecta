"""Tests for the Unified Taste Graph, zone isolation, set_aside in Lucy, Vibe Pulse, and Presets."""

from __future__ import annotations

import json
import time

import pytest
import sqlalchemy as sa
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import ALICE, BOB, _auth, cloud  # noqa: F401

from selecta import db
from selecta.cloud_brain.planning_routes import _crowd_blend_marks, _memory
from selecta.engine_store import EngineStore
from selecta.engine_store.discovery import local_chord_answers
from selecta.engine_store.schema import song_overrides
from selecta.lucy.cloud_tools import CloudCtx, looks_spoken, music_artists
from selecta.persistence import new_id, transaction
from selecta.rooms.presets import BUILTIN_PRESETS, delete_preset, list_presets, save_preset
from selecta.rooms.social_schema import crowd_marks
from selecta.rooms.vibe_pulse import VibePulseStore
from selecta.taste.graph import (
    FAVOURITE_LIFT,
    SKIP_COOLDOWN_PENALTY,
    load_taste,
    teach_memory,
)


def test_crowd_blend_marks_strictly_isolates_personal_from_venue_zones(cloud):  # noqa: F811
    engine, ids = cloud["engine"], cloud["ids"]
    workspace = _workspace(cloud)
    now = time.time()
    with transaction(engine, workspace) as conn:
        # Personal room mark (`zone_key == ""`)
        conn.execute(
            sa.insert(crowd_marks).values(
                id=new_id(), workspace_id=workspace, zone_key="",
                song_id=ids[0], next_song_id=ids[1], loves=5, rooms=2, last_at=now,
            )
        )
        # Business venue-zone mark (`zone_key != ""`) - must NEVER leak into personal memory!
        conn.execute(
            sa.insert(crowd_marks).values(
                id=new_id(), workspace_id=workspace, zone_key="zone-bar-1",
                song_id=ids[2], next_song_id=ids[3], loves=9, rooms=4, last_at=now,
            )
        )
    store = EngineStore(engine, workspace)
    pairs = _crowd_blend_marks(store)
    assert pairs == [(ids[0], ids[1], 2)]
    mem = _memory(store)
    assert (ids[0], ids[1]) in mem.crowd_loved_pairs
    assert (ids[2], ids[3]) not in mem.crowd_loved_pairs


def test_cloud_lucy_honors_song_overrides_set_aside(cloud):  # noqa: F811
    engine, ids = cloud["engine"], cloud["ids"]
    workspace = _workspace(cloud)
    with transaction(engine, workspace) as conn:
        conn.execute(
            sa.insert(song_overrides).values(
                workspace_id=workspace, song_id=ids[0], is_music=False
            )
        )
    ctx = CloudCtx(
        engine=engine, workspace_id=workspace, user_id="u1", conversation_id="c1", turn_id="t1"
    )
    songs = ctx.songs()
    by_id = {song["id"]: song for song in songs}
    assert by_id[ids[0]]["set_aside"] is True
    assert by_id[ids[1]]["set_aside"] is False
    assert looks_spoken(by_id[ids[0]]) is True
    kept_artists = {artist for artist, _ in music_artists(songs)}
    assert by_id[ids[0]]["artist"] not in kept_artists
    assert by_id[ids[1]]["artist"] in kept_artists


def test_taste_routes_favourites_listening_affinity_and_memory(cloud):  # noqa: F811
    client, engine, ids = cloud["client"], cloud["engine"], cloud["ids"]
    workspace = _workspace(cloud)

    # Mark song 0 as favourite
    fav_res = client.put(f"/api/taste/favourites/{ids[0]}", headers=_auth(ALICE))
    assert fav_res.status_code == 200 and fav_res.json()["favourite"] is True

    # Record 3 early skips (<30s) on song 1 -> soft cooldown, NOT a hard ban
    for _ in range(3):
        ev = client.post(
            "/api/taste/listening-events",
            headers=_auth(ALICE),
            json={"song_id": ids[1], "event": "skip", "heard_seconds": 8.0},
        )
        assert ev.status_code == 200

    # Record 2 completions on song 2 -> positive familiarity
    for _ in range(2):
        ev = client.post(
            "/api/taste/listening-events",
            headers=_auth(ALICE),
            json={"song_id": ids[2], "event": "complete", "heard_seconds": 195.0},
        )
        assert ev.status_code == 200

    summary = client.get("/api/taste/summary", headers=_auth(ALICE))
    assert summary.status_code == 200
    data = summary.json()
    assert ids[0] in data["favourite_song_ids"]
    assert ids[1] in data["often_skipped_song_ids"]

    # Bob sees none of Alice's taste graph
    bob_summary = client.get("/api/taste/summary", headers=_auth(BOB)).json()
    assert bob_summary["favourites_count"] == 0

    taste = load_taste(engine, workspace)
    assert taste.song_prior(ids[0]) == pytest.approx(FAVOURITE_LIFT)
    assert taste.song_prior(ids[1]) == pytest.approx(SKIP_COOLDOWN_PENALTY)
    assert taste.song_prior(ids[2]) > 0.0

    mem = teach_memory(_memory(EngineStore(engine, workspace)), taste)
    assert mem.song_lift(ids[0]) > 0.0
    assert mem.song_lift(ids[1]) < 0.0

    # Removing favourite works cleanly
    unfav = client.delete(f"/api/taste/favourites/{ids[0]}", headers=_auth(ALICE))
    assert unfav.status_code == 200 and unfav.json()["favourite"] is False


def test_vibe_pulse_is_positive_only_and_expires_after_window():
    store = VibePulseStore(window_s=600.0)
    assert store.summary("r1", now=100.0) == {
        "higher": 0, "steady": 0, "chill": 0, "total": 0, "direction": None
    }
    store.record("r1", "g1", "higher", now=100.0)
    store.record("r1", "g2", "higher", now=110.0)
    store.record("r1", "g3", "chill", now=120.0)
    snap = store.summary("r1", now=200.0)
    assert snap == {"higher": 2, "steady": 0, "chill": 1, "total": 3, "direction": "higher"}
    # Guest changing their own vote overwrites rather than stacking
    store.record("r1", "g1", "chill", now=210.0)
    snap2 = store.summary("r1", now=220.0)
    assert snap2["chill"] == 2 and snap2["higher"] == 1 and snap2["direction"] == "chill"
    # Expired votes drop cleanly after 10 minutes
    assert store.summary("r1", now=900.0)["total"] == 0


def test_room_host_presets_crud_and_isolation(cloud):  # noqa: F811
    engine = cloud["engine"]
    alice_ws = _workspace(cloud)
    initial = list_presets(engine, alice_ws)
    assert len(initial) == len(BUILTIN_PRESETS)

    created = save_preset(engine, alice_ws, "Saturday Roof", {"votes": True, "rounds": True})
    assert created["name"] == "Saturday Roof" and created["builtin"] is False
    after = list_presets(engine, alice_ws)
    assert any(p["name"] == "Saturday Roof" for p in after)

    # Updating same name overwrites cleanly without duplicating
    updated = save_preset(engine, alice_ws, "Saturday Roof", {"votes": False, "rounds": False})
    assert updated["id"] == created["id"]
    assert updated["settings"]["votes"] is False

    assert delete_preset(engine, alice_ws, created["id"]) is True
    assert delete_preset(engine, alice_ws, created["id"]) is False


def test_desktop_local_chord_answers_loads_seam_book_verdicts(tmp_path):
    class _FakeSettings:
        db_path = tmp_path / "lib.sqlite"

    conn = db.connect(_FakeSettings.db_path)
    conn.executemany(
        "INSERT INTO songs(id,path,folder,size,mtime,duration) VALUES(?,?,?,?,?,?)",
        [(1, "1.wav", "", 1, 0.0, 180.0), (2, "2.wav", "", 1, 0.0, 180.0)],
    )
    payload = json.dumps({"a_bar": 16, "b_bar": 8, "bars": 8, "transpose": 0})
    conn.execute(
        "INSERT INTO seam_book(song_a,song_b,kind,payload,score,status) VALUES(?,?,?,?,?,?)",
        (1, 2, "harmonic_sequence_candidate", payload, 0.96, "approved"),
    )
    conn.commit()
    conn.close()

    loaded = local_chord_answers(_FakeSettings())
    assert len(loaded) == 1
    assert loaded[0][:3] == (1, 2, "approved")
    assert loaded[0][3]["bars"] == 8
