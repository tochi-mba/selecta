"""Helpers that test_cloud_harmonic_matches.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import numpy as np
from brain_helpers import arrays_for, facts_body

from selecta.engine_store import facts as song_facts
from support.cloud_brain_routes import (
    ALICE,
    _auth,
    fixture_cloud,  # noqa: F401
)

RUNS = 3


def _chord(root: int, minor: bool) -> np.ndarray:
    bar = np.full(12, 0.05)
    for step in (0, 3, 7) if minor else (0, 4, 7):
        bar[(root + step) % 12] = 1.0
    return bar


def _chroma(seed: int, bars: int) -> np.ndarray:
    """Random bars with one of a few eight-bar chord runs somewhere in them, transposed."""
    rng = np.random.default_rng(seed)
    runs = np.random.default_rng(42)
    shared = [
        [_chord(int(root), bool(minor)) for root, minor in zip(runs.integers(0, 12, 8),
                                                               runs.integers(0, 2, 8),
                                                               strict=True)]
        for _ in range(RUNS)
    ]
    chroma = rng.random((bars, 12)) ** 3
    run = shared[seed % RUNS]
    at, shift = int(rng.integers(0, bars - 8)), int(rng.integers(0, 12))
    for step in range(8):
        chroma[at + step] = np.roll(run[step], shift) + rng.random(12) * 0.05
    return (chroma / chroma.max(axis=1, keepdims=True)).astype(np.float32)


def _sha(seed: int) -> str:
    return f"{seed + 7000:064x}"


def _add_songs(client, seeds: list[int]) -> list[int]:
    """Songs whose chroma shares chord runs, registered and measured for Alice."""
    songs = [{"content_sha256": _sha(seed), "title": f"Run {seed}", "artist": f"Band {seed}",
              "duration_s": 200.0} for seed in seeds]
    registered = client.post("/api/local-media/songs", headers=_auth(ALICE), json={"songs": songs})
    assert registered.status_code == 200, registered.text
    ids = [answer["song_id"] for answer in registered.json()["songs"]]
    for song_id, seed in zip(ids, seeds, strict=True):
        _measure(client, song_id, seed)
    return ids


def _measure(client, song_id: int, seed: int) -> None:
    body = facts_body(seed, sha=_sha(seed))
    bars = arrays_for(seed, 120.0, 200.0)[0]["chroma_bars"].shape[0]
    body["arrays"]["chroma_bars"] = song_facts.encode_array("chroma_bars", _chroma(seed, bars))
    saved = client.put(f"/api/song-facts/{song_id}", headers=_auth(ALICE), json=body)
    assert saved.status_code == 200, saved.text
