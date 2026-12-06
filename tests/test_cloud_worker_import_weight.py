"""A Cloud worker loads the analysis libraries only when its pool analyses or renders.

A cpu-light worker makes playback proxies with ffmpeg. It imported `workers.engine_handlers`
with every other worker, which loads the analysis pipeline: 292 MB and 12.2 s to import
`selecta.workers.cloud` where 60 MB and 1.5 s do (Windows, 2026-11-30). A worker is billed
from its first second, and a song waits to play while its proxy worker starts.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from selecta.work.catalogue import CATALOGUE, lookup
from selecta.workers import cloud

HEAVY = ("torch", "librosa", "numba", "sklearn", "demucs", "scipy")


@pytest.mark.parametrize(
    ("pool", "job"),
    [("cpu-light", "play.proxy"), ("export", "export.render"), ("cpu-heavy", "seam.render")],
)
def test_a_worker_starts_without_the_analysis_libraries(pool, job):
    """No pool loads the analysis pipeline until an `analyse.song` job runs, so an export or
    seam worker never pays for torch (T-20261130-3b7b)."""
    code = (
        "import sys\n"
        "from selecta.workers import cloud\n"
        f"registry = cloud.handlers_for({pool!r}, 'ffmpeg')\n"
        f"assert {job!r} in registry, sorted(registry)\n"
        f"print(','.join(sorted(name for name in {HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=180, check=False
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


def test_the_engine_jobs_named_are_the_ones_the_engine_handlers_do():
    from selecta.workers import engine_handlers

    assert set(cloud.ENGINE_JOBS) == set(engine_handlers.handlers(ffmpeg="ffmpeg"))


def test_every_pool_gets_the_handlers_it_always_had():
    from selecta.workers import audio_handlers, engine_handlers

    every = {
        **audio_handlers.handlers(ffmpeg="ffmpeg"),
        **engine_handlers.handlers(ffmpeg="ffmpeg"),
    }
    for pool in sorted({job.pool for job in CATALOGUE.values()}):
        expected = {name for name in every if lookup(name).pool == pool}
        assert set(cloud.handlers_for(pool, "ffmpeg")) == expected, pool
    assert set(cloud.handlers_for("cpu-heavy", "ffmpeg")) >= {"analyse.song", "seam.render"}
    assert set(cloud.handlers_for("export", "ffmpeg")) == {"export.render"}
