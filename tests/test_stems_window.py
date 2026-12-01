"""The hosted `stems.window` handler (T-20261126-fdde, `workers.stems_window`).

A stored synthetic song goes through the real job context and a local artifact store with real
ffmpeg; the separator is injected (a fixed split) so no weights are needed. Spleeter itself is
covered by tests/test_separator_spleeter.py and tools/spleeter_onnx_export.py.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from selecta.storage.artifacts import LocalArtifactStore
from selecta.storage.keys import original_key
from selecta.work.catalogue import lookup
from selecta.work.model import Job
from selecta.workers import cloud, engine_handlers, stems_window
from selecta.workers.context import AttemptSignals, InputInvalid, JobContext

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

WS = "ws-a"
SR = 44_100


def _job(ref: dict) -> Job:
    return Job(
        id="job-stems", workspace_id=WS, type="stems.window", pool="gpu", lane="standard",
        base_lane="standard", urgency=5, base_urgency=5, state="running", input_ref=ref,
        est_cost_s=1.0, max_attempts=6, max_run_s=600.0, created_at=0.0, updated_at=0.0,
    )


def _ctx(store, tmp_path: Path, job: Job, attempt: str) -> JobContext:
    scratch = tmp_path / f"scratch-{attempt}"
    scratch.mkdir()
    return JobContext(
        job, attempt, 1, scratch, AttemptSignals(), lambda *_: None, artifact_store=store
    )


@dataclass
class Split:
    stems: dict
    implementation: str = "test-split"


def voice_then_band(mix: np.ndarray, *, check_in=None) -> Split:
    """The window's first two seconds are 'voice', the rest is 'band' (other)."""
    if check_in:
        check_in()
    vocals = np.zeros_like(mix)
    vocals[: 2 * SR] = mix[: 2 * SR]
    silent = np.zeros_like(mix)
    return Split({"vocals": vocals, "drums": silent, "bass": silent, "other": mix - vocals})


@pytest.fixture
def song(tmp_path):
    store = LocalArtifactStore(tmp_path / "home")
    t = np.arange(10 * SR) / SR
    audio = np.stack([0.3 * np.sin(2 * np.pi * 220 * t), 0.3 * np.sin(2 * np.pi * 330 * t)], axis=1)
    wav = tmp_path / "song.wav"
    sf.write(wav, audio.astype(np.float32), SR, subtype="PCM_16")
    key = original_key(WS, "asset-1")
    _, sha = store.publish(key, wav)
    return store, tmp_path, sha, key


def _run(song, ref: dict, attempt: str = "attempt-1", separate=voice_then_band):
    store, tmp_path, *_ = song
    job = _job(ref)
    ctx = _ctx(store, tmp_path, job, attempt)
    return stems_window.separate_window(job, ctx, separate=separate), ctx


def test_a_window_is_published_as_four_stems_that_add_up_to_it_with_its_singing(song):
    store, _, sha, key = song
    ref = {"source_sha256": sha, "source_key": key, "start": 3.0, "duration": 4.0,
           "model": "spleeter.4stems",
           "output": {"kind": "stems", "input_hash": stems_window.window_hash(sha, 3, 4)}}
    result, ctx = _run(song, ref)
    digest = stems_window.window_hash(sha, 3.0, 4.0)
    assert result["input_hash"] == digest and result["seconds"] == 4.0
    assert set(result["keys"]) == set(stems_window.NAMES) == set(result["checksums"])
    outputs = ctx.artifacts.outputs
    assert [output.kind for output in outputs] == ["stems"] * 4
    assert {output.input_hash for output in outputs} == {digest}
    assert outputs[0].provenance["models"] == {"stems": "spleeter.4stems"}
    assert outputs[0].provenance["inputs"] == {"source": sha}
    assert outputs[0].provenance["settings"]["implementation"] == "test-split"
    total = None
    for name in stems_window.NAMES:
        with store.open_input(result["keys"][name]) as path:
            info = sf.info(str(path))
            assert (info.samplerate, info.channels, info.subtype) == (SR, 2, "PCM_24")
            assert info.frames == 4 * SR
            audio, _ = sf.read(str(path), dtype="float64")
        total = audio if total is None else total + audio
    t = (np.arange(4 * SR) + 3 * SR) / SR
    window = np.stack([0.3 * np.sin(2 * np.pi * 220 * t), 0.3 * np.sin(2 * np.pi * 330 * t)],
                      axis=1)
    assert np.abs(total - window).max() < 2e-4  # 16-bit original, 24-bit stems
    # the voice sang for the window's first two seconds: 3 s to 5 s in song time
    [[begin, end]] = result["singing_spans"]
    assert begin == pytest.approx(3.0, abs=0.06) and end == pytest.approx(5.0, abs=0.06)


def test_a_window_past_the_end_is_cut_to_the_song_and_one_after_it_is_refused(song):
    _, _, sha, key = song
    result, _ = _run(song, {"source_sha256": sha, "source_key": key, "start": 8.0, "duration": 4.0})
    assert result["seconds"] == pytest.approx(2.0, abs=0.01)
    with pytest.raises(InputInvalid, match="after the song ends"):
        _run(song, {"source_sha256": sha, "source_key": key, "start": 11.0, "duration": 4.0},
             attempt="attempt-2")


@pytest.mark.parametrize(("change", "match"), [
    ({"model": "demucs.htdemucs"}, "spleeter.4stems only"),
    ({"duration": 47.0}, "up to 46 s"),
    ({"duration": 0}, "up to 46 s"),
    ({"start": -1.0}, "0 s or later"),
    ({"start": "soon"}, "number of seconds"),
    ({"source_sha256": "abc"}, "SHA-256"),
    ({"output": {"kind": "stems", "input_hash": "0" * 64}}, "doesn't match its window"),
])
def test_a_malformed_window_is_refused_before_any_work(song, change, match):
    _, _, sha, key = song
    calls = []
    ref = {"source_sha256": sha, "source_key": key, "start": 1.0, "duration": 4.0, **change}
    with pytest.raises(InputInvalid, match=match):
        _run(song, ref, separate=lambda mix, **_: calls.append(mix))
    assert calls == []


def test_cloud_mode_refuses_a_model_the_register_does_not_allow_before_reading_the_song(
        song, monkeypatch):
    from selecta.modes import models

    _, _, sha, key = song
    monkeypatch.setenv("SELECTA_MODE", "cloud")
    monkeypatch.setattr(models, "register", lambda: {"spleeter.4stems": "review"})
    monkeypatch.setattr(engine_handlers, "_fetch", lambda *_: pytest.fail("the song was read"))
    with pytest.raises(InputInvalid, match="spleeter.4stems"):
        _run(song, {"source_sha256": sha, "source_key": key, "start": 1.0, "duration": 4.0})


def test_the_hash_is_the_one_the_server_asks_for_whatever_the_number_type():
    sha = "ab" * 32
    assert stems_window.window_hash(sha, 3, 4) == stems_window.window_hash(sha.upper(), 3.0, 4.0004)
    assert stems_window.window_hash(sha, 3, 4) != stems_window.window_hash(sha, 3, 5)


def test_the_gpu_pool_registers_the_handler_behind_its_flag():
    assert "stems.window" in engine_handlers.handlers(ffmpeg="ffmpeg")
    assert set(cloud.handlers_for("gpu", "ffmpeg")) == {"stems.window"}
    assert lookup("stems.window").flag_id == "cloud.hosted_stems"
