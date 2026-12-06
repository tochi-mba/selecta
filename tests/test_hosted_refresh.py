"""A hosted analysis refreshed in place when the analysis moves on (audit C11, lane L5).

- An analysis older than this code's stays ready; `hosted_refresh.due` asks for one refresh per
  version, never while a job of its own is under way.
- The refresh (`spec`) is the same analysis job, keeping the older analysis's beats, on the
  speculative lane, carrying what the first analysis answered for the pages (`result_of`).
- Facts kept from the older analysis are replaced once the refresh has landed
  (`hosted_facts.keep` through `outdated`), and not before.

Synthetic numbers only: no audio is decoded here (the worker's half is in
tests/test_cloud_engine_handlers.py).
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import sqlalchemy as sa
from brain_helpers import arrays_for, scalars, sha_for

from selecta import flags, hosted_facts, hosted_refresh, hosted_render
from selecta.config import ANALYSIS_VERSION, FEATURES_REVISION
from selecta.engine_store import EngineStore, facts_store
from selecta.engine_store import facts as song_facts
from selecta.engine_store import songs as stored_songs
from selecta.local_media.schema import local_songs
from selecta.persistence import new_id, transaction
from selecta.scheduling.policy import Lane
from selecta.storage.artifacts import LocalArtifactStore
from selecta.storage.keys import derived_key
from selecta.work.provenance import build as build_provenance
from selecta.work.schema import artifacts

BAR_ARRAYS = ("chroma_bars", "mfcc_bars", "energy_bars", "rms_db_bars", "low_share_bars")
OLDER = {"analysis": ANALYSIS_VERSION}  # made before the features revision was named
CURRENT = {"analysis": ANALYSIS_VERSION, "features": FEATURES_REVISION}


def _artifact(versions: dict, key: str = "w/ws/analysis/abc/attempts/a1/analysis.npz") -> dict:
    return {"keys": [key], "provenance": {"versions": versions, "models": {"beats": "small0"}}}


def _job(state: str, **extra) -> dict:
    return {
        "id": "job-1",
        "state": state,
        "result": extra.pop("result", None),
        "input_ref": extra.pop("input_ref", {}),
        **extra,
    }


# --- when a refresh is due ----------------------------------------------------------------------


def test_an_analysis_names_what_made_it_and_older_ones_are_not_current():
    assert hosted_refresh.made_with(_artifact(OLDER)) == (ANALYSIS_VERSION, 1)
    assert hosted_refresh.made_with(_artifact(CURRENT)) == (ANALYSIS_VERSION, FEATURES_REVISION)
    assert hosted_refresh.made_with({"provenance": None}) == (0, 1)
    assert hosted_refresh.made_with(_artifact({"analysis": True, "features": "2"})) == (0, 1)
    assert not hosted_refresh.current(_artifact(OLDER))
    assert hosted_refresh.current(_artifact(CURRENT))
    assert hosted_refresh.current(_artifact({"analysis": ANALYSIS_VERSION + 1, "features": 1}))


def test_a_refresh_is_due_once_per_version_and_never_beside_a_live_job():
    older = _artifact(OLDER)
    assert not hosted_refresh.due(None, None)
    assert not hosted_refresh.due(_artifact(CURRENT), None)
    assert hosted_refresh.due(older, None)
    for live in ("queued", "leased", "running", "validating", "retry_scheduled", "blocked"):
        assert not hosted_refresh.due(older, _job(live)), live
    # the first analysis finished long ago: refresh it
    assert hosted_refresh.due(older, _job("succeeded", result={"bpm": 120.0}))
    # a refresh to these versions was tried, and finished or failed: the older analysis stands
    tried = {"refresh": {"to": dict(hosted_refresh.CURRENT), "result": {}}}
    for done in ("succeeded", "failed", "cancelled", "quarantined"):
        assert not hosted_refresh.due(older, _job(done, input_ref=tried)), done
    # a refresh to older versions does not count for these
    stale = {"refresh": {"to": {"analysis": ANALYSIS_VERSION, "features": 1}, "result": {}}}
    assert hosted_refresh.due(older, _job("failed", input_ref=stale))


# --- the refresh job ----------------------------------------------------------------------------


def _song() -> dict:
    return {"id": "asset-1", "sha256": sha_for(1), "duration_s": 200.0}


def test_the_refresh_keeps_the_older_beats_on_the_speculative_lane():
    base = hosted_render._analysis_spec("ws-1", _song(), None)
    older = _artifact(OLDER, key="w/ws-1/analysis/abc/attempts/a1/analysis.npz")
    first = _job(
        "succeeded",
        result={
            "bpm": 121.0,
            "camelot": "8A",
            "lufs": -9.0,
            "peak_db": -1.0,
            "audio_id": "a1:x",
            "keys": ["k"],
            "checksum": "c",
        },
    )
    made = hosted_refresh.spec(base, older, first)
    ref = made.input_ref
    assert made.lane == Lane.SPECULATIVE
    assert made.type == base.type and made.idempotency_key == base.idempotency_key
    assert ref["output"] == base.input_ref["output"]  # the same analysis, filed in place
    assert ref["objects"] == [*base.input_ref["objects"], older["keys"][0]]
    assert ref["earlier_analysis"] == {"key": older["keys"][0], "beats": "small0"}
    assert ref["refresh"] == {
        "to": dict(hosted_refresh.CURRENT),
        "result": {
            "bpm": 121.0,
            "camelot": "8A",
            "lufs": -9.0,
            "peak_db": -1.0,
            "audio_id": "a1:x",
        },
    }
    # the base job is left as it was
    assert "earlier_analysis" not in base.input_ref
    assert base.input_ref["objects"] == [base.input_ref["source_key"]]


def test_pages_read_the_first_analysis_answer_while_a_refresh_waits():
    assert hosted_refresh.result_of(None) == {}
    assert hosted_refresh.result_of(_job("succeeded", result={"bpm": 120.0})) == {"bpm": 120.0}
    waiting = _job("queued", input_ref={"refresh": {"to": {}, "result": {"bpm": 99.0}}})
    assert hosted_refresh.result_of(waiting) == {"bpm": 99.0}
    failed = _job("failed", input_ref={"refresh": {"to": {}, "result": {"camelot": "3B"}}})
    assert hosted_refresh.result_of(failed) == {"camelot": "3B"}
    assert hosted_refresh.result_of(_job("queued")) == {}


class FakeWork:
    def __init__(self, fail: bool = False):
        self.calls: list[tuple] = []
        self.fail = fail

    def submit(self, spec):
        if self.fail:
            raise RuntimeError("the queue is down")
        self.calls.append(("submit", spec))
        return "job-new", None

    def renew(self, spec, old_job_id):
        self.calls.append(("renew", spec, old_job_id))
        return "job-new", None


def test_queueing_makes_or_renews_one_job_and_never_raises():
    base = hosted_render._analysis_spec("ws-1", _song(), None)
    older = _artifact(OLDER)
    work = FakeWork()
    assert hosted_refresh.queue(work, base, older, None) is True
    assert work.calls[0][0] == "submit" and work.calls[0][1].lane == Lane.SPECULATIVE
    assert hosted_refresh.queue(work, base, older, _job("succeeded", result={})) is True
    assert work.calls[1][0] == "renew" and work.calls[1][2] == "job-1"
    assert hosted_refresh.queue(FakeWork(fail=True), base, older, None) is False


# --- the facts follow ---------------------------------------------------------------------------


def _analysis_file(path: Path, seed: int, *, tone: bool) -> Path:
    """An analysis file as the hosted worker writes it; `tone`, as it writes it now."""
    arrays, sections = arrays_for(seed, 120.0, 200.0)
    summary = {**scalars(seed, 120.0), "sections": sections, "duration": 200.0}
    summary["constant_tempo"] = int(summary.pop("constant_tempo"))
    summary.pop("key_agrees_chroma")
    bars = arrays["bar_starts"].size
    extra = {}
    if tone:
        summary["features_revision"] = FEATURES_REVISION
        extra = {
            "tone_low_bars": np.full(bars, 6.0, np.float32),
            "tone_high_bars": np.full(bars, -14.0, np.float32),
        }
    np.savez_compressed(
        path,
        beats=arrays["beats"],
        bar_starts=arrays["bar_starts"],
        raw_beats=arrays["beats"].astype(np.float32),
        raw_downbeats=arrays["beats"][::4].astype(np.float32),
        peaks=np.zeros(64, dtype=np.uint8),
        summary=np.array(json.dumps(summary)),
        **{name: arrays[name].astype(np.float16) for name in BAR_ARRAYS},
        **extra,
    )
    return path


@pytest.fixture
def world(sqlite_engine, tmp_path):
    workspace = new_id()
    files: dict[str, Path] = {}

    def read_object(key: str, destination: Path) -> Path:
        shutil.copyfile(files[key], destination)
        return destination

    return SimpleNamespace(
        engine=sqlite_engine,
        workspace=workspace,
        files=files,
        tmp=tmp_path,
        read_object=read_object,
        store=EngineStore(sqlite_engine, workspace),
        artifacts=LocalArtifactStore(tmp_path / "artifacts"),
    )


def _catalogue_song(world, seed: int) -> int:
    with transaction(world.engine, world.workspace) as conn:
        return int(
            conn.execute(
                sa.insert(local_songs)
                .values(
                    workspace_id=world.workspace,
                    content_sha256=sha_for(seed),
                    title=f"Song {seed}",
                    artist=f"Artist {seed}",
                    duration_s=200.0,
                    created_at=1.0,
                    updated_at=1.0,
                )
                .returning(local_songs.c.id)
            ).scalar_one()
        )


def _analysis_row(world, seed: int, attempt: str, versions: dict) -> str:
    """The song's hosted analysis artifact, filed under its pinned key, as the worker left it
    (replacing the one there, as a refresh does); returns its object key."""
    digest = hosted_render.analysis_hash(sha_for(seed))
    key = derived_key(world.workspace, "analysis", digest, attempt, "analysis.npz")
    provenance = build_provenance(
        inputs={"source": sha_for(seed)}, versions=versions, models={"beats": "small0"}
    )
    now = time.time()
    with transaction(world.engine, world.workspace) as conn:
        conn.execute(
            sa.delete(artifacts).where(
                artifacts.c.workspace_id == world.workspace, artifacts.c.input_hash == digest
            )
        )
        conn.execute(
            sa.insert(artifacts).values(
                id=new_id(),
                workspace_id=world.workspace,
                kind="analysis",
                input_hash=digest,
                keys=[key],
                checksum="0" * 64,
                size_bytes=1024,
                provenance=provenance,
                created_at=now,
                last_used_at=now,
            )
        )
    return key


def _implementations(world) -> list[str]:
    return [song["implementation"] for song in facts_store.measured(world.store)["songs"]]


def test_facts_kept_from_an_older_analysis_are_replaced_once_it_is_refreshed(world):
    song_id = _catalogue_song(world, 1)
    sha = sha_for(1)
    older = _analysis_row(world, 1, "attempt-1", OLDER)
    world.files[older] = _analysis_file(world.tmp / "older.npz", 1, tone=False)
    keep = lambda key: hosted_facts.keep(  # noqa: E731
        world.engine, world.workspace, [(sha, key, None)], world.read_object, world.artifacts
    )
    with flags.bound({hosted_facts.FLAG: True}):
        assert keep(older) == 1
        assert _implementations(world) == ["python-beatthis-3"]
        # the older analysis is all there is: nothing to replace the facts with yet
        assert hosted_facts.outdated(world.engine, world.store, [sha]) == {}
        assert keep(older) == 0
        # refreshed in place: the same analysis, now this code's
        newer = _analysis_row(world, 1, "attempt-2", CURRENT)
        world.files[newer] = _analysis_file(world.tmp / "newer.npz", 1, tone=True)
        assert hosted_facts.outdated(world.engine, world.store, [sha.upper()]) == {sha: song_id}
        assert keep(newer) == 1
        assert _implementations(world) == [song_facts.python_implementation()]
        with flags.bound({"render.tone_match": True}):
            song = stored_songs.load_song(world.store, world.artifacts, song_id)
        assert song.tone(0, 8) == pytest.approx((6.0, -14.0))
        # and only once
        assert hosted_facts.outdated(world.engine, world.store, [sha]) == {}
        assert keep(newer) == 0


def test_only_this_workspaces_songs_and_refreshed_analyses_count(world, sqlite_engine):
    _catalogue_song(world, 2)
    sha = sha_for(2)
    older = _analysis_row(world, 2, "attempt-1", OLDER)
    world.files[older] = _analysis_file(world.tmp / "older.npz", 2, tone=False)
    with flags.bound({hosted_facts.FLAG: True}):
        hosted_facts.keep(
            world.engine, world.workspace, [(sha, older, None)], world.read_object, world.artifacts
        )
    # another workspace's current analysis of the same bytes says nothing about this one
    other = SimpleNamespace(engine=sqlite_engine, workspace=new_id())
    _analysis_row(other, 2, "attempt-9", CURRENT)
    assert hosted_facts.outdated(world.engine, world.store, [sha]) == {}
    assert hosted_facts.outdated(world.engine, world.store, []) == {}
    assert hosted_facts.outdated(world.engine, world.store, [sha_for(9)]) == {}


def test_a_shared_copy_made_before_the_tone_bars_is_never_reused(monkeypatch):
    from selecta import hosted_analysis_cache

    now = hosted_analysis_cache.spec_version()
    monkeypatch.setattr(hosted_analysis_cache, "FEATURES_REVISION", FEATURES_REVISION - 1)
    assert hosted_analysis_cache.spec_version() != now


def test_the_worker_builds_its_core_song_with_the_tone_bars(tmp_path):
    from selecta.workers import engine_core

    path = _analysis_file(tmp_path / "one.npz", 1, tone=True)
    side = {"title": "Song 1", "artist": "Artist 1"}
    with flags.bound({"render.tone_match": True}):
        built = engine_core.song_from_facts(path, Path("one.flac"), 1, side)
    assert built.tone(0, 8) == pytest.approx((6.0, -14.0))
    off = {
        "render.tone_match": False,
        "planner.smart_routing": False,
        "planner.move_shaping": False,
    }
    with flags.bound(off):
        plain = engine_core.song_from_facts(path, Path("one.flac"), 1, side)
    assert plain.tone_low_bars is None
    older = _analysis_file(tmp_path / "older.npz", 1, tone=False)
    with flags.bound({"render.tone_match": True}):
        assert engine_core.song_from_facts(older, Path("one.flac"), 1, side).tone(0, 8) is None


# --- T-20261203-2e7b: the smaller cloud library gaps ---------------------------------------------


def test_a_song_rebuilt_from_its_analysis_keeps_the_arrays_its_facts_give(tmp_path):
    from selecta.workers import engine_core
    from selecta.workers.analysis_file import song_from_analysis

    path = _analysis_file(tmp_path / "one.npz", 1, tone=True)
    side = {"title": "Song 1", "artist": "Artist 1"}
    with flags.bound({"render.tone_match": True}):
        built = song_from_analysis(path, Path("one.flac"), 1, side)
        facts = engine_core.song_from_facts(path, Path("one.flac"), 1, side)
    assert built.tone(0, 8) == pytest.approx((6.0, -14.0)) == facts.tone(0, 8)
    off = {
        "render.tone_match": False,
        "planner.smart_routing": False,
        "planner.move_shaping": False,
    }
    with flags.bound(off):
        assert song_from_analysis(path, Path("one.flac"), 1, side).tone_low_bars is None


def test_a_shared_analysis_hit_keeps_the_songs_audio_id(tmp_path):
    import hashlib

    from selecta.workers import engine_handlers

    shared = _analysis_file(tmp_path / "shared.npz", 1, tone=True)
    audio_id = "a1:" + "ab" * 32
    hit = {
        "shared_key": "shared/analysis/k",
        "blob_sha256": hashlib.sha256(shared.read_bytes()).hexdigest(),
        "audio_id": audio_id,
    }
    song = {"id": "asset7", "sha256": sha_for(7), "duration_s": 200.0}
    spec = hosted_render._analysis_spec("ws1", song, None, shared_hit=hit)
    assert spec.input_ref["shared_analysis"]["audio_id"] == audio_id
    plain = hosted_render._analysis_spec("ws1", song, None, shared_hit={**hit, "audio_id": None})
    assert "audio_id" not in plain.input_ref["shared_analysis"]
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    class Opened:
        def __enter__(self):
            return shared

        def __exit__(self, *_):
            return False

    ctx = SimpleNamespace(
        scratch=scratch,
        check_in=lambda: None,
        progress=lambda *_: None,
        open_input=lambda _key: Opened(),
        publish=lambda *_args, **_kwargs: SimpleNamespace(keys=["k"], checksum="c"),
    )
    tools = SimpleNamespace(beats=SimpleNamespace(checkpoint="small0"))
    found = engine_handlers.analyse(
        SimpleNamespace(input_ref=spec.input_ref), ctx, analysers=lambda: tools
    )
    assert found["reused_shared_analysis"] is True and found["audio_id"] == audio_id
    # which a plan reads as an analysis of the song's own file would give it
    assert hosted_refresh.result_of({"result": found}).get("audio_id") == audio_id


def test_the_older_seam_path_stops_trying_moves_once_its_budget_is_spent(monkeypatch):
    from selecta.planner import choose
    from selecta.workers import engine_seams

    def never(*_args):
        raise AssertionError("no move is tried past the deadline")

    cut = SimpleNamespace(
        rendered="cut", report=SimpleNamespace(passed=True), candidate=SimpleNamespace(reasons=())
    )
    monkeypatch.setattr(engine_seams, "_render_move", never)
    monkeypatch.setattr(choose, "choose_transition", lambda *_args, **_kwargs: cut)
    a, b = SimpleNamespace(id=1), SimpleNamespace(id=2)
    take = engine_seams.best_seam(a, b, deadline=time.monotonic() - 1.0)
    assert take.move == "cut_on_one" and take.rendered == "cut" and take.fell_back
    assert take.tried and {attempt["why"] for attempt in take.tried} == {engine_seams.OUT_OF_TIME}
