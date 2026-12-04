"""Where a part's audio comes from, named without a file path.

A script that travels to a cloud worker or a browser can't carry files, so each part names its
audio by song id and, for a separated stem, which stem and which stretch of the song. A
`SourceResolver` turns that name back into audio wherever the script is rendered.

A stem part made from song facts alone (a mashup's voice, `planner_core.recipes.mashup`) has no
stem file yet: it names a window nobody has split on this machine. Such a stem is split here
(`SeparatingResolver`, `stems.separate_window`) before it plays, and never stands in for its song's
full mix, which is all its song's file holds.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

if TYPE_CHECKING:
    from selecta.config import Settings

STEM_NAMES = ("vocals", "drums", "bass", "other", "band")
"""The four separated stems, and `band`, which is drums, bass and other summed (`stems.band_of`)."""


@dataclass(frozen=True)
class SourceRef:
    """A song's full mix, or one stem of a window of it."""

    song: int | str
    role: str = "mix"
    stem: str | None = None
    start: float = 0.0
    duration: float = 0.0
    mix_path: str | None = field(default=None, compare=False, repr=False)
    """For a stem nobody has split on this machine yet: its song's own file, to split the window
    from (`SeparatingResolver`), never to play. Not part of the name, so never in JSON."""

    @property
    def unsplit(self) -> bool:
        """A stem window that still has to be split before it can play."""
        return self.role == "stem" and self.mix_path is not None

    def __post_init__(self) -> None:
        if self.role not in ("mix", "stem"):
            raise ValueError(f"unknown source role {self.role!r}")
        if self.role == "stem" and self.stem not in STEM_NAMES:
            raise ValueError(f"unknown stem {self.stem!r}")

    def to_json(self) -> dict:
        # song ids are often numpy integers after a database read
        song = self.song if isinstance(self.song, str) else int(self.song)
        if self.role == "mix":
            return {"song": song, "role": "mix"}
        return {
            "song": song,
            "role": "stem",
            "stem": self.stem,
            "window": {"start": float(self.start), "duration": float(self.duration)},
        }

    @classmethod
    def from_json(cls, data: dict) -> SourceRef:
        if data.get("role") == "stem":
            window = data["window"]
            start, duration = float(window["start"]), float(window["duration"])
            return cls(data["song"], "stem", data["stem"], start, duration)
        return cls(data["song"], str(data.get("role", "mix")))


@dataclass(frozen=True)
class SongFacts:
    """The song facts a renderer needs for a part that came from JSON.

    Today that's only the loudness gain. It has no lyrics, so an audit of such a script needs
    vocal spans passed in, or it takes the careful path for unknown vocals.
    """

    id: int | str
    gain_db: float
    version: int = 0
    path: str | None = None
    vocals_known: bool = False
    lines: tuple = ()


class SourceResolver(Protocol):
    """Turns a source reference into decoded stereo audio at the engine rate, or a local path.

    `local_path` is the file the part was built with on this machine, if any."""

    def resolve(self, ref: SourceRef, local_path: str | None) -> np.ndarray | str: ...


class LocalFiles:
    """What Desktop has always done: the song's own file, or the stem file the part names. A stem
    window nobody has split here yet is split first (`SeparatingResolver`), so it never plays as
    its song's full mix."""

    def resolve(self, ref: SourceRef, local_path: str | None) -> np.ndarray | str:
        if ref.unsplit:
            return SeparatingResolver().stem_file(ref)
        if not local_path:
            raise LookupError(f"no local file for {ref.to_json()}")
        return local_path


def stem_windows(refs: Iterable[SourceRef]) -> list[tuple[int | str, float, float]]:
    """The stem windows these sources name, each once, in order: (song, start, seconds)."""
    found: list[tuple[int | str, float, float]] = []
    for ref in refs:
        if ref.role != "stem":
            continue
        window = (ref.song, round(float(ref.start), 3), round(float(ref.duration), 3))
        if window not in found:
            found.append(window)
    return found


class SeparatingResolver:
    """Splits the stem windows a script names, on this machine, the first time they're asked
    for: Demucs on the Desktop, Spleeter on a cloud worker (`stems.separate_window`, cached by
    the song's bytes and the stretch). `band` is drums, bass and other summed (`stems.band_of`).
    Anything else goes to `base`."""

    def __init__(self, settings: Settings | None = None, base: SourceResolver | None = None):
        self._settings = settings
        self._base = base

    @property
    def settings(self) -> Settings:
        if self._settings is None:
            from selecta.config import Settings, default_home

            self._settings = Settings(home=default_home())
        return self._settings

    def stem_file(self, ref: SourceRef) -> str:
        """The file holding this stem window, split now if it never was."""
        from selecta import stems

        if ref.role != "stem" or not ref.mix_path:
            raise LookupError(f"no song file to split {ref.to_json()} from")
        window = stems.separate_window(
            self.settings, Path(ref.mix_path), float(ref.start), float(ref.duration)
        )
        if ref.stem == "band":
            return str(stems.band_of(window))
        return str(getattr(window, str(ref.stem)))

    def resolve(self, ref: SourceRef, local_path: str | None) -> np.ndarray | str:
        if ref.unsplit:
            return self.stem_file(ref)
        return (self._base or LocalFiles()).resolve(ref, local_path)
