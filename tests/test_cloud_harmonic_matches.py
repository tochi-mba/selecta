"""The account's own harmonic sweep (`cloud.harmonic_matches`, engine_store.harmonic).

Alice's catalogue has the eight songs of the planning tests plus songs whose bar chroma shares
runs of chords, saved as a device or the cloud studio saves facts. The sweep, called until it is
done, keeps exactly the ordered harmonic sequences the Desktop's sweep finds over the same songs
(and no tonal cousins), a second call compares nothing, progress says what is compared, still
being measured in the cloud library or never measured, a song measured again is compared again,
and hearing a match sends the chords and bars the Desktop's audition plays. Bob sees none of it,
and with the flag off every route answers flag_off. SQLite only: the advisory lock and the new
table's fail-closed policy are PostgreSQL's (tests/test_engine_store_discovery_postgres.py runs
the discovery policy there in CI).
"""

# ruff: noqa: F811  (each test takes the `cloud` fixture imported below)
from __future__ import annotations

import json
from itertools import combinations

import numpy as np
import pytest
from brain_helpers import arrays_for, facts_body, scalars
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import ALICE, BOB, SEEDS, TEMPOS, _auth, cloud  # noqa: F401

from selecta import flags
from selecta.analysis.song import build_song
from selecta.discovery.search import audio_links
from selecta.engine_store import EngineStore, harmonic
from selecta.engine_store import facts as song_facts
from selecta.engine_store.schema import seam_book
from selecta.persistence import transaction

RUNS = 3


@pytest.fixture(autouse=True)
def _the_page_drives_the_sweep():
    """These tests cover the sweep the page drives (`cloud.harmonic_background` off);
    `test_harmonic_background.py` covers the background one."""
    flags.use("-cloud.harmonic_background")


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


def _info(song_id: int, seed: int, *, title: str, artist: str, bpm: float, crafted: bool):
    arrays, sections = arrays_for(seed, bpm, 200.0)
    if crafted:
        arrays["chroma_bars"] = _chroma(seed, arrays["chroma_bars"].shape[0])
    values = scalars(seed, bpm)
    row = {"id": song_id, "path": "", "artist": artist, "title": title, "genre": None,
           "duration": 200.0, **values, "constant_tempo": int(values["constant_tempo"]),
           "sections": json.dumps(sections)}
    return build_song(row, dict(arrays), None, None)


def _sweep(client, token=ALICE):
    answer = client.post("/api/harmonic-matches/sweep", headers=_auth(token), json={})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _until_done(client, token=ALICE) -> dict:
    for _ in range(20):
        done = _sweep(client, token)
        if done["swept"] + done["unreadable"] >= done["songs"]:
            return done
    raise AssertionError("the sweep never finished")


def _links(cloud) -> list[dict]:
    workspace = _workspace(cloud)
    with transaction(cloud["engine"], workspace) as connection:
        rows = connection.execute(seam_book.select().where(seam_book.c.workspace_id == workspace))
        return [dict(row) for row in rows.mappings()]


def test_the_sweep_keeps_what_the_desktop_sweep_finds_and_then_rests(cloud):
    client = cloud["client"]
    seeds = list(range(11, 21))
    added = _add_songs(client, seeds)
    first = _until_done(client)
    assert first["songs"] == len(SEEDS) + len(seeds)
    assert first["swept"] == first["songs"] and first["unreadable"] == 0
    infos = [_info(song_id, seed, title=f"Song {seed}", artist=f"Artist {seed}", bpm=bpm,
                   crafted=False)
             for song_id, seed, bpm in zip(cloud["ids"], SEEDS, TEMPOS, strict=True)]
    infos += [_info(song_id, seed, title=f"Run {seed}", artist=f"Band {seed}", bpm=120.0,
                    crafted=True)
              for song_id, seed in zip(added, seeds, strict=True)]
    expected = set()
    for a, b in combinations(sorted(infos, key=lambda song: song.id), 2):
        found: list = []
        audio_links([a, b], 2, lambda *row, into=found: into.append(row), seed=0)
        for one, two, kind, payload, score in found:
            if kind == "harmonic_sequence_candidate":
                expected.add((one, two, json.dumps(payload), round(score, 9)))
    kept = _links(cloud)
    assert {row["kind"] for row in kept} <= {"harmonic_sequence_candidate"}
    have = {(row["song_a"], row["song_b"]): (json.loads(row["payload"]), round(row["score"], 9))
            for row in kept}
    assert len(expected) >= 3  # the shared runs were found
    assert {(a, b, s) for a, b, _, s in expected} == {(a, b, s) for (a, b), (_, s) in have.items()}
    for a, b, text, _ in expected:
        payload = json.loads(text)
        stored = have[(a, b)][0]
        assert stored.keys() == payload.keys()
        for key, value in payload.items():
            if isinstance(value, float):
                assert abs(stored[key] - value) < 1e-9
            else:
                assert stored[key] == value
    # nothing left: another call compares nothing and finds nothing new
    again = _sweep(client)
    assert again["swept_now"] == 0 and again["found"] == first["found"] == len(expected)
    listed = client.get("/api/discoveries", headers=_auth(ALICE)).json()
    assert {(row["song_a"], row["song_b"]) for row in listed} == {(a, b) for a, b, _, _ in expected}


def test_progress_says_what_is_compared_measuring_and_never_measured(cloud):
    client, engine = cloud["client"], cloud["engine"]
    before = client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)).json()
    assert before == {"songs": len(SEEDS), "swept": 0, "unreadable": 0, "measuring": 0,
                      "failed": 0, "too_long": 0, "unmeasured": 1, "found": 0, "waiting": 0}
    _until_done(client)
    # the unmeasured song gets a copy in the cloud library: the studio is measuring it now
    from selecta.storage.keys import original_key
    from selecta.storage.schema import assets

    workspace = _workspace(cloud)
    with engine.connect() as connection:
        sha = connection.exec_driver_sql(
            "SELECT content_sha256 FROM local_songs WHERE id = ?", (cloud["unmeasured"],)
        ).scalar_one()
    with transaction(engine, workspace) as connection:
        connection.execute(assets.insert().values(
            id="asset-1", workspace_id=workspace, original_key=original_key(workspace, "asset-1"),
            size=100, sha256=sha, format="flac", created_at=10,
        ))
    after = client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)).json()
    assert after["swept"] == after["songs"] == len(SEEDS)
    assert after["measuring"] == 1 and after["unmeasured"] == 0
    # T-20261130-ccb4: the studio gave up on it, so it is no longer said to be measuring
    from selecta.hosted_render import analysis_hash
    from selecta.work.schema import jobs

    def progress() -> dict:
        return client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)).json()

    with transaction(engine, workspace) as connection:
        connection.execute(jobs.insert().values(
            id="job-1", workspace_id=workspace, type="analyse.song", pool="cpu-heavy",
            lane="standard", base_lane="standard", urgency=2, base_urgency=2, est_cost_s=40.0,
            state="running", max_attempts=6, max_run_s=1200.0, input_ref={},
            idempotency_key=analysis_hash(sha), created_at=20, updated_at=20, queued_at=20,
        ))
    assert (progress()["measuring"], progress()["failed"]) == (1, 0)
    for state, counted in (("quarantined", 1), ("failed", 1), ("retry_scheduled", 0)):
        with transaction(engine, workspace) as connection:
            connection.execute(jobs.update().where(jobs.c.id == "job-1").values(state=state))
        found = progress()
        assert (found["failed"], found["measuring"]) == (counted, 1 - counted)
    # one longer than the studio measures is said apart, whatever its job did
    with transaction(engine, workspace) as connection:
        connection.execute(assets.update().where(assets.c.id == "asset-1").values(duration_s=7200))
    found = progress()
    assert (found["too_long"], found["failed"], found["measuring"]) == (1, 0, 0)
    # Bob's account is his own: nothing of Alice's, and his sweep touches none of it
    assert client.get("/api/harmonic-matches/progress", headers=_auth(BOB)).json() == {
        "songs": 0, "swept": 0, "unreadable": 0, "measuring": 0, "failed": 0, "too_long": 0,
        "unmeasured": 0, "found": 0, "waiting": 0}
    assert _sweep(client, BOB)["swept_now"] == 0


def test_a_song_measured_again_is_compared_again(cloud):
    client = cloud["client"]
    seeds = [31, 32, 33]
    added = _add_songs(client, seeds)
    done = _until_done(client)
    assert done["swept"] == len(SEEDS) + 3
    _measure(client, added[0], seeds[0])  # measured again: a newer measurement
    changed = client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)).json()
    assert changed["swept"] == done["swept"] - 1
    again = _until_done(client)
    assert again["swept"] == done["swept"] and again["swept_now"] == 1


def test_a_mark_waits_when_another_song_was_marked_meanwhile(cloud):
    _until_done(cloud["client"])
    store = EngineStore(cloud["engine"], _workspace(cloud))
    marks = harmonic.swept(store)
    first, *rest = sorted(marks)
    # compared with all but one of the songs marked now: the song stays unmarked
    assert not harmonic.record(store, first, "stamp", [], set(rest[1:]))
    assert harmonic.swept(store)[first] == marks[first]
    assert harmonic.record(store, first, marks[first], [], set(rest))


def test_hearing_a_match_says_the_chords_and_bars_the_desktop_plays(cloud):
    client = cloud["client"]
    _add_songs(client, list(range(11, 21)))
    _until_done(client)
    row = client.get("/api/discoveries", headers=_auth(ALICE)).json()[0]
    answer = client.post(f"/api/harmonic-matches/{row['id']}/hear", headers=_auth(ALICE), json={})
    assert answer.status_code == 200, answer.text
    heard = answer.json()
    payload = row["payload"]
    assert len(heard["chords"]) == len(heard["b_chords"]) == len(heard["bar_starts"]) == 8
    assert heard["bar_starts"][0] == 0.0 and heard["b_bar_starts"][0] == 0.0
    assert heard["seconds"] == round(payload["a_end"] - payload["a_at"], 3)
    shift = payload["transpose"]
    assert heard["semitones"] == (shift - 12 if shift > 6 else shift)
    assert heard["a"]["song"] == row["song_a"] and heard["b"]["song"] == row["song_b"]
    assert heard["a"]["from"] == payload["a_at"] and heard["b"]["to"] == payload["b_end"]
    assert client.post(f"/api/harmonic-matches/{row['id']}/hear", headers=_auth(BOB),
                       json={}).status_code == 404
    assert client.post("/api/harmonic-matches/99999999/hear", headers=_auth(ALICE),
                       json={}).status_code == 404


def test_every_route_answers_flag_off_with_the_flag_off(cloud):
    flags.use("-cloud.harmonic_matches")
    try:
        client = cloud["client"]
        for answer in (
            client.get("/api/harmonic-matches/progress", headers=_auth(ALICE)),
            client.post("/api/harmonic-matches/sweep", headers=_auth(ALICE), json={}),
            client.post("/api/harmonic-matches/1/hear", headers=_auth(ALICE), json={}),
        ):
            assert answer.status_code == 403, answer.text
            assert answer.json()["code"] == "flag_off", answer.text
        # the Desktop's routes stay as they were
        assert client.get("/api/discoveries", headers=_auth(ALICE)).status_code == 200
    finally:
        flags.use(None)
