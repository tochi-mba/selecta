"""Helpers that test_business_content_tags.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from pathlib import Path


def mp3(tmp_path: Path, advisory: list[str] | None) -> Path:
    from mutagen.id3 import ID3, TXXX

    path = tmp_path / "song.mp3"
    path.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 413)
    tags = ID3()
    if advisory:  # one frame per description; a conflict is two values in it
        tags.add(TXXX(encoding=3, desc="ITUNESADVISORY", text=advisory))
    tags.save(path)
    return path
