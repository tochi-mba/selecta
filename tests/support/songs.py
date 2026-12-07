"""Song files for tests that scan a music folder."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from mutagen.flac import FLAC


def tagged_flac(path: Path, title: str, artist: str = "Someone", genre: str | None = None,
                seconds: float = 60.0) -> None:
    """A silent FLAC at 100 Hz with title, artist and (when given) genre tags."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.zeros((int(seconds * 100), 2)), 100, format="FLAC", subtype="PCM_16")
    tags = FLAC(path)
    tags["title"], tags["artist"] = title, artist
    if genre:
        tags["genre"] = genre
    tags.save()
