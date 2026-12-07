"""Helpers that test_business_content_tools.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json

import pytest

from selecta.business.access.directory import StaticDirectory, VenueRef, ZoneRef
from selecta.business.content import api_tools, library, service
from selecta.persistence import make_engine, metadata

WS = "ws-1"


VENUE, BAR, ELSEWHERE = "venue-1", "zone-bar", "zone-other"


HEADERS = {"X-Workspace-ID": WS}


SHA = {name: (name * 64)[:64] for name in ("a", "b", "c", "d")}


def directory() -> StaticDirectory:
    return StaticDirectory(
        venues=[VenueRef(VENUE, WS, WS, "The Crown"), VenueRef("venue-2", "ws-2", "ws-2", "Away")],
        zones=[ZoneRef(BAR, VENUE, WS, WS, "Bar"),
               ZoneRef(ELSEWHERE, "venue-2", "ws-2", "ws-2", "X")],
    )


def _raw(engine, statements: list[tuple[str, dict]]) -> None:
    raw = engine.raw_connection()
    try:
        raw.execute("PRAGMA foreign_keys=OFF")
        for sql, values in statements:
            raw.execute(sql, values)
        raw.commit()
    finally:
        raw.close()


def plant_library(engine) -> None:
    """Four uploads: a and b analysed (a by song_facts, b by the worker), c not, d deleted."""
    rows = []
    for index, (name, title, artist) in enumerate(
            [("a", "Golden Hour", "Beyoncé feat. Jay-Z"), ("b", "Slow Brunch", "Calm Trio"),
             ("c", "Not Yet", "Someone"), ("d", "Gone", "Ghost")]):
        rows.append(("INSERT INTO assets (id, workspace_id, original_key, size, sha256, format, "
                     "duration_s, created_at, deleted_at) VALUES (:id, :ws, :key, 10, :sha, 'mp3', "
                     ":dur, :at, :deleted)",
                     {"id": f"song-{name}", "ws": WS, "key": f"k/{name}", "sha": SHA[name],
                      "dur": 200.0, "at": index, "deleted": 5 if name == "d" else None}))
        rows.append(("INSERT INTO local_songs (id, workspace_id, content_sha256, title, artist, "
                     "album, created_at, updated_at) VALUES (:id, :ws, :sha, :title, :artist, "
                     "'Album', 0, 0)",
                     {"id": index + 1, "ws": WS, "sha": SHA[name], "title": title,
                      "artist": artist}))
    rows.append(("INSERT INTO artifacts (id, workspace_id, kind, input_hash, keys, checksum, "
                 "provenance, created_at, last_used_at) VALUES ('art-a', :ws, 'song_facts', :sha, "
                 "'[]', 'x', :prov, 0, 0)",
                 {"ws": WS, "sha": SHA["a"], "prov": '{"facts": {"bpm": 98, "energy": 0.4}}'}))
    rows.append(("INSERT INTO artifacts (id, workspace_id, kind, input_hash, keys, checksum, "
                 "provenance, created_at, last_used_at) VALUES ('art-b', :ws, 'analysis', :hash, "
                 "'[]', 'x', '{}', 0, 0)", {"ws": WS, "hash": library.analysis_hash(SHA["b"])}))
    rows.append(("INSERT INTO jobs (id, workspace_id, type, pool, lane, base_lane, urgency, "
                 "base_urgency, input_ref, est_cost_s, state, max_attempts, max_run_s, result, "
                 "created_at, updated_at) VALUES ('job-b', :ws, 'analyse.song', 'cpu', "
                 "'standard', 'standard', 0, 0, '{}', 1, 'succeeded', 1, 60, :result, 0, 0)",
                 {"ws": WS, "result": json.dumps({"input_hash": library.analysis_hash(SHA["b"]),
                                                  "bpm": 92.5})}))
    rows.append(("INSERT INTO crate_songs (crate_id, song_id, workspace_id, position) "
                 "VALUES ('crate-brunch', 'song-b', :ws, 0)", {"ws": WS}))
    rows.append(("INSERT INTO biz_isrc_edits (id, workspace_id, track_id, new_isrc, source, "
                 "actor, created_at) VALUES ('e1', :ws, 'song-a', 'GBAYE0601498', 'tag', 'x', 0)",
                 {"ws": WS}))
    _raw(engine, rows)


@pytest.fixture(name="engine")
def fixture_engine(tmp_path):
    from selecta.persistence.registry import load_all_tables

    load_all_tables()
    built = make_engine(f"sqlite:///{tmp_path / 'tools.sqlite'}")
    metadata.create_all(built)
    plant_library(built)
    library.clear_cache()
    service.clear_cache()
    api_tools.clear_lyrics_cache()
    yield built
    built.dispose()
