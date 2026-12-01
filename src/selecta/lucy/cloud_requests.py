"""A room's waiting requests as data for Cloud Lucy (ADR-0490 LR-0490-11, ADR-0488).

Guests never talk to Lucy. What she is given of a room is its waiting requests as catalogue
songs: the song id, its cleaned title and artist, the votes, the request's status, and the
room's anonymous vibe counts. Never a guest's nickname, id, address or any words a guest typed
(a dedication is a line from a fixed list and is left out too). Every title is cleaned
(`policy.clean_text`) and travels in typed rows, so text that reads like an instruction is only
ever data.

The room is the account's own: a room id from the page is used only when it belongs to the
signed-in workspace and is open, and with none given the workspace's open room is read.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict

from selecta.lucy import policy
from selecta.persistence import transaction

log = logging.getLogger("selecta.lucy.cloud")

MAX_REQUESTS = 30
"""Waiting requests read at most, most voted first."""
STATUS_WORDS: Mapping[str, str] = {"sent": "waiting", "accepted": "accepted",
                                   "unfit": "does not fit"}
"""A waiting request's status in the words the model reads."""


class RoomRequest(BaseModel):
    """One song waiting in the person's open room. Nothing here says who asked for it."""

    model_config = ConfigDict(frozen=True)

    song_id: int
    title: str
    artist: str
    votes: int = 0
    status: Literal["waiting", "accepted", "does not fit"] = "waiting"


@dataclass(frozen=True)
class RoomView:
    """The open room's waiting requests and its vibe, as read for one turn."""

    room_id: str
    requests: tuple[RoomRequest, ...]
    vibe: Mapping[str, int]
    """Anonymous counts of the last ten minutes: higher, steady, chill."""

    @property
    def vibe_delta(self) -> int:
        """Guests asking for more energy, less those asking to calm it down."""
        return int(self.vibe.get("higher", 0)) - int(self.vibe.get("chill", 0))


def own_room(conn: Any, workspace_id: str, room_id: str | None) -> str | None:
    """The open room to read: `room_id` when it is this workspace's and open, else none; with
    no id given, the workspace's open room, if it has one."""
    from selecta.rooms.schema import LIVE_ROOM_STATUSES, rooms

    query = (sa.select(rooms.c.id).where(rooms.c.workspace_id == workspace_id)
             .where(rooms.c.status.in_(LIVE_ROOM_STATUSES)))
    if room_id:
        query = query.where(rooms.c.id == room_id)
    return conn.execute(query.order_by(rooms.c.created_at.desc()).limit(1)).scalar()


def _vibe(room_id: str) -> dict[str, int]:
    try:
        from selecta.rooms.vibe_pulse import VIBE_PULSES

        summary = VIBE_PULSES.summary(room_id)
    except Exception:  # noqa: BLE001 - the vibe is a courtesy; the requests stand
        log.exception("Cloud Lucy: the room's vibe could not be read")
        return {}
    return {name: int(summary.get(name) or 0) for name in ("higher", "steady", "chill")}


def read(engine: Any, workspace_id: str, room_id: str | None,
         catalogue: Mapping[int, Mapping[str, Any]]) -> RoomView | None:
    """The open room's waiting requests whose songs are in `catalogue` (the turn's own, so a
    song that left the library is never offered), or None when there is no open room."""
    from selecta.rooms.schema import WAITING_REQUEST_STATUSES, room_requests

    with transaction(engine, workspace_id) as conn:
        room = own_room(conn, workspace_id, room_id)
        if room is None:
            return None
        rows = conn.execute(
            sa.select(room_requests.c.song_id, room_requests.c.votes, room_requests.c.status)
            .where(room_requests.c.workspace_id == workspace_id)
            .where(room_requests.c.room_id == room)
            .where(room_requests.c.status.in_(WAITING_REQUEST_STATUSES))
            .order_by(room_requests.c.votes.desc(), room_requests.c.created_at)
            .limit(MAX_REQUESTS * 2)
        ).all()
    found: list[RoomRequest] = []
    for row in rows:
        song = catalogue.get(int(row.song_id))
        if song is None:
            continue
        found.append(RoomRequest(
            song_id=int(row.song_id),
            title=policy.clean_text(song.get("title")) or "Untitled",
            artist=policy.clean_text(song.get("artist")) or "Unknown artist",
            votes=max(0, int(row.votes or 0)),
            status=STATUS_WORDS.get(str(row.status), "waiting"),  # type: ignore[arg-type]
        ))
        if len(found) >= MAX_REQUESTS:
            break
    return RoomView(room_id=str(room), requests=tuple(found), vibe=_vibe(str(room)))


def vibe_words(view: RoomView) -> str | None:
    """The room's vibe for the model, or None when nobody tapped one."""
    total = sum(view.vibe.values())
    if not total:
        return None
    return (f"Room vibe in the last ten minutes: {view.vibe.get('higher', 0)} want more energy, "
            f"{view.vibe.get('steady', 0)} like this pace, {view.vibe.get('chill', 0)} want it "
            f"calmer (energy delta {view.vibe_delta:+d}).")


__all__ = ["MAX_REQUESTS", "RoomRequest", "RoomView", "own_room", "read", "vibe_words"]
