"""Tests for O(N) chord-delta harmonic indexing, vocal-safe scoring, and deadlock-free sweeps."""

from __future__ import annotations

import numpy as np
import pytest
from brain_helpers import arrays_for, facts_body
from support.cloud_brain_routes import (
    ALICE,
    _auth,
    fixture_cloud,  # noqa: F401
)

from selecta import flags
from selecta.discovery.chord_index import (
    ChordIndex,
    IndexedSong,
    extract_buckets,
    folded_tempo_gap,
    musical_score,
    rank_discovery_rows,
    shift_tier,
    vocal_safe_shift,
)
from selecta.engine_store import facts as song_facts
from selecta.engine_store import harmonic


def _triad(root: int, minor: bool) -> np.ndarray:
    bar = np.full(12, 0.04, dtype=np.float32)
    for step in (0, 3, 7) if minor else (0, 4, 7):
        bar[(root + step) % 12] = 1.0
    return bar


def _progression(roots: list[tuple[int, bool]], shift: int = 0) -> np.ndarray:
    bars = [np.roll(_triad(root, minor), shift) for root, minor in roots]
    return np.stack(bars, axis=0)


def test_chord_delta_buckets_are_transposition_invariant():
    prog = [
        (0, False), (7, False), (9, True), (5, False),
        (0, False), (7, False), (5, False), (4, True),
    ]
    base = extract_buckets(_progression(prog, shift=0))
    assert base
    for shift in range(1, 12):
        moved = extract_buckets(_progression(prog, shift=shift))
        assert set(base) == set(moved), f"shift {shift} diverged"


def test_chord_index_filters_same_artist_and_incompatible_tempo_but_keeps_half_double():
    prog = [
        (0, False), (5, False), (7, False), (9, True),
        (5, False), (7, False), (0, False), (2, True),
    ]
    buckets = extract_buckets(_progression(prog, shift=0))
    index = ChordIndex()
    index.add(IndexedSong(1, "artist a", 120.0, 4, buckets))
    index.add(IndexedSong(2, "artist b", 124.0, 4, buckets))  # 3.3% gap -> keep
    index.add(IndexedSong(3, "artist c", 150.0, 4, buckets))  # 25% gap -> drop
    index.add(IndexedSong(4, "artist d", 60.5, 4, buckets))   # half-time (~0.8% folded) -> keep
    index.add(IndexedSong(5, "artist a", 120.0, 4, buckets))  # same artist -> drop

    found = index.candidates(1, "artist a", 120.0, buckets)
    assert set(found) == {2, 4}
    assert folded_tempo_gap(120.0, 60.0) == pytest.approx(0.0)
    assert folded_tempo_gap(120.0, 129.6) == pytest.approx(0.08)


def test_vocal_safe_shift_and_musical_ranking_prefer_natural_keys():
    assert vocal_safe_shift(0)
    assert vocal_safe_shift(1) and vocal_safe_shift(-2)
    assert not vocal_safe_shift(3) and vocal_safe_shift(3, vocal_free=True)
    assert not vocal_safe_shift(4, vocal_free=True)
    assert not vocal_safe_shift(5, vocal_free=True)
    assert not vocal_safe_shift(6, vocal_free=True)
    assert (shift_tier(0), shift_tier(2), shift_tier(3), shift_tier(5)) == (
        "natural", "subtle", "extended", "extreme"
    )
    assert musical_score(0.95, 0, tempo_gap=0.01) > musical_score(0.96, 5, tempo_gap=0.01)

    rows = [
        {
            "id": 1, "song_a": 1, "song_b": 2, "score": 0.97,
            "payload": {"transpose": 5, "similarity": 0.97, "a_bar": 8, "b_bar": 8},
        },
        {
            "id": 2, "song_a": 1, "song_b": 3, "score": 0.95,
            "payload": {"transpose": 0, "similarity": 0.95, "a_bar": 8, "b_bar": 8},
        },
    ]
    ranked = rank_discovery_rows(rows, bpm_by_song={1: 120.0, 2: 120.0, 3: 120.0})
    assert ranked[0]["id"] == 2
    assert ranked[0]["payload"]["shift_tier"] == "natural"
    assert ranked[0]["payload"]["vocal_safe"] is True
    assert ranked[1]["payload"]["shift_tier"] == "extreme"
    assert ranked[1]["payload"]["vocal_safe"] is False


@pytest.mark.parametrize("past", ["sheets", "threshold"])
def test_catch_up_never_deadlocks_past_sheets_cache_limit(cloud, monkeypatch, past):
    """Regression test for the 6,000-song SHEETS LRU deadlock: with `Sheets(most=4)` and
    12 songs, `/api/harmonic-matches/sweep` uses `song_chord_signatures` + `ChordIndex` cleanly.
    `threshold`: the same through `harmonic.INDEX_FROM`, with a cache that holds every song."""
    flags.use("-cloud.harmonic_background")
    try:
        client = cloud["client"]
        prog = [
            (0, False), (7, False), (9, True), (5, False),
            (0, False), (7, False), (5, False), (4, True),
        ]
        songs = [
            {
                "content_sha256": f"{seed + 8200:064x}",
                "title": f"Indexed {seed}",
                "artist": f"Indexed Band {seed}",
                "duration_s": 200.0,
            }
            for seed in range(1, 13)
        ]
        reg = client.post("/api/local-media/songs", headers=_auth(ALICE), json={"songs": songs})
        assert reg.status_code == 200
        ids = [item["song_id"] for item in reg.json()["songs"]]
        rng = np.random.default_rng(77)
        for idx, song_id in enumerate(ids):
            body = facts_body(idx + 50, sha=f"{idx + 8201:064x}")
            bars = arrays_for(idx + 50, 120.0, 200.0)[0]["chroma_bars"].shape[0]
            chroma = (rng.random((bars, 12)) ** 3).astype(np.float32)
            if idx in (0, 9):  # share exact 8-bar progression (+1 semitone shift, vocal-safe)
                shift = 0 if idx == 0 else 1
                chroma[16:24] = _progression(prog, shift=shift)
            body["arrays"]["chroma_bars"] = song_facts.encode_array("chroma_bars", chroma)
            res = client.put(f"/api/song-facts/{song_id}", headers=_auth(ALICE), json=body)
            assert res.status_code == 200, res.text

        tiny_sheets = harmonic.Sheets(most=4) if past == "sheets" else harmonic.Sheets()
        indexed_calls = []
        real_indexed = harmonic._catch_up_indexed
        monkeypatch.setattr(
            harmonic,
            "_catch_up_indexed",
            lambda *args, **kw: indexed_calls.append(1) or real_indexed(*args, **kw),
        )
        if past == "threshold":
            monkeypatch.setattr(harmonic, "INDEX_FROM", 4)
        real_catch_up = harmonic.catch_up
        monkeypatch.setattr(
            harmonic,
            "catch_up",
            lambda store, artifacts, **kw: real_catch_up(
                store, artifacts, sheets=tiny_sheets, budget_s=10.0
            ),
        )
        total_swept = 0
        for _ in range(30):
            res = client.post("/api/harmonic-matches/sweep", headers=_auth(ALICE), json={})
            assert res.status_code == 200, res.text
            step = res.json()
            total_swept += step["swept_now"]
            if step["swept"] + step["unreadable"] >= step["songs"]:
                break
        final = client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)).json()
        assert final["swept"] == final["songs"]
        assert total_swept >= 12
        assert indexed_calls
        listed = client.get("/api/discoveries", headers=_auth(ALICE)).json()
        pairs = {(row["song_a"], row["song_b"]) for row in listed}
        assert (min(ids[0], ids[9]), max(ids[0], ids[9])) in pairs
    finally:
        flags.use(None)
