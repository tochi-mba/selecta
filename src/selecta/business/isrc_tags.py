"""Reading an ISRC out of a file's tags, with nothing else attached (ADR-0449 BZ-0449-07).

`selecta.business.isrc` is the feature: edits, coverage, the tables. This module is only the
part that touches a file, kept apart because the upload check runs it inside its sandboxed
child (`selecta.storage.audio_check`). Imported from `business.isrc`, that child loaded
SQLAlchemy and the business tables to read one tag: 26 MB (21 MB to 47 MB) and 1.7 s of every
upload check, beside an API instance with 512 MB (measured on Windows, 2026-11-30). Only the
standard library and mutagen belong here; `tests/test_cloud_api_import_weight.py` holds that.

Tags: ID3 `TSRC` (MP3, AIFF, WAV), Vorbis comment `isrc` (FLAC, Ogg, Opus) and the MP4 freeform
atom `----:com.apple.iTunes:ISRC`. `read_from_tags` takes any mutagen-like mapping.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}[0-9]{2}[0-9]{5}$")
TAG_KEYS = ("TSRC", "isrc", "ISRC", "----:com.apple.iTunes:ISRC", "----:com.apple.iTunes:isrc")


def normalise(raw: str | bytes | None) -> str | None:
    """The 12-character ISRC in `raw`, or None when it is not a valid ISRC."""
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    text = re.sub(r"[\s\-_.]", "", str(raw)).upper()
    if text.startswith("ISRC"):
        text = text[4:].lstrip(":")
    return text if _ISRC.match(text) else None


def _texts(value: Any) -> list[Any]:
    if value is None:
        return []
    text = getattr(value, "text", None)  # mutagen ID3 frame
    if text is not None:
        return _texts(text)
    if isinstance(value, str | bytes):
        return [value]
    if isinstance(value, list | tuple):
        out: list[Any] = []
        for item in value:
            out.extend(_texts(item))
        return out
    return [bytes(value) if isinstance(value, bytearray | memoryview) else str(value)]


def read_from_tags(tags: Mapping[str, Any] | Any | None) -> str | None:
    """The first valid ISRC in a mutagen-like tag mapping, or None."""
    if tags is None:
        return None
    for key in TAG_KEYS:
        try:
            value = tags[key]
        except (KeyError, ValueError, TypeError):
            continue
        for text in _texts(value):
            found = normalise(text)
            if found:
                return found
    return None


def read_from_file(path: str | Path) -> str | None:
    """ISRC from an audio file's tags with mutagen; None when unreadable or untagged."""
    try:
        import mutagen
    except ImportError:  # pragma: no cover - mutagen is a dependency
        return None
    try:
        audio = mutagen.File(str(path))
    except Exception:  # noqa: BLE001 - a broken tag must never block an upload
        return None
    if audio is None:
        return None
    return read_from_tags(audio.tags)


__all__ = ["TAG_KEYS", "normalise", "read_from_file", "read_from_tags"]
