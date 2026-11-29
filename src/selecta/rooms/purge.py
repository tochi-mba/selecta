"""Deleting guest data 30 days after a room ends.

What a room keeps about guests (their id, hashed IP, nickname, requests, votes and bans) is
deleted 30 days after it closes. The same day the room's code hash is cleared, so from then on the
code may be given to a new room; until then it can't be. The room row itself (its name and
settings) is the host's and stays. Displays whose pairing code was never typed are cleared a day
after it ran out. A workspace's free room (`rooms.first_free`) stays spent through all of it: its
row in `room_free_grants` is never touched here.

This looks across every workspace, so the listing needs the maintenance database role.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlalchemy as sa

from selecta.persistence import transaction
from selecta.rooms import first_free, recap
from selecta.rooms.codes import REUSE_BLOCK_DAYS
from selecta.rooms.schema import (
    display_pairings,
    room_bans,
    room_guests,
    room_requests,
    room_votes,
    rooms,
)
from selecta.rooms.social_schema import (
    room_plays,
    room_reactions,
    room_round_options,
    room_round_votes,
    room_rounds,
)
from selecta.rooms.store import RoomContext, RoomStatus, resolve_now

log = logging.getLogger(__name__)

GUEST_DATA_DAYS = 30
UNPAIRED_KEEP_SECONDS = 24 * 3600.0
_DAY = 24 * 3600.0


@dataclass(frozen=True)
class PurgeReport:
    rooms: int
    guests: int
    unpaired_displays: int


def purge_guest_data(ctx: RoomContext, *, now: float | None = None) -> PurgeReport:
    with transaction(ctx.engine) as conn:
        now = resolve_now(conn, now)
        cutoff = now - max(GUEST_DATA_DAYS, REUSE_BLOCK_DAYS) * _DAY
        due = conn.execute(
            sa.select(rooms.c.id, rooms.c.workspace_id).where(
                rooms.c.status == RoomStatus.ENDED.value,
                rooms.c.ended_at < cutoff,
                rooms.c.code_hash.is_not(None),
            )
        ).all()
        unpaired = conn.execute(
            sa.delete(display_pairings).where(
                display_pairings.c.room_id.is_(None),
                display_pairings.c.expires_at < now - UNPAIRED_KEEP_SECONDS,
            )
        ).rowcount
    guests = 0
    for room_id, workspace_id in due:
        # ADR-0488: the recap is counted from the plays and taps about to go, so one nobody
        # asked for yet is built first. It holds no guest data and stays.
        try:
            recap.recap_of(ctx, workspace_id, room_id, now=now)
        except Exception:
            log.exception("Couldn't build the recap of room %s before its purge", room_id)
        with transaction(ctx.engine, workspace_id) as conn:
            mine = (rooms.c.id == room_id, rooms.c.workspace_id == workspace_id)
            if conn.execute(sa.select(rooms.c.id).where(*mine)).first() is None:
                continue
            for table in (
                room_reactions,
                room_round_votes,
                room_round_options,
                room_rounds,
                room_plays,
                room_votes,
                room_requests,
                room_bans,
                display_pairings,
            ):
                conn.execute(
                    sa.delete(table).where(
                        table.c.room_id == room_id, table.c.workspace_id == workspace_id
                    )
                )
            guests += (
                conn.execute(
                    sa.delete(room_guests).where(
                        room_guests.c.room_id == room_id,
                        room_guests.c.workspace_id == workspace_id,
                    )
                ).rowcount
                or 0
            )
            conn.execute(
                sa.update(rooms).where(*mine).values(code_hash=None, code_seed=None)
            )
    # `rooms.first_free_memory`: nothing to do while it is off
    first_free.remember_spent(ctx.engine)
    return PurgeReport(len(due), guests, unpaired or 0)
