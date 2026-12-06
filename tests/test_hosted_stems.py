"""Hosted seams that split stems (`cloud.hosted_stems`, T-20261126-fdde).

- The server marks a planner-core seam's mix context (`hosted_stems.with_stems`), so the
  seam's hash is its own and the job's context and the worker's hash agree.
- The worker then runs the planner core with `analysis.vocal_sense` on: a song without lyrics
  can earn a long blend, and the audit hears the stretches it placed, split with Spleeter in
  this process (`stems.separate_window` in cloud mode). A vocal ride or intertwined stems asked
  for by name is made by the Desktop's seam maker first.
- The last test is the to-do's own check, two songs without lyrics through the real seam
  handler, Spleeter and audit; it runs where Deezer's archive is on the machine.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from brain_helpers import song_info

from selecta import flags, hosted_render, hosted_stems
from selecta.config import ANALYSIS_KEY_VERSION, Settings
from selecta.scheduling.policy import Lane
from selecta.seam_kinds import RENDER_VERSION, CannotRender
from selecta.workers import engine_core

WORKSPACE = "ws-stems"
A = {"id": "asset-a", "sha256": "a" * 64, "display_name": "Artist - One", "analysis_key": "ka"}
B = {"id": "asset-b", "sha256": "b" * 64, "display_name": "Artist - Two", "analysis_key": "kb"}
ON = {"cloud.hosted_stems": True, "stems": True}


def _worker_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def test_a_core_seam_is_marked_only_with_hosted_stems_on_and_both_sides_hash_it_alike():
    with flags.bound({**ON, "cloud.hosted_stems": False}):
        assert hosted_stems.with_stems(None) is None
        assert hosted_stems.with_stems({"leave_after": 40.0}) == {"leave_after": 40.0}
    with flags.bound(ON):
        assert hosted_stems.hosted_stems_on()
        ctx = hosted_stems.with_stems({"leave_after": 40.0})
    assert ctx == {"leave_after": 40.0, "stems": hosted_stems.MARK_VERSION}
    assert hosted_stems.stems_marked(ctx) and not hosted_stems.stems_marked({"stems": 99})
    facts = {"a" * 64: {"correction": None, "lyric": None},
             "b" * 64: {"correction": None, "lyric": None}}
    core, pair = hosted_render._core_part(facts, A, B, ctx)
    spec = hosted_render._seam_spec(WORKSPACE, A, B, None, Lane.STANDARD, None, pair, ctx)
    ref = spec.input_ref
    assert ref["mix_context"] == ctx
    # the worker hashes with the craft and tone the job carries (engine_handlers)
    worker = _worker_hash({"a": "a" * 64, "b": "b" * 64, "style": None,
                           "analysis": ANALYSIS_KEY_VERSION, "render": RENDER_VERSION,
                           **engine_core.hash_part(ref["a"], ref["b"], ref["mix_context"],
                                                   ref.get("craft", ""), ref.get("tone", ""))})
    assert ref["output"]["input_hash"] == worker == hosted_render.seam_hash(
        "a" * 64, "b" * 64, None, core)
    # a seam made with stems never shares a hash with one made without
    assert hosted_render._core_part(facts, A, B, {"leave_after": 40.0})[0] != core


def test_the_licence_register_can_hold_hosted_stems_off(monkeypatch):
    from selecta.modes import models

    monkeypatch.setattr(models, "register", lambda: {"spleeter.4stems": "review"})
    with flags.bound(ON):
        assert not hosted_stems.hosted_stems_on()
        assert hosted_stems.with_stems({"a": 1}) == {"a": 1}


@pytest.fixture
def fake_studio(monkeypatch):
    """The planner's render and audit replaced by stand-ins, and what each take heard."""
    import selecta.planner.choose as choose

    taken: list = []
    sensing: list[bool] = []

    def render(script, _cache):
        taken.append(script)
        return SimpleNamespace(script=script, seconds=10.0, audio=None)

    def audit(_rendered):
        from selecta.planner_core.moves import sense_on

        sensing.append(sense_on())
        return SimpleNamespace(passed=True, failures=[], checks=[])

    monkeypatch.setattr(choose, "render", render)
    monkeypatch.setattr(choose, "audit", audit)
    return SimpleNamespace(taken=taken, sensing=sensing)


def _pair():
    return (song_info(1, 1, title="One", artist="A"), song_info(2, 2, title="Two", artist="B"))


def _ranked(a, b, sense: bool):
    from selecta.planner.choose import enumerate_candidates

    with flags.bound({"analysis.vocal_sense": sense, "stems": True}):
        return enumerate_candidates(a, b)


def test_with_stems_the_core_hears_voices_and_a_song_without_lyrics_can_earn_a_long_blend(
        fake_studio):
    a, b = _pair()
    assert not a.vocals_known and not b.vocals_known
    deaf, hearing = _ranked(a, b, False), _ranked(a, b, True)
    long_blend = [c for c in hearing if c.recipe.beatmatched and c.bars > 4
                  and b.section_label_at(c.entry_cue.bar) != "intro"]
    assert long_blend and not [c for c in deaf if c.recipe.beatmatched and c.bars > 4
                               and b.section_label_at(c.entry_cue.bar) != "intro"]
    with flags.bound({"stems": True}):
        take = engine_core.core_seam(a, b, stems=True)
    assert take.move == hearing[0].recipe.name and fake_studio.sensing == [True]
    assert "vocal_ride" not in take.skipped and "stem_intertwine" not in take.skipped
    assert "word_blend" in take.skipped
    unmarked = engine_core.core_seam(a, b)
    assert fake_studio.sensing[-1] is False and "vocal_ride" in unmarked.skipped


def test_a_stem_move_asked_for_is_made_by_the_seam_maker_and_the_core_plays_when_it_cannot(
        fake_studio, monkeypatch):
    import selecta.seam_making as making

    a, b = _pair()
    asked: list = []

    def made(settings, aligner, request, *_):
        asked.append((request.move, request.leave_after, aligner))
        report = SimpleNamespace(passed=True, failures=[], checks=[])
        return SimpleNamespace(script=None, seconds=12.0), report, "rides B's band"

    monkeypatch.setattr(making, "_stem_render", made)
    with flags.bound({"stems": True}):
        take = engine_core.core_seam(a, b, "stem_intertwine", stems=True, leave_after=50.0)
    assert take.move == "stem_intertwine" and take.why == "rides B's band" and not take.fell_back
    assert asked == [("stem_intertwine", 50.0, None)] and fake_studio.taken == []

    def cannot(*_):
        raise CannotRender("A isn't singing enough near a place it could finish.")

    monkeypatch.setattr(making, "_stem_render", cannot)
    with flags.bound({"stems": True}):
        take = engine_core.core_seam(a, b, "vocal_ride", stems=True)
    assert take.move != "vocal_ride" and fake_studio.taken
    assert take.tried[0] == {"move": "vocal_ride",
                             "why": "A isn't singing enough near a place it could finish."}
    # unmarked, a stem move is never tried
    monkeypatch.setattr(making, "_stem_render", lambda *_: pytest.fail("tried without stems"))
    engine_core.core_seam(a, b, "vocal_ride")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_in_cloud_mode_a_stems_window_is_split_with_spleeter_never_demucs(tmp_path, monkeypatch):
    from selecta import stems
    from selecta.separator import spleeter

    t = np.arange(4 * 44_100) / 44_100
    song = tmp_path / "song.wav"
    sf.write(song, np.stack([0.3 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), 44_100)
    split: list[int] = []

    def quarters(audio, *, check_in=None):
        split.append(audio.shape[0])
        return spleeter.Separation({name: audio / 4 for name in spleeter.STEMS})

    monkeypatch.setattr(spleeter, "separate", quarters)
    monkeypatch.setattr(stems, "run_demucs", lambda *_: pytest.fail("Demucs ran in Cloud"))
    monkeypatch.setenv("SELECTA_MODE", "cloud")
    settings = Settings(home=tmp_path / "home")
    with flags.bound({"stems": True}):
        window = stems.separate_window(settings, song, 1.0, 2.0)
        again = stems.separate_window(settings, song, 1.0, 2.0)
    assert window == again and split == [2 * 44_100]  # the second came from the cache
    voice, rate = sf.read(window.vocals, dtype="float32")
    assert rate == 44_100 and voice.shape == (2 * 44_100, 2)
    total = sum(sf.read(path, dtype="float32")[0] for path in dataclasses.astuple(window))
    excerpt = 0.3 * np.sin(2 * np.pi * 220 * (np.arange(2 * 44_100) / 44_100 + 1.0))
    assert np.abs(total[:, 0] - excerpt).max() < 1e-3
    monkeypatch.setenv("SELECTA_MODE", "local")
    monkeypatch.setattr(stems, "run_demucs", lambda *_: (_ for _ in ()).throw(RuntimeError("x")))
    with flags.bound({"stems": True}), pytest.raises(RuntimeError):
        stems.separate_window(settings, song, 1.0, 2.0)  # a Demucs window is a key of its own


def _archive() -> Path:
    import os

    from selecta.separator import spleeter

    home = os.environ.get("TORCH_HOME")
    return (Path(home).parent if home else Path.home() / ".cache") / spleeter.LOCK_PATH


@pytest.mark.skipif(shutil.which("ffmpeg") is None or not _archive().is_file(),
                    reason="needs ffmpeg and Deezer's 4stems archive on this machine")
def test_two_songs_without_lyrics_get_a_long_blend_that_passes_with_real_stems(
        tmp_path, monkeypatch):
    """The to-do's own check: no lyrics, the real seam handler, Spleeter and the audit."""
    from synth import SR, make_track
    from test_cloud_engine_handlers import KnownBeats, _ctx, _job

    from selecta.analysis.pipeline import Analysers
    from selecta.storage.artifacts import LocalArtifactStore
    from selecta.storage.keys import original_key
    from selecta.workers import engine_handlers

    monkeypatch.setenv("SELECTA_HOME", str(tmp_path / "selecta-home"))
    store = LocalArtifactStore(tmp_path / "home")
    tracks = [make_track(bpm=120, bars=72, seed=1), make_track(bpm=120, bars=76, seed=2)]
    run = engine_handlers.handlers(analysers=lambda: Analysers(KnownBeats(tracks), None))
    sides = []
    for number, track in enumerate(tracks):
        wav = tmp_path / f"song{number}.wav"
        sf.write(wav, track.audio, SR, subtype="PCM_16")
        key = original_key("ws-a", f"asset-{number}")
        _, sha = store.publish(key, wav)
        job = _job("analyse.song", {"source_sha256": sha, "source_key": key})
        result = run["analyse.song"](job, _ctx(store, tmp_path, job, f"a{number}"))
        sides.append({"source_sha256": sha, "source_key": key,
                      "analysis_key": result["keys"][0], "title": f"Synth {number}",
                      "facts": {"correction": None, "lyric": None}})
    monkeypatch.setenv("SELECTA_MODE", "cloud")
    ref = {"a": sides[0], "b": sides[1], "brain": engine_core.MARK,
           "mix_context": {"stems": hosted_stems.MARK_VERSION}}
    job = _job("seam.render", ref)
    with flags.bound({**ON, "cloud.hosted_brain": True}):
        result = run["seam.render"](job, _ctx(store, tmp_path, job, "seam"))
    singing = [check for check in result["checks"] if check["name"] == "vocal overlap"]
    assert result["audit_passed"] and not result["fell_back"]
    assert result["move"] in {"bass_swap_blend", "filter_sweep", "loop_room", "tempo_bridge"}
    assert result["seconds"] >= 16.0  # at least 8 bars at 120 BPM
    # the audit heard the bars it placed, split with Spleeter here
    assert singing and singing[0]["passed"]
    assert singing[0]["detail"] == "measured from the separated voice"
    windows = list((tmp_path / "selecta-home" / "stems").glob("*/window.json"))
    assert len(windows) == 2
