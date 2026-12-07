"""Helpers that test_cloud_runner_audio.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from selecta import jobs as engine_jobs
from selecta.work.ports import ArtifactOutput


def tone(path: Path, frames: int = 4_410) -> bytes:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44_100)
        audio.writeframes(b"\x00\x10" * frames)
    return path.read_bytes()


class Context:
    """What the handler needs from `JobContext`, recording what it publishes."""

    def __init__(self, scratch: Path, original: Path, stop_after: int | None = None):
        self.scratch = scratch
        self.original = original
        self.published: list = []
        self.progressed: list = []
        self.calls = 0
        self.stop_after = stop_after

    def check_in(self) -> None:
        self.calls += 1
        if self.stop_after is not None and self.calls > self.stop_after:
            raise engine_jobs.Interrupted

    def download_input(self, selector, destination):
        assert selector == 0
        shutil.copyfile(self.original, destination)
        return destination

    def publish_artifact(self, kind, input_hash, source, name, *, provenance=None):
        assert source.exists() and source.stat().st_size > 0
        made = ArtifactOutput(kind, input_hash, [f"k/{name}"], "c" * 64, source.stat().st_size,
                              provenance)
        self.published.append(made)
        return made

    def progress(self, done, total=None):
        self.progressed.append((done, total))


def job(ref) -> SimpleNamespace:
    return SimpleNamespace(input_ref=ref)


@pytest.fixture(name="original")
def fixture_original(tmp_path):
    path = tmp_path / "source.wav"
    return path, hashlib.sha256(tone(path)).hexdigest()
