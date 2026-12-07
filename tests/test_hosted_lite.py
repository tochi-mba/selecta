"""Compressed copies for phones (`cloud.data_saver`, T-20261125-5dc9, `selecta.hosted_lite`).

A real ffmpeg (installed on CI) makes a copy of a generated song and decodes it back: the copy
keeps its source's length and sample positions, so a song's copy meets its clip's copy where the
lossless files do. A hand-off asked with `lite` names each copy beside its lossless file, and
asks for the ones not made yet; asked without it, or with the flag off, the answer is as before.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
import sqlalchemy as sa
from support.cloud_runner_audio import Context, job
from support.cloud_tenant_isolation import (
    ALICE,
    _auth,
    fixture_world,  # noqa: F401
)
from support.hosted_pairs import (
    USER,
    WS,
    Objects,
    add_song,
    analysed,
    played,
    seam_jobs,
    seam_made,
    sha,
)
from support.hosted_pairs import ask as ask_pair
from support.hosted_pairs import make_world as pairs_world
from support.hosted_seams_route import _alice_pair

from selecta import flags, hosted_lite
from selecta.storage.artifacts import Buckets
from selecta.storage.derived_gc import PLAYBACK_KINDS
from selecta.storage.keys import derived_key, original_key
from selecta.work import catalogue, provenance
from selecta.work.schema import artifacts, jobs
from selecta.workers import audio_handlers, cloud
from selecta.workers.context import InputInvalid

FFMPEG = shutil.which("ffmpeg")
RATE = 44_100


def song(path: Path, frames: int) -> np.ndarray:
    """A 44.1 kHz stereo WAV: silence, then a tone, then noise over it, so a shift shows."""
    at = np.arange(frames) / RATE
    noise = np.random.default_rng(7).standard_normal(frames)
    left = 0.3 * np.sin(2 * np.pi * 440 * at) * (at > 0.4) + 0.05 * noise * (at > 0.8)
    both = np.stack([left, 0.8 * left], axis=1)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes((both * 32_767).astype("<i2").tobytes())
    return both[:, 0]


def decoded(path: Path, rate: int) -> np.ndarray:
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le",
                          "-ac", "2", "-ar", str(rate), "-"], check=True, capture_output=True,
                         timeout=60).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, 2)[:, 0]


@pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg")
def test_a_copy_is_ogg_opus_that_keeps_its_sources_length_and_sample_positions(tmp_path):
    source = tmp_path / "song.wav"
    frames = 2 * RATE + 123  # not a whole number of Opus frames, so its end is trimmed exactly
    left = song(source, frames)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    ctx = Context(scratch, source)
    result = audio_handlers.handlers(ffmpeg=FFMPEG)["play.lite"](
        job({"source_sha256": digest}), ctx)
    made = ctx.published[0]
    assert made.kind == "playback_lite" and result["keys"] == ["k/playback.opus"]
    assert (made.provenance, made.input_hash) == hosted_lite.identity(digest)
    assert result["input_hash"] == made.input_hash
    provenance.check_output(made)
    copy = scratch / "playback.opus"
    head = copy.read_bytes()[:64]
    assert head.startswith(b"OggS") and b"OpusHead" in head
    # far smaller than lossless: 160 kb/s is 20 kB a second at most
    assert copy.stat().st_size < 2.5 * 20_000
    # at Opus's own 48 kHz the copy is exactly the source's length; at the source's rate, within
    # the one sample resampling rounds; and the music sits at the same samples (no pre-skip left
    # in, nothing lost at the start)
    assert len(decoded(copy, 48_000)) == round(frames * 48_000 / RATE)
    back = decoded(copy, RATE)
    assert abs(len(back) - frames) <= 1
    window = left[30_000:70_000]
    lags = {lag: float(np.dot(window, back[30_000 + lag:70_000 + lag])) for lag in range(-400, 401)}
    assert max(lags, key=lags.get) == 0
    assert ctx.progressed == [(1, 1)]


def test_a_copy_job_with_a_bad_reference_or_another_source_is_refused(tmp_path):
    source = tmp_path / "song.wav"
    song(source, 4_410)
    for ref, reason in (("not an object", "must be an object"), ({}, "SHA-256"),
                        ({"source_sha256": "ABC"}, "SHA-256"),
                        ({"source_sha256": "0" * 64}, "checksum")):
        with pytest.raises(InputInvalid, match=reason):
            audio_handlers.playback_lite(job(ref), Context(tmp_path, source))


def test_copies_are_cpu_light_work_owned_by_the_flag_and_expire_like_playback_files():
    kind = catalogue.lookup("play.lite")
    assert (kind.pool, kind.flag_id) == ("cpu-light", "cloud.data_saver")
    assert "play.lite" in cloud.handlers_for("cpu-light", "ffmpeg")
    assert "playback_lite" in PLAYBACK_KINDS
    assert provenance.REQUIRED_VERSIONS["playback_lite"] == ("lite",)


# --- the hand-off's answer ----------------------------------------------------------------------


@pytest.fixture
def pair(tmp_path):
    engine, work = pairs_world(tmp_path)
    ids = {name: add_song(engine, name, number=n) for n, name in enumerate("ab", start=1)}
    yield type("Pair", (), {"engine": engine, "work": work, "ids": ids})()
    engine.dispose()


def lite_jobs(engine) -> dict[str, dict]:
    with engine.connect() as conn:
        return {row.idempotency_key: row.input_ref for row in conn.execute(
            sa.select(jobs.c.idempotency_key, jobs.c.input_ref).where(jobs.c.type == "play.lite"))}


def copy_made(engine, source_sha256: str) -> str:
    """The copy of `source_sha256` made; its stored key."""
    _, digest = hosted_lite.identity(source_sha256)
    key = derived_key(WS, "playback_lite", digest, "att-1", "playback.opus")
    with engine.begin() as conn:
        conn.execute(artifacts.insert().values(
            id=f"art-lite-{digest[:12]}", workspace_id=WS, kind="playback_lite",
            input_hash=digest, keys=[key], checksum=source_sha256[::-1], size_bytes=10,
            provenance=hosted_lite.identity(source_sha256)[0], created_at=1.0, last_used_at=1.0))
    return key


def link(key: str) -> str:
    return f"https://objects.test/{Buckets().derived}/{key}"


def test_asked_with_lite_each_file_and_the_clip_name_their_copy_once_made(pair):
    with flags.bound({hosted_lite.FLAG: True}):
        first = ask_pair(pair, lite=True)
        # both songs' copies are asked for at once, from their originals, before their lossless
        # files are made; a file still being made names no copy
        asked = lite_jobs(pair.engine)
        assert sorted(ref["source_sha256"] for ref in asked.values()) == sorted(
            [sha("a"), sha("b")])
        for name in "ab":
            ref = asked[hosted_lite.identity(sha(name))[1]]
            assert ref["objects"] == [original_key(WS, f"asset-{name}")]
            assert ref["output"] == {"kind": "playback_lite",
                                     "input_hash": hosted_lite.identity(sha(name))[1]}
        assert first["files"] == {"a": None, "b": None}
        analysed(pair.engine, "a", "b")
        played(pair.engine, "a", "b")
        queued = ask_pair(pair, lite=True)
        assert queued["files"]["a"]["lite"] is None and queued["files"]["b"]["lite"] is None
        key_a = copy_made(pair.engine, sha("a"))
        made = ask_pair(pair, lite=True)
        assert made["files"]["a"]["lite"] == {"url": link(key_a), "sha256": sha("a")[::-1]}
        assert made["files"]["b"]["lite"] is None
        assert len(lite_jobs(pair.engine)) == 2  # asked again: the same two jobs
        digest = seam_jobs(pair.engine)[0][0].removeprefix("hosted-seam:")
        seam_made(pair.engine, digest, "blend", {"levels": {"a_gain_db": -4.0, "b_gain_db": -2.0}})
        ready = ask_pair(pair, lite=True)
        assert ready["state"] == "ready" and ready["clip"]["lite"] is None
        clip_ref = lite_jobs(pair.engine)[hosted_lite.identity("e" * 64)[1]]
        assert clip_ref["objects"] == [derived_key(WS, "seam", digest, "att-1", "seam.flac")]
        clip_key = copy_made(pair.engine, "e" * 64)
        again = ask_pair(pair, lite=True)
        assert again["clip"]["lite"] == {"url": link(clip_key), "sha256": ("e" * 64)[::-1]}
        # the lossless links are exactly as before, beside the copies
        assert again["clip"]["sha256"] == "e" * 64
        assert again["files"]["a"]["url"].endswith("playback.flac")
        # asked without lite: no copies named, none asked for
        plain = ask_pair(pair)
        assert "lite" not in plain["clip"] and "lite" not in plain["files"]["a"]


def test_with_the_flag_off_lite_changes_nothing(pair):
    analysed(pair.engine, "a", "b")
    played(pair.engine, "a", "b")
    assert flags.on(hosted_lite.FLAG) is False  # off until heard on real phones
    answer = ask_pair(pair, lite=True)
    assert answer["state"] == "queued"
    assert "lite" not in answer["files"]["a"] and lite_jobs(pair.engine) == {}


def test_the_route_asks_for_copies_only_when_the_player_says_lite(world, monkeypatch):
    pair = _alice_pair(world)
    monkeypatch.setattr(hosted_lite, "on", lambda: True)
    ask = {"a": pair["a"], "b": pair["b"], "lane": "interactive"}
    plain = world["client"].post("/api/hosted/seams", headers=_auth(ALICE), json=ask)
    assert plain.status_code == 200, plain.text
    # both play as they are (lossless at 44.1 kHz): their files are named at once, with no copy
    assert "lite" not in plain.json()["files"]["a"] and lite_jobs(world["engine"]) == {}
    for truthy in ("yes", 1):  # only a JSON true asks
        world["client"].post("/api/hosted/seams", headers=_auth(ALICE),
                             json={**ask, "lite": truthy})
    assert lite_jobs(world["engine"]) == {}
    lite = world["client"].post("/api/hosted/seams", headers=_auth(ALICE),
                                json={**ask, "lite": True})
    assert lite.status_code == 200, lite.text
    found = lite.json()["files"]
    assert found["a"]["lite"] is None and found["b"]["lite"] is None  # being made
    asked = lite_jobs(world["engine"])
    assert sorted(ref["source_sha256"] for ref in asked.values()) == sorted(
        [pair["a_sha"], pair["b_sha"]])
    assert USER and Objects  # the shared pairs world this file builds on
