"""A big screen left on for days, and the playing song's cover on it (T-20261125-1b96, -2eb8).

Two flags, decided for the host as every guest-facing flag is (`host_features`):

- `rooms.display_covers`: the screen shows the playing song's catalogue cover (ADR-0478: a
  confident catalogue match only, never a guess, never a hidden image), served from our own
  origin. A venue zone's screen shows covers only once the venue turns its setting on
  (`screen_covers`, off by default): a wrong match or an explicit sleeve would be shown to a
  whole room of strangers.
- `rooms.screen_care`: the screen keeps a safe margin of five percent on every side for a TV
  that overscans, and dims itself once no music has played for `DIM_AFTER_S`, so a screen left
  on overnight holds no bright shape at full strength. The slow drift of the whole picture
  (display.css `d-drift`) was already there and stays for every screen.

Owner decision delegated on 2026-12-06, using the owner sheet's recommended answer.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from sqlalchemy.engine import Connection, Engine

from selecta.persistence import transaction
from selecta.rooms.display import DisplayState, DisplayView

COVERS = "rooms.display_covers"
CARE = "rooms.screen_care"
# A quiet screen dims after ten minutes without music; any song brings it straight back.
DIM_AFTER_S = 600


def cover_urls(conn: Connection, workspace_id: str, song_ids: Iterable[int]) -> dict[int, str]:
    """Each song's catalogue cover, for those with a confident, visible one. The person's own
    "generated tile" choice and a hidden image both mean no cover."""
    from selecta.catalog import service

    wanted = sorted({int(song_id) for song_id in song_ids if song_id})
    found: dict[int, str] = {}
    for row in service.art_for_songs(conn, workspace_id, wanted):
        art = row.get("art") or {}
        if row.get("state") == "matched" and art.get("url"):
            found[int(row["song_id"])] = str(art["url"])
    return found


def care_json() -> dict[str, Any]:
    return {"care": True, "dim_after_s": DIM_AFTER_S}


def screen_part(
    decided: Callable[[str], Mapping[str, bool]], engine_of: Callable[[], Engine]
) -> Callable[[DisplayView], dict[str, Any]]:
    """What a home room's paired screen adds to its view: `screen` while `rooms.screen_care`
    is on for the host, and `cover_url` for the playing song while `rooms.display_covers` is."""

    def part(shown: DisplayView) -> dict[str, Any]:
        if shown.state is not DisplayState.PAIRED or shown.workspace_id is None:
            return {}
        on = decided(shown.workspace_id)
        added: dict[str, Any] = {}
        if on.get(CARE):
            added["screen"] = care_json()
        playing = shown.now_playing
        if on.get(COVERS) and playing is not None:
            with transaction(engine_of(), shown.workspace_id) as conn:
                url = cover_urls(conn, shown.workspace_id, [playing.song_id]).get(playing.song_id)
            if url:
                added["cover_url"] = url
        return added

    return part


__all__ = ["CARE", "COVERS", "DIM_AFTER_S", "care_json", "cover_urls", "screen_part"]
