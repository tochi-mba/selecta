"""Opening, locking, re-coding and ending a room.

A Premium host has one room open at a time. A room can't open with nothing to request, so it
refuses, saying why, when the host has no mix-ready songs. It ends when the host ends it, after
its hours run out (twelve at most), or after an hour with no speaker device online. When it ends,
requests the planner hasn't been given are withdrawn; ones it already holds carry on into the
host's mix, where the host can still cancel them as usual.

A new code stops the old one working at once. Guests already in stay, unless the host also
chooses to remove everyone; a paired display stays paired because it's tied to the room.

A host whose plan has no Rooms may open one room free (`first_free`, flag `rooms.first_free`).
That room is spent in the same transaction that opens it, and it is the same room as any other
from then on: the plan's limits are copied in, and it ends the same three ways.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.billing import party_pass
from selecta.persistence import new_id, transaction
from selecta.rooms import codes, first_free
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.planning import pump, withdraw_from_planner
from selecta.rooms.schema import display_pairings, room_guests, rooms
from selecta.rooms.settings import RoomSettings
from selecta.rooms.store import (
    LIVE,
    WAITING,
    GuestStatus,
    RequestStatus,
    Room,
    RoomContext,
    RoomStatus,
    current_room_row,
    live_room,
    load_room,
    passes_unique,
    resolve_now,
    room_from_row,
    room_requests_where,
    save_room,
    set_request,
)

ROOM_NAME_MAX = 40
CODE_ATTEMPTS = 8
# A Party Night Pass that ran out, or was spent, between reading it and opening the room.
PASS_ENDED_WORDS = "Your Party Night Pass has ended, so this room can't open on it."


class EndReason:
    HOST = "host"
    TIME = "time"
    NO_SPEAKER = "no_speaker"


@dataclass(frozen=True)
class OpenedRoom:
    room: Room
    code: str = field(repr=False)  # shown as XXXX-XXXX; never in repr


@dataclass(frozen=True)
class EndedRoom:
    room_id: str
    workspace_id: str
    reason: str


_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def clean_room_name(name: str | None) -> str:
    # Whitespace first, so a tab or newline between words becomes a space, not nothing.
    text = _CONTROL.sub("", _SPACES.sub(" ", name or "")).strip()
    if not text or len(text) > ROOM_NAME_MAX:
        raise RoomError(Refusal.INVALID_NAME)
    return text


def room_code(ctx: RoomContext, room: Room) -> str | None:
    """The room's current code for the host or a display, worked out from its seed."""
    if not room.live or room.code_seed is None:
        return None
    return codes.display(codes.derive(room.code_seed, ctx.pepper))


def open_room(
    ctx: RoomContext,
    workspace_id: str,
    name: str,
    settings: RoomSettings | Mapping[str, Any] | None = None,
    *,
    now: float | None = None,
) -> OpenedRoom:
    entitlement = ctx.plans.rooms_entitlement(workspace_id)
    if not entitlement.allowed:
        if entitlement.first_free_state == first_free.IN_USE:
            raise RoomError(Refusal.ALREADY_OPEN, first_free.OPEN_WORDS)
        if entitlement.refusal == Refusal.MONTHLY_ROOMS_USED:
            # v3: this month's rooms are used, in words that name what opens more
            raise RoomError(Refusal.MONTHLY_ROOMS_USED, entitlement.message)
        if entitlement.first_free_state == first_free.USED:
            raise RoomError(Refusal.FREE_ROOM_USED, entitlement.message)
        raise RoomError(Refusal.NOT_PREMIUM, entitlement.message)
    if settings is None:
        settings = RoomSettings()
    elif not isinstance(settings, RoomSettings):
        settings = RoomSettings.from_json(settings)
    settings = settings.within(entitlement)
    name = clean_room_name(name)
    if ctx.catalog.count_requestable(workspace_id, settings.crate) <= 0:
        # ADR-0475 D30: no device open yet, but the account has songs: the room opens and its
        # guests are told the host is choosing where the music plays
        waiting = getattr(ctx.catalog, "songs_waiting_for_a_speaker", None)
        if not (callable(waiting) and waiting(workspace_id, settings.crate) > 0):
            raise RoomError(Refusal.NO_SONGS)
    try:
        return _open(ctx, workspace_id, name, settings, entitlement.first_free, now,
                     party=entitlement.party_pass)
    except first_free.SpentElsewhere:
        # the same person or email has had a free room in another workspace: say so from now
        # on, in its own transaction, since the one that tried has rolled back
        first_free.note_spent(ctx.engine, workspace_id, now)
        raise


def _open(
    ctx: RoomContext,
    workspace_id: str,
    name: str,
    settings: RoomSettings,
    free: bool,
    now: float | None,
    *,
    party: bool = False,
) -> OpenedRoom:
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        current = current_room_row(conn, workspace_id)
        if current is not None:
            # a second press on the free room hears that; a room from a plan the host has since
            # left is an ordinary open room, and ending it does let them open their free one
            mine = free and first_free.is_free_room(conn, workspace_id, current["id"])
            raise RoomError(Refusal.ALREADY_OPEN, first_free.OPEN_WORDS if mine else None)
        room_id = new_id()
        if free:
            # spent here, with the room: two presses at once open one room, and a room that
            # fails to open below takes this back with it
            first_free.claim(conn, ctx.pepper, workspace_id, room_id, now)
        if party and not party_pass.claim(conn, workspace_id, room_id, now):
            # the pass ran out (or was spent) between reading it and opening: nothing opens
            raise RoomError(Refusal.NOT_PREMIUM, PASS_ENDED_WORDS)
        for _ in range(CODE_ATTEMPTS):
            seed = codes.new_seed()
            code = codes.derive(seed, ctx.pepper)
            values = {
                "id": room_id,
                "workspace_id": workspace_id,
                "code_hash": codes.code_hash(code, ctx.pepper),
                "code_seed": seed,
                "name": name,
                "status": RoomStatus.OPEN.value,
                "settings": settings.to_json(),
                "created_at": now,
                "ends_at": now + settings.max_hours * 3600,
                "last_speaker_seen_at": now,
            }
            if passes_unique(conn, sa.insert(rooms).values(**values)):
                break
            # Either the code is taken (by a live room, or one closed under 30 days ago) or a
            # second room opened at the same moment.
            if current_room_row(conn, workspace_id) is not None:
                raise RoomError(Refusal.ALREADY_OPEN)
        else:
            raise RuntimeError("Couldn't find an unused room code")
        room = load_room(conn, workspace_id, room_id)
        ctx.publish(conn, room, "room.opened")
        if free:
            ctx.publish(conn, room, first_free.EVENT, {"state": first_free.IN_USE})
    return OpenedRoom(room, codes.display(code))


def current_room(ctx: RoomContext, workspace_id: str) -> Room | None:
    """The workspace's open or locked room, if it has one."""
    with transaction(ctx.engine, workspace_id) as conn:
        row = current_room_row(conn, workspace_id)
        return room_from_row(row) if row else None


def lock(ctx: RoomContext, workspace_id: str, room_id: str) -> Room:
    """No new guests until unlocked; guests already in carry on."""
    return _set_status(ctx, workspace_id, room_id, RoomStatus.LOCKED)


def unlock(ctx: RoomContext, workspace_id: str, room_id: str) -> Room:
    return _set_status(ctx, workspace_id, room_id, RoomStatus.OPEN)


def _set_status(ctx: RoomContext, workspace_id: str, room_id: str, status: RoomStatus) -> Room:
    with transaction(ctx.engine, workspace_id) as conn:
        room = live_room(conn, workspace_id, room_id)
        if room.status is not status:
            save_room(conn, room.id, status=status)
            room = load_room(conn, workspace_id, room_id)
            ctx.publish(conn, room, "room.updated", {"status": status.value})
        return room


def rotate_code(
    ctx: RoomContext, workspace_id: str, room_id: str, *, remove_everyone: bool = False
) -> str:
    """A new code; the old one stops working now. Returns the new code as XXXX-XXXX."""
    with transaction(ctx.engine, workspace_id) as conn:
        room = live_room(conn, workspace_id, room_id)
        for _ in range(CODE_ATTEMPTS):
            seed = codes.new_seed()
            code = codes.derive(seed, ctx.pepper)
            statement = (
                sa.update(rooms)
                .where(rooms.c.id == room.id)
                .values(code_seed=seed, code_hash=codes.code_hash(code, ctx.pepper))
            )
            if passes_unique(conn, statement):
                break
        else:
            raise RuntimeError("Couldn't find an unused room code")
        if remove_everyone:
            conn.execute(
                sa.update(room_guests)
                .where(
                    room_guests.c.room_id == room.id,
                    room_guests.c.status.in_([GuestStatus.ACTIVE.value, GuestStatus.PENDING.value]),
                )
                .values(status=GuestStatus.REMOVED.value)
            )
        ctx.publish(conn, room, "room.updated", {"code_changed": True})
    return codes.display(code)


def update_settings(
    ctx: RoomContext,
    workspace_id: str,
    room_id: str,
    settings: RoomSettings | Mapping[str, Any],
    *,
    partial: bool = False,
) -> Room:
    """Change an open room's settings. The plan limits copied in at opening can only go down.
    Turning the big screen off unpairs any display.

    `partial`: `settings` names only what changed, and is laid over the room's settings as
    they are under the room's row lock. Two changes sent close together (the page saves each
    one as it is made) then both land; merging before the lock let the second overwrite the
    first with the settings it had read earlier."""
    if not partial and not isinstance(settings, RoomSettings):
        settings = RoomSettings.from_json(settings)
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, None)
        room = live_room(conn, workspace_id, room_id)
        if partial:
            change = settings.to_json() if isinstance(settings, RoomSettings) else settings
            settings = RoomSettings.from_json({**room.settings.to_json(), **change})
        settings = settings.keeping_limits_of(room.settings)
        ends_at = min(room.ends_at, room.created_at + settings.max_hours * 3600)
        save_room(conn, room.id, settings=settings, ends_at=ends_at)
        if room.settings.display and not settings.display:
            expire_displays(conn, room, now)
        room = load_room(conn, workspace_id, room_id)
        ctx.publish(conn, room, "room.updated", {"settings": True})
    pump(ctx, workspace_id, room_id)
    return room


def end_room(
    ctx: RoomContext,
    workspace_id: str,
    room_id: str,
    *,
    reason: str = EndReason.HOST,
    now: float | None = None,
) -> Room:
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = load_room(conn, workspace_id, room_id, lock=True)
        if not room.live:
            return room
        withdrawn = end_in(conn, ctx, room, now, reason)
        room = load_room(conn, workspace_id, room_id)
    withdraw_from_planner(ctx, workspace_id, withdrawn)
    return room


def end_in(
    conn: Connection, ctx: RoomContext, room: Room, now: float, reason: str
) -> list[str | None]:
    """End a locked, live room inside the caller's transaction. Returns the planner requests to
    withdraw once it commits."""
    save_room(conn, room.id, status=RoomStatus.ENDED, ended_at=now, end_reason=reason)
    withdrawn: list[str | None] = []
    # When the host adds each request by hand (the browser-first planner), an accepted request
    # nobody added is still only waiting: it leaves with the room, and the host's Requests list
    # hears `withdrawn`. A planner that schedules audio keeps what it was handed.
    host_adds = bool(getattr(ctx.planner, "host_adds_requests", False))
    for request in room_requests_where(conn, room, WAITING):
        handed_over = request.song_request_id is not None
        if request.status is RequestStatus.ACCEPTED and handed_over and not host_adds:
            continue  # the planner has it; it plays into the host's mix
        set_request(
            conn, request.id, status=RequestStatus.WITHDRAWN, reason="room_ended", resolved_at=now
        )
        withdrawn.append(request.song_request_id)
    expire_displays(conn, room, now)
    _rollup_crowd_signals(conn, room, now)
    from selecta.rooms.vibe_pulse import VIBE_PULSES

    VIBE_PULSES.clear_room(room.id)
    ctx.publish(conn, room, "room.ended", {"reason": reason})
    if first_free.is_free_room(conn, room.workspace_id, room.id):
        # the host's open pages read the account again: the free room is used now
        ctx.publish(conn, room, first_free.EVENT, {"state": first_free.USED})
    return withdrawn


def _rollup_crowd_signals(conn: Connection, room: Room, now: float) -> None:
    """Before guest rows are purged at 30 days, fold anonymized top-upvoted played requests
    (votes >= 2) and closed round winners into `crowd_marks` (`zone_key == ""`), zero guest PII."""
    from selecta.rooms.host_features import learns_from_guests

    if not learns_from_guests(room.settings):
        return
    from selecta.rooms import reactions
    from selecta.rooms.schema import room_requests, room_votes
    from selecta.rooms.social_schema import room_rounds

    rolled: dict[int, int] = {}
    upvoted = conn.execute(
        sa.select(room_requests.c.song_id, sa.func.count(room_votes.c.id).label("votes"))
        .select_from(
            room_requests.join(room_votes, room_votes.c.request_id == room_requests.c.id)
        )
        .where(
            room_requests.c.workspace_id == room.workspace_id,
            room_requests.c.room_id == room.id,
            room_requests.c.status == RequestStatus.PLAYED.value,
        )
        .group_by(room_requests.c.song_id)
        .having(sa.func.count(room_votes.c.id) >= 2)
    ).all()
    for song_id, votes in upvoted:
        sid = int(song_id)
        rolled[sid] = max(rolled.get(sid, 0), int(votes))

    winners = conn.execute(
        sa.select(room_rounds.c.winner_song_id).where(
            room_rounds.c.workspace_id == room.workspace_id,
            room_rounds.c.room_id == room.id,
            room_rounds.c.status == "closed",
            room_rounds.c.winner_song_id.is_not(None),
        )
    ).scalars()
    for song_id in winners:
        sid = int(song_id)
        rolled[sid] = max(rolled.get(sid, 0), 1)

    for song_id, weight in rolled.items():
        reactions._bump_mark(conn, room, (song_id, 0), now, loves=weight, rooms=1)


def expire_displays(conn: Connection, room: Room, now: float) -> None:
    conn.execute(
        sa.update(display_pairings)
        .where(display_pairings.c.room_id == room.id, display_pairings.c.expires_at > now)
        .values(expires_at=now)
    )


HOST_SEEN_EVERY_SECONDS = 60.0


def host_seen(
    ctx: RoomContext, workspace_id: str, room_id: str, *, now: float | None = None
) -> None:
    """The host's signed-in browser just read the room. In the browser-first Cloud the host's
    browser is the speaker, and it holds a server lease only while a mix is playing, so a host
    who is between mixes (or on another page) still counts as there: the room is not ended for
    having "no speaker" while its host keeps checking in. Written at most once a minute."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        conn.execute(
            sa.update(rooms)
            .where(
                rooms.c.workspace_id == workspace_id,
                rooms.c.id == room_id,
                rooms.c.status.in_([status.value for status in LIVE]),
                sa.or_(
                    rooms.c.last_speaker_seen_at.is_(None),
                    rooms.c.last_speaker_seen_at < now - HOST_SEEN_EVERY_SECONDS,
                ),
            )
            .values(last_speaker_seen_at=now)
        )


def expire_rooms(ctx: RoomContext, *, now: float | None = None) -> list[EndedRoom]:
    """The regular sweep: end rooms past their hours or with neither a speaker nor the host's
    browser seen for too long (`host_seen`), note when a speaker was last seen, and hand waiting
    requests to the planner as the cap allows.

    It looks across every workspace, so the listing needs the maintenance database role.
    """
    with transaction(ctx.engine) as conn:
        now = resolve_now(conn, now)
        live = conn.execute(
            sa.select(rooms.c.id, rooms.c.workspace_id).where(
                rooms.c.status.in_([status.value for status in LIVE])
            )
        ).all()
    ended: list[EndedRoom] = []
    for room_id, workspace_id in live:
        online = ctx.speakers.speaker_online(workspace_id)
        withdrawn: list[str | None] = []
        reason = None
        with transaction(ctx.engine, workspace_id) as conn:
            room = load_room(conn, workspace_id, room_id, lock=True)
            if not room.live:
                continue
            if online:
                save_room(conn, room.id, last_speaker_seen_at=now)
            last_seen = now if online else (room.last_speaker_seen_at or room.created_at)
            if now >= room.ends_at:
                reason = EndReason.TIME
            elif now - last_seen >= room.settings.no_speaker_minutes * 60:
                reason = EndReason.NO_SPEAKER
            if reason is not None:
                withdrawn = end_in(conn, ctx, room, now, reason)
        if reason is not None:
            withdraw_from_planner(ctx, workspace_id, withdrawn)
            ended.append(EndedRoom(room_id, workspace_id, reason))
        else:
            pump(ctx, workspace_id, room_id, now=now)
    return ended
