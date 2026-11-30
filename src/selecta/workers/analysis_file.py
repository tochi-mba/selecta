"""Reading a hosted analysis file back into a `SongInfo`: numpy and nothing heavier.

`workers.engine_handlers` writes the file (`analyse.song`) and reads it for a seam; the API reads
it to plan a hosted mix (`hosted_render.plan_mix`). Kept in the handlers' module, planning one
hosted mix imported the whole analysis pipeline into the API process (torch, librosa, scipy):
121 MB to about 350 MB on an instance with 512 MB (measured on Windows, 2026-11-30).
`workers.engine_handlers` still offers both names; `tests/test_cloud_api_import_weight.py`
holds the API to reading from here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from selecta.analysis.song import SongInfo, genre_family, refine_sections
from selecta.workers.context import InputInvalid

SUMMARY_FIELDS = (
    "bpm",
    "constant_tempo",
    "grid_confidence",
    "beats_per_bar",
    "key",
    "camelot",
    "key_confidence",
    "lufs",
    "peak_db",
    "energy",
    "sections",
    "duration",
)


def song_from_analysis(
    analysis: Path, audio_path: Path, song_id: int, side: Mapping[str, Any]
) -> SongInfo:
    """A `SongInfo` built from an analysis artifact, as `load_song` builds one from the library."""
    try:
        with np.load(analysis) as data:
            arrays = {name: data[name] for name in data.files}
        summary = json.loads(str(arrays.pop("summary")))
        missing = [name for name in SUMMARY_FIELDS if name not in summary]
    except (OSError, ValueError, KeyError) as error:
        raise InputInvalid("An analysis file is unreadable.") from error
    if missing or "beats" not in arrays or "bar_starts" not in arrays:
        raise InputInvalid("An analysis file is incomplete.")
    beats, bar_starts = arrays["beats"], arrays["bar_starts"]
    genre = side.get("genre") if isinstance(side.get("genre"), str) else None
    return SongInfo(
        id=song_id,
        path=str(audio_path),
        artist=str(side.get("artist") or "Unknown artist"),
        title=str(side.get("title") or "Untitled"),
        genre=genre,
        family=genre_family(genre),
        duration=float(summary["duration"]),
        bpm=summary["bpm"],
        beats=beats,
        bar_starts=bar_starts,
        beats_per_bar=summary["beats_per_bar"],
        constant_tempo=bool(summary["constant_tempo"]),
        grid_confidence=summary["grid_confidence"],
        sections=refine_sections(summary["sections"], [], beats[bar_starts]),
        camelot=summary["camelot"],
        key_confidence=summary["key_confidence"],
        lufs=summary["lufs"],
        peak_db=summary["peak_db"],
        energy=summary["energy"],
        energy_bars=arrays["energy_bars"].astype(np.float32),
        low_share_bars=arrays["low_share_bars"].astype(np.float32),
        lines=[],
        vocals_known=False,
        instrumental=False,
        chroma_bars=arrays["chroma_bars"].astype(np.float32),
        rms_db_bars=arrays["rms_db_bars"].astype(np.float32),
        mfcc_bars=arrays["mfcc_bars"].astype(np.float32),
    )


__all__ = ["SUMMARY_FIELDS", "song_from_analysis"]
