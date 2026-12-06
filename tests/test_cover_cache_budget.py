"""344a: the song files' own covers count in the cache budget and are trimmed picture by picture."""

from __future__ import annotations

import os

from selecta import stems
from selecta.config import Settings


def _picture(root, name: str, size: int, used: float):
    path = root / name
    path.write_bytes(b"p" * size)
    os.utime(path, (used, used))
    return path


def test_covers_count_and_the_least_recently_shown_go_first(tmp_path) -> None:
    settings = Settings(tmp_path)
    art = tmp_path / "art" / "v1"
    (art / "pictures").mkdir(parents=True)
    (art / "files").mkdir()
    (art / "files" / "marker").write_bytes(b"m" * 10)
    old = _picture(art / "pictures", "old.jpg", 300, 1_000)
    recent = _picture(art / "pictures", "recent.jpg", 300, 3_000)
    window = tmp_path / "stems" / "window"
    window.mkdir(parents=True)
    (window / "vocals.flac").write_bytes(b"v" * 300)
    os.utime(window / "vocals.flac", (2_000, 2_000))

    assert stems.cache_bytes(settings) == 910
    stems._prune(stems.cache_roots(settings), 610, covers=stems._covers(settings))
    # one picture at a time, oldest first, before the newer stem window and the newest picture
    assert not old.exists() and recent.exists() and window.exists()
    stems._prune(stems.cache_roots(settings), 310, covers=stems._covers(settings))
    assert not window.exists() and recent.exists()
    assert (art / "files" / "marker").exists()


def test_a_shown_cover_counts_as_used(tmp_path) -> None:
    from selecta.library import art

    sha = "a" * 64
    root = tmp_path / "art" / "v1"
    picture = _picture(_mkdir(root / "pictures"), f"{sha}.jpg", 10, 1_000)
    cover = art._kept(root, f"{sha} image/jpeg")
    assert cover is not None and cover.path == picture
    assert picture.stat().st_atime > 1_000 and picture.stat().st_mtime == 1_000


def _mkdir(path):
    path.mkdir(parents=True)
    return path
