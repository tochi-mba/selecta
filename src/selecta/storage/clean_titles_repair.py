"""Clean the titles and artists already stored (`library.clean_titles`, `selecta db clean-titles`).

Registration cleans a song's names as it arrives (`catalogue_link.clean_names`); rows stored
before still read "42 - Rihanna - S&M" or "JOSHUA BARAKA". `_name_from_tags` only renames a song
whose artist is unknown, when its file is uploaded again, so this pass does the rest once. It
counts first and writes nothing unless asked to: `plan` answers what would change, `repair`
changes it. Only the title and artist move, with the row's `updated_at` so devices take the new
names; a removed song is left alone.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.storage.catalogue_link import clean_names

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Change:
    song_id: int
    workspace_id: str
    title: tuple[str, str]
    artist: tuple[str, str]


def plan(conn: Connection) -> list[Change]:
    """Every stored song whose names would change, before and after. Writes nothing."""
    from selecta.local_media.schema import local_songs

    changes: list[Change] = []
    rows = conn.execute(
        sa.select(local_songs.c.id, local_songs.c.workspace_id, local_songs.c.title,
                  local_songs.c.artist)
        .where(local_songs.c.deleted_at.is_(None))
        .order_by(local_songs.c.id)
    )
    for row in rows:
        title, artist = (row.title or "").strip(), (row.artist or "").strip()
        if not title:
            continue
        clean_title, clean_artist = clean_names(title, artist)
        if (clean_title, clean_artist) != (title, artist):
            changes.append(Change(int(row.id), str(row.workspace_id), (title, clean_title),
                                  (artist, clean_artist)))
    return changes


def repair(conn: Connection, changes: list[Change]) -> int:
    """Write the planned names. Returns how many songs changed."""
    from selecta.local_media.schema import local_songs
    from selecta.persistence import db_now

    now = db_now(conn)
    for change in changes:
        conn.execute(
            local_songs.update()
            .where(local_songs.c.workspace_id == change.workspace_id,
                   local_songs.c.id == change.song_id)
            .values(title=change.title[1][:512], artist=change.artist[1][:512], updated_at=now)
        )
    log.info("clean_titles_repair renamed %d songs", len(changes))
    return len(changes)


__all__ = ["Change", "plan", "repair"]
