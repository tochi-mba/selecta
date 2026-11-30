"""The chords SelectaDJ reads from bar chroma, for hearing a harmonic match.

`hearing` plays them on the Desktop; Cloud sends them to the browser, which plays them there
(`cloud_brain.harmonic_routes`). numpy only, so the Cloud API can import it.
"""

from __future__ import annotations

import numpy as np

NOTES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
MAJOR = (0, 4, 7)
MINOR = (0, 3, 7)


def read_chords(chroma: np.ndarray) -> list[tuple[int, bool]]:
    """The closest major or minor chord for each bar, as a root and whether it's minor."""
    chords = []
    for bar in np.asarray(chroma, dtype=float):
        best, best_score = (0, False), -1.0
        for root in range(12):
            for shape, minor in ((MAJOR, False), (MINOR, True)):
                score = float(sum(bar[(root + step) % 12] for step in shape))
                if score > best_score:
                    best, best_score = (root, minor), score
        chords.append(best)
    return chords


def chord_name(root: int, minor: bool) -> str:
    return f"{NOTES[root]}{'m' if minor else ''}"


__all__ = ["MAJOR", "MINOR", "NOTES", "chord_name", "read_chords"]
