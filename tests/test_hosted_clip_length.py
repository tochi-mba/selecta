"""A seam clip's part in a hosted mix is as long as the clip itself (T-20261125-2813).

The worker gave each clip's length to 4 decimals of seconds, which can be up to 2 samples longer
than the clip: on staging 4 of 10 seams' parts ran 1 to 2 samples past their clips, so the
timeline's total and every later part's start drifted by them. The worker now records the clip's
own length in samples (`cues.frames`), and the timeline lays the parts after a clip from it. The
player and the export cut a part at `round(seconds * rate)` samples (`export_join.span`).
"""

from __future__ import annotations

import pytest

from selecta import hosted_render, hosted_timeline
from selecta.config import SAMPLE_RATE
from selecta.workers.export_join import js_round

FRAMES = 705_598  # 15.99995 s: to 4 decimals 16.0, which is 705,600 samples
CLIP_KEY = f"w/ws/seam/{'e' * 64}/attempts/att-1/seam.flac"


def song(n: int) -> dict:
    return {"id": f"s{n}", "display_name": f"Song {n}", "duration_s": 200.0,
            "loudness": (-14.0, -3.0), "sha256": str(n) * 64}


def seam(frames: int | None) -> dict:
    cues = {"a_source_start": 150.0, "b_source_end": 20.0,
            "seconds": round(FRAMES / SAMPLE_RATE, 4), **({"frames": frames} if frames else {})}
    return {"state": "ready", "move": "blend", "row": {
        "provenance": {"settings": {"cues": cues}}, "keys": [CLIP_KEY], "checksum": "e" * 64}}


def clip_of(frames: int | None) -> dict:
    mix = hosted_timeline.timeline("ws", [song(1), song(2)], [seam(frames)], {}, None, None)
    (clip,) = [part for part in mix["parts"] if part["kind"] == "seam"]
    return clip


@pytest.fixture(autouse=True)
def signed(monkeypatch):
    monkeypatch.setattr(hosted_render, "_sign", lambda *_a: "https://objects.test/x")


def test_a_clips_part_is_its_own_whole_samples():
    assert round(FRAMES / SAMPLE_RATE, 4) * SAMPLE_RATE == FRAMES + 2
    clip = clip_of(FRAMES)
    assert js_round(clip["seconds"] * SAMPLE_RATE) == FRAMES
    assert clip["seconds"] == FRAMES / SAMPLE_RATE


def test_a_clip_made_before_its_samples_were_recorded_keeps_its_four_decimals():
    clip = clip_of(None)
    assert clip["seconds"] == 16.0
    assert js_round(clip["seconds"] * SAMPLE_RATE) == FRAMES + 2


@pytest.mark.parametrize("frames", [0, -5, True, 1.5, "705598"])
def test_a_recorded_length_that_is_not_a_count_of_samples_is_not_used(frames):
    row = seam(None)["row"]
    row["provenance"]["settings"]["cues"]["frames"] = frames
    assert hosted_timeline.clip_seconds(row, 16.00001) == 16.0


def test_a_row_read_without_its_provenance_keeps_the_seconds_it_was_given():
    assert hosted_timeline.clip_seconds({"keys": [CLIP_KEY]}, 16.00004) == 16.0
    assert hosted_timeline.clip_seconds(None, 16.0) == 16.0
