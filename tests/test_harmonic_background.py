"""The account's harmonic sweep in the background (`cloud.harmonic_background`).

Saving a song's facts marks its account; the maintenance leader's run sweeps marked accounts,
bounded per run, and lets go of an account's mark once nothing is left to compare there; the page's
sweep route only reads the progress and compares nothing. A run that stops part way leaves the mark,
and the next run carries on. SQLite only, as `test_cloud_harmonic_matches.py`.
"""

# ruff: noqa: F811  (each test takes the `cloud` fixture imported below)
from __future__ import annotations

import sqlalchemy as sa
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import ALICE, _auth, cloud  # noqa: F401
from test_cloud_harmonic_matches import _add_songs

from selecta.engine_store import harmonic, harmonic_background
from selecta.engine_store.sweep_due_schema import harmonic_sweep_due
from selecta.storage import api as storage_api
from selecta.storage.artifacts import R2ArtifactStore


def _marks(engine) -> dict[str, float]:
    with engine.connect() as connection:
        rows = connection.execute(sa.select(harmonic_sweep_due.c.workspace_id,
                                            harmonic_sweep_due.c.due_at)).all()
    return {row[0]: row[1] for row in rows}


def _artifacts():
    return R2ArtifactStore(storage_api.r2_client(), storage_api.buckets())


def _progress(client) -> dict:
    answer = client.get("/api/harmonic-matches/progress", headers=_auth(ALICE))
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_measuring_marks_the_account_and_a_run_sweeps_it_and_lets_go(cloud):
    client, engine = cloud["client"], cloud["engine"]
    workspace = _workspace(cloud)
    assert workspace in _marks(engine)  # saving the fixture's facts marked it
    _add_songs(client, list(range(11, 17)))
    assert _progress(client)["swept"] == 0
    done = harmonic_background.run_once(engine, _artifacts, lambda _w: True, run_s=60.0,
                                        slice_s=60.0)
    assert done["visited"] >= 1 and done["finished"] >= 1
    after = _progress(client)
    assert after["swept"] + after["unreadable"] == after["songs"] > 0
    assert workspace not in _marks(engine)
    # a song measured again marks the account again
    _add_songs(client, [17])
    assert workspace in _marks(engine)


def test_the_sweep_route_compares_nothing_and_remembers_the_account(cloud):
    client, engine = cloud["client"], cloud["engine"]
    workspace = _workspace(cloud)
    with engine.begin() as connection:
        connection.execute(harmonic_sweep_due.delete())
    answer = client.post("/api/harmonic-matches/sweep", headers=_auth(ALICE), json={})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["swept_now"] == 0 and body["background"] is True and body["swept"] == 0
    assert workspace in _marks(engine)  # songs are left, so the background will visit


def test_a_run_out_of_time_keeps_the_mark_and_the_next_run_carries_on(cloud, monkeypatch):
    client, engine = cloud["client"], cloud["engine"]
    workspace = _workspace(cloud)
    _add_songs(client, list(range(11, 21)))
    real = harmonic.catch_up
    # every call out of time at once: the run compares nothing and stops part way
    monkeypatch.setattr(harmonic, "catch_up",
                        lambda store, artifacts, **_kw: real(store, artifacts, budget_s=-1.0))
    harmonic_background.run_once(engine, _artifacts, lambda _w: True, run_s=60.0, slice_s=60.0)
    assert workspace in _marks(engine)
    assert _progress(client)["swept"] == 0
    monkeypatch.setattr(harmonic, "catch_up", real)
    for _ in range(10):
        harmonic_background.run_once(engine, _artifacts, lambda _w: True, run_s=60.0,
                                     slice_s=60.0)
        if workspace not in _marks(engine):
            break
    after = _progress(client)
    assert after["swept"] + after["unreadable"] == after["songs"]
    assert workspace not in _marks(engine)


def test_an_account_with_the_feature_off_is_skipped_and_keeps_its_mark(cloud):
    engine = cloud["engine"]
    workspace = _workspace(cloud)
    done = harmonic_background.run_once(engine, _artifacts, lambda _w: False)
    assert done["visited"] == 0 and done["skipped"] >= 1
    assert workspace in _marks(engine)
