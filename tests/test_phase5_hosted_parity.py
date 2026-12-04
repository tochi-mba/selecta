"""Phase 5 regression tests: hosted transition & render parity + Transition Inspector fidelity."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import sqlalchemy as sa
from brain_helpers import sha_for, song_info
from cloud_helpers import grant_hosted_media

from selecta import flags, hosted_brain, hosted_pairs, hosted_render
from selecta.admin.state import DbWorkControls
from selecta.business.weight import business_policy
from selecta.engine_store import EngineStore
from selecta.engine_store import seams as stored_seams
from selecta.engine_store.hosted_seams import worker_seam_key
from selecta.identity.schema import users, workspaces
from selecta.local_media.schema import local_songs
from selecta.persistence import make_engine, migrate, new_id, transaction
from selecta.planner.choose import enumerate_candidates
from selecta.storage.artifacts import Buckets
from selecta.storage.keys import derived_key, original_key
from selecta.storage.schema import assets
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.schema import artifacts, jobs
from selecta.work.store import JobStore
from selecta.workers import engine_core


class _Objects:
    def presign_get(self, bucket, key, _ttl, *_rest, **_kw):
        return f"https://objects.test/{bucket}/{key}"


def test_unlyriced_hosted_pair_allows_safe_outro_intro_blend_but_blocks_midsong():
    a = song_info(1, 1, title="One", artist="A")
    b = song_info(2, 2, title="Two", artist="B")
    assert not a.vocals_known and not b.vocals_known

    with flags.bound({"analysis.vocal_sense": False}):
        ranked = enumerate_candidates(a, b)

    long_blends = [c for c in ranked if c.recipe.beatmatched and c.bars >= 8]
    assert long_blends, "Hosted pair without lyrics must still get 8+ bar outro->intro blends"
    assert any(c.recipe.name in ("bass_swap_blend", "filter_sweep") for c in long_blends)
    for c in long_blends:
        assert (
            c.entry_cue.kind in ("song start", "intro")
            or b.section_label_at(c.entry_cue.bar) == "intro"
        )
        exit_label = a.section_label_at(max(c.exit_cue.bar - 1, 0))
        # the late structural exit's floor: 60% of A with planner.smart_routing (on by
        # default), 65% without (planner_core.choose, the outro to intro rule)
        late = 0.60 if flags.on("planner.smart_routing") else 0.65
        assert (
            c.exit_cue.kind == "outro"
            or exit_label in ("outro", "break")
            or c.exit_cue.time >= a.duration * late
        )


def test_used_moves_and_ratings_preferences_steer_candidate_ranking():
    a = song_info(1, 1, title="One", artist="A")
    b = song_info(2, 2, title="Two", artist="B")

    with flags.bound({"analysis.vocal_sense": False}):
        baseline = enumerate_candidates(a, b)
        top_move = baseline[0].recipe.name

        penalized = enumerate_candidates(a, b, used_moves={top_move: 4})
        base_score = next(c.score for c in baseline if c.recipe.name == top_move)
        pen_score = next(c.score for c in penalized if c.recipe.name == top_move)
        assert pen_score < base_score

        avoided = enumerate_candidates(a, b, avoid_moves={top_move})
        assert all(c.recipe.name != top_move for c in avoided)

        alt_move = next(c.recipe.name for c in baseline if c.recipe.name != top_move)
        boosted = enumerate_candidates(a, b, preferred_moves={alt_move})
        alt_base = next(c.score for c in baseline if c.recipe.name == alt_move)
        alt_boosted = next(c.score for c in boosted if c.recipe.name == alt_move)
        assert alt_boosted > alt_base


def test_leave_after_prevents_cue_overlap_in_core_seam(monkeypatch):
    import selecta.planner.choose as choose

    seen_scripts = []

    def fake_render(script, _cache):
        seen_scripts.append(script)
        return SimpleNamespace(script=script, seconds=8.0, audio=None)

    def fake_audit(_rendered):
        return SimpleNamespace(passed=True, failures=[], checks=[])

    monkeypatch.setattr(choose, "render", fake_render)
    monkeypatch.setattr(choose, "audit", fake_audit)

    a = song_info(1, 1, title="One", artist="A")
    b = song_info(2, 2, title="Two", artist="B")
    take = engine_core.core_seam(a, b, leave_after=120.0)
    assert seen_scripts
    assert take.rendered.script.a_source_start >= 100.0


def test_worker_gain_db_matches_hosted_render_gain_db():
    samples = [
        (-9.5, -0.3),
        (-14.0, -2.0),
        (-45.0, -40.0),  # hits +24 dB upper clamp
        (50.0, 20.0),    # hits -60 dB lower clamp
        (-11.3333, -1.7777),
    ]
    for loudness in samples:
        assert hosted_pairs.worker_gain_db(loudness) == hosted_render.gain_db(loudness)
    assert hosted_pairs.worker_gain_db(None) is None
    assert hosted_pairs.worker_gain_db((float("-inf"), float("-inf"))) is None


def test_keep_seams_persists_full_inspector_metadata_and_pair_preferences(sqlite_engine):
    ws = new_id()
    store = EngineStore(sqlite_engine, ws)
    with transaction(sqlite_engine, ws) as conn:
        for seed in (1, 2):
            conn.execute(
                sa.insert(local_songs).values(
                    workspace_id=ws,
                    content_sha256=sha_for(seed),
                    title=f"Song {seed}",
                    artist=f"Artist {seed}",
                    genre="Afrobeats",
                    duration_s=200.0,
                    created_at=1.0,
                    updated_at=1.0,
                )
            )
    digest = "ab" * 32
    row = {
        "attempt_id": None,
        "checksum": "cc" * 32,
        "provenance": {
            "settings": {
                "move": "bass_swap_blend",
                "passed": True,
                "fell_back": False,
                "switch_at": 7.5,
                "why": "clean 8-bar outro into intro blend",
                "tried": [{"move": "filter_sweep", "why": "level_step"}],
                "checks": [
                    {
                        "name": "beat_alignment",
                        "passed": True,
                        "value": 0.004,
                        "limit": 0.025,
                        "unit": "s",
                        "detail": "locked on bar 1",
                    }
                ],
                "cues": {"a_source_start": 152.0, "b_source_end": 16.0, "seconds": 16.0},
            }
        },
    }
    item = {"a_sha256": sha_for(1), "b_sha256": sha_for(2), "digest": digest, "row": row}
    assert hosted_brain.keep_seams(sqlite_engine, ws, [item]) == 1

    key = worker_seam_key(digest)
    rec = stored_seams.record_of(store, key)
    assert rec is not None
    assert rec["why"] == "clean 8-bar outro into intro blend"
    assert rec["tried"] == [{"move": "filter_sweep", "why": "level_step"}]
    assert rec["checks"][0]["unit"] == "s"
    assert rec["checks"][0]["detail"] == "locked on bar 1"
    assert rec["switch_at"] == 7.5

    # Rating the seam feeds pair_preferences for future hosted renders
    stored_seams.rate(store, key, "bad", rated_by="user-parity")
    prefs = hosted_brain.pair_preferences(sqlite_engine, ws, [(sha_for(1), sha_for(2))])
    assert prefs[(sha_for(1), sha_for(2))] == {"avoid_moves": ["bass_swap_blend"]}


def test_mix_state_forwards_genre_and_mix_context_to_core_seam_jobs(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'parity.sqlite'}")
    migrate.upgrade(engine)
    ws, user = "ws-parity", "user-parity"
    with transaction(engine) as conn:
        conn.execute(
            users.insert().values(
                id=user, auth_subject=f"auth|{user}", email_verified=True,
                timezone="UTC", age_confirmed=True, created_at=0.0,
            )
        )
        conn.execute(
            workspaces.insert().values(
                id=ws, name="Parity", kind="personal", owner_user_id=user, created_at=0.0,
            )
        )
    grant_hosted_media(engine)
    work = hosted_render.Work(
        JobStore(
            engine, business_policy(),
            entitlements=CloudJobEntitlements(engine), controls=DbWorkControls(),
        )
    )

    shas = {n: hashlib.sha256(f"parity-{n}".encode()).hexdigest() for n in ("a", "b", "c")}
    with transaction(engine, ws) as conn:
        for idx, name in enumerate(("a", "b", "c"), start=1):
            aid = f"asset-{name}"
            conn.execute(
                assets.insert().values(
                    id=aid, workspace_id=ws, original_key=original_key(ws, aid),
                    size=1000 + idx, sha256=shas[name], format="flac", duration_s=180.0,
                    sample_rate=44_100, channels=2, created_at=float(idx),
                )
            )
            conn.execute(
                local_songs.insert().values(
                    workspace_id=ws, content_sha256=shas[name], title=f"Track {name}",
                    artist="DJ", genre="House", duration_s=180.0, created_at=1.0, updated_at=1.0,
                )
            )
    hosted_render.prepare_songs(
        engine, work, ws, ["asset-a", "asset-b", "asset-c"], created_by=user
    )
    with transaction(engine, ws) as conn:
        for name in ("a", "b", "c"):
            digest = hosted_render.analysis_hash(shas[name])
            conn.execute(
                artifacts.insert().values(
                    id=f"art-an-{name}", workspace_id=ws, kind="analysis", input_hash=digest,
                    keys=[derived_key(ws, "analysis", digest, "att-1", "analysis.npz")],
                    checksum="a" * 64, size_bytes=10, provenance={},
                    created_at=1.0, last_used_at=1.0,
                )
            )
            conn.execute(
                jobs.update()
                .where(jobs.c.type == "analyse.song", jobs.c.idempotency_key == digest)
                .values(
                    state="succeeded",
                    result={"lufs": -10.0, "peak_db": -1.0, "bpm": 124.0},
                    finished_at=2.0,
                )
            )

    order_ab = [
        {"asset_id": "asset-a", "move": None},
        {"asset_id": "asset-b", "move": None},
    ]
    order_abc = [*order_ab, {"asset_id": "asset-c", "move": None}]
    # planner.mix_variety: each hand-off hears the transitions before it (C3); the flag is part
    # of every seam's key (its craft), so it is on from the first ask
    with flags.bound({"cloud.hosted_brain": True, "planner.mix_variety": True}):
        # First pass queues a->b; genre is attached on both sides
        hosted_render.mix_state(
            engine, work, ws, order_ab, client=_Objects(), buckets=Buckets(), created_by=user
        )
        with engine.connect() as conn:
            seam_jobs = list(
                conn.execute(
                    sa.select(jobs.c.idempotency_key, jobs.c.input_ref).where(
                        jobs.c.type == "seam.render"
                    )
                )
            )
        assert len(seam_jobs) == 1
        assert seam_jobs[0].input_ref["a"]["genre"] == "House"
        assert seam_jobs[0].input_ref["b"]["genre"] == "House"

        # Mark first seam (a->b) ready with a late b_source_end=64.0 and move=bass_swap_blend
        first_digest = seam_jobs[0].idempotency_key.removeprefix("hosted-seam:")
        with transaction(engine, ws) as conn:
            conn.execute(
                artifacts.insert().values(
                    id="art-seam-0", workspace_id=ws, kind="seam", input_hash=first_digest,
                    keys=[derived_key(ws, "seam", first_digest, "att-1", "seam.flac")],
                    checksum="e" * 64, size_bytes=10,
                    provenance={
                        "settings": {
                            "move": "bass_swap_blend",
                            "passed": True,
                            "cues": {
                                "a_source_start": 140.0,
                                "b_source_end": 64.0,
                                "seconds": 16.0,
                            },
                        }
                    },
                    created_at=2.0, last_used_at=2.0,
                )
            )
            conn.execute(
                jobs.update()
                .where(jobs.c.idempotency_key == f"hosted-seam:{first_digest}")
                .values(state="succeeded", result={"move": "bass_swap_blend", "audit_passed": True})
            )

        def bc_jobs():
            with engine.connect() as conn:
                return [
                    row.input_ref
                    for row in conn.execute(
                        sa.select(jobs.c.input_ref).where(jobs.c.type == "seam.render")
                    )
                    if row.input_ref["a"]["source_sha256"] == shas["b"]
                ]

        def mix_abc():
            hosted_render.mix_state(
                engine, work, ws, order_abc, client=_Objects(), buckets=Buckets(),
                created_by=user,
            )

        # Extending the mix with c asks for b->c as the player does (hosted_context.ask, C1):
        # without leave_after, with the mix so far (a->b ready, its move, when it played)
        mix_abc()
        [asked] = bc_jobs()
        context = asked["mix_context"]
        assert "leave_after" not in context
        assert context["used_moves"] == {"bass_swap_blend": 1}
        assert context["recent_moves"] == ["bass_swap_blend"]
        assert context["played"] == [
            {"move": "bass_swap_blend", "techniques": ["bass_swap_blend"], "at": 180}
        ]
        assert context["at"] == 360

        # b->c's answer leaves B at 30 s, inside a->b (which hands over at 64 s): it is asked
        # again with leave_after=64.0, and the first answer is never played
        bc_digest = asked["output"]["input_hash"]
        with transaction(engine, ws) as conn:
            conn.execute(
                artifacts.insert().values(
                    id="art-seam-1", workspace_id=ws, kind="seam", input_hash=bc_digest,
                    keys=[derived_key(ws, "seam", bc_digest, "att-1", "seam.flac")],
                    checksum="f" * 64, size_bytes=10,
                    provenance={
                        "settings": {
                            "move": "echo_out",
                            "passed": True,
                            "cues": {
                                "a_source_start": 30.0,
                                "b_source_end": 8.0,
                                "seconds": 8.0,
                            },
                        }
                    },
                    created_at=3.0, last_used_at=3.0,
                )
            )
            conn.execute(
                jobs.update()
                .where(jobs.c.idempotency_key == f"hosted-seam:{bc_digest}")
                .values(state="succeeded", result={"move": "echo_out", "audit_passed": True})
            )
        mix_abc()
        again = [ref for ref in bc_jobs() if ref["output"]["input_hash"] != bc_digest]
        assert len(again) == 1
        assert again[0]["mix_context"]["leave_after"] == 64.0
        assert again[0]["mix_context"]["used_moves"] == {"bass_swap_blend": 1}
    engine.dispose()
