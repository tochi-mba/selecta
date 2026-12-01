"""A workspace's favourite songs: the one place they are marked and unmarked.

`PUT` and `DELETE /api/taste/favourites/{song_id}` (`taste.routes`) and Lucy's `songs.favourite`
action (`lucy.cloud_actions_run`) both write through these, inside the caller's workspace
transaction, so the page and Lucy can never mark a song two different ways.
"""

from __future__ import annotations

from collections.abc import Iterable

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.local_media.schema import local_songs
from selecta.taste.schema import song_favourites


def songs_here(conn: Connection, workspace_id: str, song_ids: Iterable[int]) -> set[int]:
    """Which of these songs are this workspace's own, and not deleted."""
    wanted = sorted({int(one) for one in song_ids})
    if not wanted:
        return set()
    return {
        int(found)
        for found in conn.execute(
            sa.select(local_songs.c.id).where(
                local_songs.c.workspace_id == workspace_id,
                local_songs.c.id.in_(wanted),
                local_songs.c.deleted_at.is_(None),
            )
        ).scalars()
    }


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
