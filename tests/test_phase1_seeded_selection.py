"""Phase 1 regression tests: seeded song selection, full-library planning, genre/year metadata."""

from __future__ import annotations

import json

import numpy as np
import sqlalchemy as sa

from selecta.cloud_brain import planning_routes
from selecta.engine_store import EngineStore
from selecta.engine_store.schema import analysis
from selecta.engine_store.songs import features_key
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, transaction
from selecta.storage.artifacts import LocalArtifactStore


def _seed_library(engine, artifacts: LocalArtifactStore, tmp_path, *, reverse_titles: bool = False):
    """Build a 150-song library where opener (id 1) and the 8 best musical matches
    sort LAST alphabetically ('ZZZ ...') unless reverse_titles=True."""
    from selecta.identity.schema import users, workspaces

    ws = "ws-seeded"
    with transaction(engine) as conn:
        now = db_now(conn)
        conn.execute(
            sa.insert(users).values(
                id="u-1", auth_subject="sub-1", email="dj@example.test", created_at=now
            )
        )
        conn.execute(
            sa.insert(workspaces).values(
                id=ws, name="DJ", kind="personal", owner_user_id="u-1", created_at=now
            )
        )

    store = EngineStore(engine, ws)
    ids: list[int] = []
    match_ids: list[int] = []
    with transaction(engine, ws) as conn:
        now = db_now(conn)
        for idx in range(1, 151):
            is_opener = idx == 1
            is_match = idx > 142  # 8 songs at the very end of the catalogue
            if is_opener:
                title = "Opener Track"
                bpm, camelot, energy, genre, year = 124.0, "8A", 0.55, "House", 2006
            elif is_match:
                prefix = "AAA" if reverse_titles else "ZZZ"
                title = f"{prefix} Musical Match {idx:03d}"
                bpm, camelot, energy, genre, year = 124.5, "8A", 0.58, "House", 2005
            else:
                prefix = "ZZZ" if reverse_titles else "AAA"
                title = f"{prefix} Incompatible Filler {idx:03d}"
                # High energy so old energy-only `_best_suited` would prefer these!
                bpm, camelot, energy, genre, year = 84.0, "2B", 0.95, "Rock", 2023
            sha = f"{idx:064x}"
            song_id = conn.execute(
                sa.insert(local_songs).values(
                    workspace_id=ws,
                    content_sha256=sha,
                    title=title,
                    artist=f"Artist {idx}",
                    genre=genre,
                    release_year=year,
                    duration_s=210.0,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            conn.execute(
                sa.insert(analysis).values(
                    song_id=song_id,
                    workspace_id=ws,
                    version=3,
                    bpm=bpm,
                    constant_tempo=1,
                    grid_confidence=0.95,
                    beats_per_bar=4,
                    key="Am" if camelot == "8A" else "F#",
                    camelot=camelot,
                    key_confidence=0.9,
                    key_agrees_chroma=1,
                    lufs=-9.0,
                    peak_db=-1.0,
                    energy=energy,
                    sections=json.dumps([
                        {"label": "intro", "start": 0.0, "end": 30.0},
                        {"label": "main", "start": 30.0, "end": 180.0},
                        {"label": "outro", "start": 180.0, "end": 210.0},
                    ]),
                )
            )
            bars = 64
            beats = np.arange(bars * 4, dtype=np.float32) * (60.0 / bpm)
            bar_starts = np.arange(0, bars * 4, 4, dtype=np.int64)
            arrs = {
                "beats": beats,
                "bar_starts": bar_starts,
                "energy_bars": np.full(bars, energy, dtype=np.float32),
                "low_share_bars": np.full(bars, 0.35, dtype=np.float32),
                "rms_db_bars": np.full(bars, -10.0, dtype=np.float32),
                "chroma_bars": np.full((bars, 12), 1.0 / 12.0, dtype=np.float32),
                "mfcc_bars": np.zeros((bars, 13), dtype=np.float32),
            }
            npz_path = tmp_path / f"feat_{idx}.npz"
            np.savez_compressed(npz_path, **arrs)
            artifacts.publish(features_key(ws, sha, 3), npz_path)
            ids.append(int(song_id))
            if is_match:
                match_ids.append(int(song_id))
    return store, ids, match_ids


def test_migration_schema_has_no_pending_drift(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'schema.sqlite'}")
    migrate.upgrade(engine)
    try:
        assert migrate.pending_changes(engine) == []
    finally:
        engine.dispose()


def test_best_suited_anchors_musically_on_opener_and_is_rename_invariant(tmp_path):
    eng1 = make_engine(f"sqlite:///{tmp_path / 'normal.sqlite'}")
    eng2 = make_engine(f"sqlite:///{tmp_path / 'renamed.sqlite'}")
    migrate.upgrade(eng1)
    migrate.upgrade(eng2)
    try:
        store1, ids1, match_ids1 = _seed_library(
            eng1, LocalArtifactStore(tmp_path / "art1"), tmp_path, reverse_titles=False
        )
        store2, ids2, match_ids2 = _seed_library(
            eng2, LocalArtifactStore(tmp_path / "art2"), tmp_path, reverse_titles=True
        )

        chosen1, measured1, _left1 = planning_routes._best_suited(
            store1, ids1, "pick", (ids1[0], None)
        )
        chosen2, measured2, _left2 = planning_routes._best_suited(
            store2, ids2, "pick", (ids2[0], None)
        )
        # Opener is pinned first; all 8 ZZZ musical matches beat the AAA high-energy incompatible
        # fillers and appear near the top of the candidate pool.
        assert chosen1[0] == ids1[0]
        assert set(match_ids1).issubset(set(chosen1[:12]))
        # Title-rename invariance: reversing alphabetical titles selects the exact same pool.
        assert chosen1 == chosen2
        assert len(measured1) == 150 and len(measured2) == 150
    finally:
        eng1.dispose()
        eng2.dispose()


def test_genre_and_release_year_unlock_cloud_ideas(tmp_path):
    from selecta.cloud_brain import idea_songs, planning

    engine = make_engine(f"sqlite:///{tmp_path / 'ideas.sqlite'}")
    migrate.upgrade(engine)
    try:
        store, ids, _match_ids = _seed_library(
            engine, LocalArtifactStore(tmp_path / "art3"), tmp_path
        )
        found = idea_songs.summaries(store, ids)
        years = planning_routes._release_years(store, ids)
        cards = planning.ideas(found, years=years)
        keys = {card["key"] for card in cards}
        # Previously 0 genre-gated or year-gated cards ever appeared in Cloud!
        assert any(
            k == "throwbacks" or k.startswith("slow_burn__") or k == "dance_floor" for k in keys
        )
    finally:
        engine.dispose()
