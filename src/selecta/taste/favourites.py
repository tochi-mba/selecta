"""A workspace's favourite songs: the one place they are marked and unmarked.

`PUT` and `DELETE /api/taste/favourites/{song_id}` (`taste.routes`) and Lucy's `songs.favourite`
action (`lucy.cloud_actions_run`) both write through these, inside the caller's workspace
transaction, so the page and Lucy can never mark a song two different ways.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.local_media.places import live_songs
from selecta.taste.schema import song_favourites

songs_here = live_songs
"""Which of these songs are this workspace's own, and not deleted (`places.live_songs`)."""


def is_favourite(conn: Connection, workspace_id: str, song_id: int) -> bool:
    return conn.execute(
        sa.select(song_favourites.c.song_id).where(
            song_favourites.c.workspace_id == workspace_id,
            song_favourites.c.song_id == song_id,
        )
    ).first() is not None


def add(conn: Connection, workspace_id: str, song_id: int, now: float) -> bool:
    """Mark a song a favourite. True when it was not one before."""
    if is_favourite(conn, workspace_id, song_id):
        return False
    conn.execute(
        sa.insert(song_favourites).values(
            workspace_id=workspace_id, song_id=song_id, created_at=now)
    )
    return True


def remove(conn: Connection, workspace_id: str, song_id: int) -> bool:
    """Unmark a favourite. True when it was one."""
    gone = conn.execute(
        sa.delete(song_favourites).where(
            song_favourites.c.workspace_id == workspace_id,
            song_favourites.c.song_id == song_id,
        )
    )
    return bool(gone.rowcount)


__all__ = ["add", "is_favourite", "remove", "songs_here"]
