"""Helpers that test_cloud_engine_handlers.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from synth import SR

from selecta.work.model import Job
from selecta.workers.context import AttemptSignals, JobContext

WS = "ws-a"


class KnownBeats:
    checkpoint = "known"

    def __init__(self, tracks):
        self.tracks = tracks

    def raw(self, mono, sample_rate):
        seconds = mono.size / sample_rate
        track = min(self.tracks, key=lambda t: abs(t.audio.shape[0] / SR - seconds))
        return track.beats.astype(np.float64), track.downbeats.astype(np.float64)


def _job(job_type: str, ref: dict) -> Job:
    return Job(
        id=f"job-{job_type}", workspace_id=WS, type=job_type, pool="cpu-heavy", lane="standard",
        base_lane="standard", urgency=5, base_urgency=5, state="running", input_ref=ref,
        est_cost_s=1.0, max_attempts=6, max_run_s=600.0, created_at=0.0, updated_at=0.0,
    )


def _ctx(store, tmp_path: Path, job: Job, attempt: str) -> JobContext:
    scratch = tmp_path / f"scratch-{attempt}"
    scratch.mkdir()
    return JobContext(
        job, attempt, 1, scratch, AttemptSignals(), lambda *_: None, artifact_store=store
    )
