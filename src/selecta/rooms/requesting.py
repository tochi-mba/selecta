"""Guest requests, votes, and the host's decisions on them.

A guest picks a song from the host's requestable songs; there's no free text. The request is
checked against the room's crate and the library (mix-ready, not set aside), the replay cooldown,
and the limits the host set: by default three waiting requests per guest, twenty an hour, fifty
waiting in the room. A refusal says which limit was hit and when the guest can ask again. A guest
can send several songs together (`request_many`): the room is locked for the whole batch, each
song is checked in turn, and the answer says which were added and why any were not.

A song someone has already asked for doesn't make a second request: the new ask becomes a
vote. In an auto-accept room the request is accepted at once; otherwise the host approves or
passes it. Accepted requests reach the planner in round-robin order (see `planning`).

The planner tells the room what happened through `record_outcome`: played, couldn't fit, or the
song left the library. "Couldn't fit" isn't final: the host can approve it again later.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.persistence import new_id, transaction
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.planning import pump, queue_order, renders_left, withdraw_from_planner
from selecta.rooms.ports import SongSummary
from selecta.rooms.schema import room_requests, room_votes
from selecta.rooms.settings import RequestMode
from selecta.rooms.store import (
    PENDING,
    WAITING,
    Guest,
    RequestStatus,
    Room,
    RoomContext,
    RoomRequest,
    active_guest,
    live_room,
    load_request,
    load_room,
    passes_unique,
    recount_votes,
    request_from_row,
    resolve_guest,
    resolve_now,
    room_requests_where,
    set_request,
)

HOUR = 3600.0
SEARCH_LIMIT_MAX = 50
QUERY_MAX = 80
BATCH_MAX = 20  # songs in one multi-song submit: the most a guest can ever have waiting


class Outcome(StrEnum):
    PLAYED = "played"
    UNFIT = "unfit"
    SONG_GONE = "song_gone"


@dataclass(frozen=True)
class RequestOutcome:
    request: RoomRequest
    became_vote: bool = False  # someone had asked already; this ask became a vote for it
    already_queued: bool = False  # it was already waiting and nothing changed


@dataclass(frozen=True)
class Allowance:
    """How many more songs a guest can ask for right now, and which limit stops them at zero."""

    left: int
    refusal: Refusal | None = None
    message: str = ""
    retry_after_s: float | None = None


@dataclass(frozen=True)
class BatchItem:
    """One song of a multi-song submit: the request it made or joined, or why it wasn't added."""

    song_id: int
    outcome: RequestOutcome | None = None
    error: RoomError | None = None


def search(ctx: RoomContext, guest_token: str, query: str, limit: int = 20) -> list[SongSummary]:
    """Requestable songs matching what the guest typed: title, artist and length only."""
    ref = resolve_guest(ctx, guest_token)
    with transaction(ctx.engine, ref.workspace_id) as conn:
        now = resolve_now(conn, None)
        room = live_room(conn, ref.workspace_id, ref.room_id)
        active_guest(conn, room, ref.guest_id, now)
    limit = max(1, min(int(limit), SEARCH_LIMIT_MAX))
    return ctx.catalog.search(
        ref.workspace_id, (query or "").strip()[:QUERY_MAX], room.settings.crate, limit
    )


def request(
    ctx: RoomContext, guest_token: str, song_id: int, *, now: float | None = None
) -> RequestOutcome:
    """A guest asks for a song."""
    if isinstance(song_id, bool) or not isinstance(song_id, int):
        raise RoomError(Refusal.NOT_REQUESTABLE)
    ref = resolve_guest(ctx, guest_token)
    workspace_id = ref.workspace_id
    known = _look_up(ctx, workspace_id, [song_id])
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, workspace_id, ref.room_id)
        guest = active_guest(conn, room, ref.guest_id, now)
        if room.settings.request_mode is RequestMode.OFF:
            raise RoomError(Refusal.REQUESTS_OFF)
        existing = room_requests_where(conn, room, WAITING, song_id=song_id)
        if existing:
            outcome = _ask_again(conn, ctx, room, guest, existing[0], now)
        else:
            _check_song(conn, room, song_id, now, known[song_id])
            _check_limits(conn, room, guest, now)
            outcome = RequestOutcome(_create(conn, ctx, room, guest, song_id, now))
    if outcome.request.status is RequestStatus.ACCEPTED and not outcome.already_queued:
        pump(ctx, workspace_id, room.id, now=now)
        outcome = RequestOutcome(
            _reload(ctx, room, outcome.request.id), outcome.became_vote, outcome.already_queued
        )
    return outcome


def _ask_again(
    conn: Connection,
    ctx: RoomContext,
    room: Room,
    guest: Guest,
    existing: RoomRequest,
    now: float,
) -> RequestOutcome:
    if existing.guest_id == guest.id or not room.settings.votes:
        return RequestOutcome(existing, already_queued=True)
    _add_vote(conn, room, existing.id, guest.id, now)
    ctx.publish(conn, room, "room.request", {"request_id": existing.id})
    return RequestOutcome(load_request(conn, room, existing.id), became_vote=True)


@dataclass(frozen=True)
class _Known:
    """What the host's library says about a song, read before the room is locked."""

    requestable: bool
    last_played_at: float | None


def _look_up(ctx: RoomContext, workspace_id: str, song_ids: list[int]) -> dict[int, _Known]:
    """Ask the catalogue about each song, outside any Rooms transaction.

    The catalogue opens its own connection. Asked from inside the transaction that holds the
    room's lock, it waits on that very transaction: on SQLite (`BEGIN IMMEDIATE`) until the
    30 second busy timeout, which is how a guest's request hung with no answer. So the library
    is read first and the locked part only reads and writes Rooms' own tables."""
    known: dict[int, _Known] = {}
    for song_id in song_ids:
        if isinstance(song_id, bool) or not isinstance(song_id, int) or song_id in known:
            continue
        requestable = ctx.catalog.is_requestable(workspace_id, song_id)
        played = ctx.catalog.last_played_at(workspace_id, song_id) if requestable else None
        known[song_id] = _Known(requestable, played)
    return known


def _check_song(conn: Connection, room: Room, song_id: int, now: float, known: _Known) -> None:
    crate = room.settings.crate
    if crate is not None and song_id not in crate:
        raise RoomError(Refusal.NOT_REQUESTABLE)
    if not known.requestable:
        raise RoomError(Refusal.NOT_REQUESTABLE)
    cooldown = room.settings.replay_cooldown_minutes * 60.0
    if cooldown <= 0:
        return
    played_in_room = conn.execute(
        sa.select(sa.func.max(room_requests.c.resolved_at)).where(
            room_requests.c.room_id == room.id,
            room_requests.c.song_id == song_id,
            room_requests.c.status == RequestStatus.PLAYED.value,
        )
    ).scalar_one()
    played_in_mix = known.last_played_at
    last = max((t for t in (played_in_room, played_in_mix) if t is not None), default=None)
    if last is not None and now - last < cooldown:
        wait = cooldown - (now - last)
        raise RoomError(
            Refusal.COOLDOWN,
            f"That song played {_minutes(now - last)} ago. "
            f"It can be asked for again in about {_minutes(wait)}.",
            retry_after_s=wait,
        )


def _minutes(seconds: float) -> str:
    return f"{max(1, round(seconds / 60.0))} min"


def _songs(count: int) -> str:
    return "1 song" if count == 1 else f"{count} songs"


def _count(conn: Connection, *conditions: sa.ColumnElement[bool]) -> int:
    return conn.execute(
        sa.select(sa.func.count()).select_from(room_requests).where(*conditions)
    ).scalar_one()


def allowance(conn: Connection, room: Room, guest: Guest, now: float) -> Allowance:
    """What the room's limits leave this guest: the smallest of what's left of their waiting
    requests, their hour, and the room's own queue. At zero it names the limit that binds, in
    words for the guest, and when it frees up if that can be known."""
    settings = room.settings
    pending = [status.value for status in PENDING]
    mine = room_requests.c.guest_id == guest.id
    waiting = _count(conn, mine, room_requests.c.status.in_(pending))
    left = settings.pending_per_guest - waiting
    if left <= 0:
        return Allowance(
            0,
            Refusal.GUEST_PENDING_LIMIT,
            f"You have {_songs(waiting)} waiting, the most this room allows at once. "
            "You can ask again when the host adds one to the mix, or withdraw one.",
        )
    hourly = settings.requests_per_guest_per_hour
    if hourly > 0:
        asked, first = conn.execute(
            sa.select(sa.func.count(), sa.func.min(room_requests.c.created_at)).where(
                mine, room_requests.c.created_at > now - HOUR
            )
        ).one()
        if asked >= hourly:
            wait = max(1.0, first + HOUR - now)
            return Allowance(
                0,
                Refusal.GUEST_HOURLY_LIMIT,
                f"You've asked for {_songs(asked)} in the last hour, the most this room allows. "
                f"You can ask again in about {_minutes(wait)}.",
                wait,
            )
        left = min(left, hourly - asked)
    in_room = _count(conn, room_requests.c.room_id == room.id, room_requests.c.status.in_(pending))
    if in_room >= settings.pending_per_room:
        return Allowance(
            0,
            Refusal.ROOM_BUSY,
            f"{in_room} requests are waiting in this room, the most it holds. "
            "You can ask again when the host has added some to the mix.",
        )
    return Allowance(min(left, settings.pending_per_room - in_room))


def _check_limits(conn: Connection, room: Room, guest: Guest, now: float) -> None:
    left = allowance(conn, room, guest, now)
    if left.refusal is not None:
        raise RoomError(left.refusal, left.message, retry_after_s=left.retry_after_s)


def request_many(
    ctx: RoomContext, guest_token: str, song_ids: list[int], *, now: float | None = None
) -> list[BatchItem]:
    """A guest sends several songs together. The room stays locked for the whole batch, so the
    limits hold exactly: songs are taken in the order given until a limit is reached, and every
    song gets its own answer (added, a vote, already waiting, or why not)."""
    wanted = list(dict.fromkeys(song_ids))[:BATCH_MAX]
    ref = resolve_guest(ctx, guest_token)
    workspace_id = ref.workspace_id
    items: list[BatchItem] = []
    known = _look_up(ctx, workspace_id, wanted)
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, workspace_id, ref.room_id)
        guest = active_guest(conn, room, ref.guest_id, now)
        if room.settings.request_mode is RequestMode.OFF:
            raise RoomError(Refusal.REQUESTS_OFF)
        for song_id in wanted:
            try:
                if isinstance(song_id, bool) or not isinstance(song_id, int):
                    raise RoomError(Refusal.NOT_REQUESTABLE)
                existing = room_requests_where(conn, room, WAITING, song_id=song_id)
                if existing:
                    outcome = _ask_again(conn, ctx, room, guest, existing[0], now)
                else:
                    _check_song(conn, room, song_id, now, known[song_id])
                    _check_limits(conn, room, guest, now)
                    outcome = RequestOutcome(_create(conn, ctx, room, guest, song_id, now))
                items.append(BatchItem(song_id, outcome))
            except RoomError as error:
                # nothing was written for this song; the ones before it stand
                items.append(BatchItem(song_id, error=error))
    if any(
        item.outcome is not None
        and item.outcome.request.status is RequestStatus.ACCEPTED
        and not item.outcome.already_queued
        for item in items
    ):
        pump(ctx, workspace_id, room.id, now=now)
    return items


def _create(
    conn: Connection, ctx: RoomContext, room: Room, guest: Guest, song_id: int, now: float
) -> RoomRequest:
    auto = room.settings.request_mode is RequestMode.AUTO
    request_id = new_id()
    conn.execute(
        sa.insert(room_requests).values(
            id=request_id,
            room_id=room.id,
            workspace_id=room.workspace_id,
            guest_id=guest.id,
            song_id=song_id,
            status=(RequestStatus.ACCEPTED if auto else RequestStatus.SENT).value,
            votes=0,
            created_at=now,
            approved_at=now if auto else None,
        )
    )
    # Asking counts as wanting it: forty guests asking for one song is one request, forty votes.
    _add_vote(conn, room, request_id, guest.id, now)
    ctx.publish(conn, room, "room.request", {"request_id": request_id})
    return load_request(conn, room, request_id)


def _add_vote(conn: Connection, room: Room, request_id: str, guest_id: str, now: float) -> None:
    passes_unique(
        conn,
        sa.insert(room_votes).values(
            id=new_id(),
            room_id=room.id,
            workspace_id=room.workspace_id,
            request_id=request_id,
            guest_id=guest_id,
            created_at=now,
        ),
    )
    recount_votes(conn, [request_id])


def _reload(ctx: RoomContext, room: Room, request_id: str) -> RoomRequest:
    with transaction(ctx.engine, room.workspace_id) as conn:
        return load_request(conn, room, request_id)


def vote(
    ctx: RoomContext, guest_token: str, request_id: str, *, now: float | None = None
) -> RoomRequest:
    """Upvote a waiting request. Voting twice counts once."""
    ref = resolve_guest(ctx, guest_token)
    with transaction(ctx.engine, ref.workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, ref.workspace_id, ref.room_id)
        guest = active_guest(conn, room, ref.guest_id, now)
        if not room.settings.votes:
            raise RoomError(Refusal.VOTES_OFF)
        target = load_request(conn, room, request_id)
        if target.status not in PENDING:
            raise RoomError(Refusal.NOT_ALLOWED)
        _add_vote(conn, room, target.id, guest.id, now)
        ctx.publish(conn, room, "room.request", {"request_id": target.id})
        return load_request(conn, room, target.id)


def unvote(ctx: RoomContext, guest_token: str, request_id: str) -> RoomRequest:
    """Take a vote back. A guest's ask for their own request can't be taken back this way;
    withdrawing the request does that."""
    ref = resolve_guest(ctx, guest_token)
    with transaction(ctx.engine, ref.workspace_id) as conn:
        now = resolve_now(conn, None)
        room = live_room(conn, ref.workspace_id, ref.room_id)
        guest = active_guest(conn, room, ref.guest_id, now)
        target = load_request(conn, room, request_id)
        if target.guest_id != guest.id:
            conn.execute(
                sa.delete(room_votes).where(
                    room_votes.c.request_id == target.id, room_votes.c.guest_id == guest.id
                )
            )
            recount_votes(conn, [target.id])
            ctx.publish(conn, room, "room.request", {"request_id": target.id})
        return load_request(conn, room, target.id)


def withdraw(
    ctx: RoomContext, guest_token: str, request_id: str, *, now: float | None = None
) -> RoomRequest:
    """A guest takes back their own request."""
    ref = resolve_guest(ctx, guest_token)
    with transaction(ctx.engine, ref.workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, ref.workspace_id, ref.room_id)
        guest = active_guest(conn, room, ref.guest_id, now)
        target = load_request(conn, room, request_id)
        if target.guest_id != guest.id:
            raise RoomError(Refusal.NO_SUCH_REQUEST)
        if target.status not in WAITING:
            raise RoomError(Refusal.NOT_ALLOWED)
        set_request(
            conn, target.id, status=RequestStatus.WITHDRAWN, reason="guest", resolved_at=now
        )
        ctx.publish(conn, room, "room.request", {"request_id": target.id})
        done = load_request(conn, room, target.id)
    withdraw_from_planner(ctx, ref.workspace_id, [target.song_request_id])
    pump(ctx, ref.workspace_id, room.id, now=now)
    return done


def approve(
    ctx: RoomContext,
    workspace_id: str,
    room_id: str,
    request_id: str,
    *,
    now: float | None = None,
) -> RoomRequest:
    """The host accepts a request: one that was sent, or one that couldn't fit before."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, workspace_id, room_id)
        target = load_request(conn, room, request_id)
        if target.status is RequestStatus.UNFIT:
            # It stopped counting as waiting when it couldn't fit; taking it back must not put
            # the guest or the room over their limits. It goes through the planner queue again,
            # so the planner's window and the render cap hold too.
            _check_reapproval(conn, room, target)
            set_request(
                conn,
                target.id,
                status=RequestStatus.ACCEPTED,
                approved_at=now,
                reason=None,
                song_request_id=None,
                submitted_at=None,
            )
            ctx.publish(conn, room, "room.request", {"request_id": target.id})
        elif target.status is RequestStatus.SENT:
            set_request(
                conn, target.id, status=RequestStatus.ACCEPTED, approved_at=now, reason=None
            )
            ctx.publish(conn, room, "room.request", {"request_id": target.id})
        elif target.status is not RequestStatus.ACCEPTED:
            raise RoomError(Refusal.NOT_ALLOWED)
    pump(ctx, workspace_id, room_id, now=now)
    return _reload(ctx, room, request_id)


def _check_reapproval(conn: Connection, room: Room, target: RoomRequest) -> None:
    pending = room_requests.c.status.in_([status.value for status in PENDING])
    mine = _count(conn, room_requests.c.guest_id == target.guest_id, pending)
    if mine >= room.settings.pending_per_guest:
        raise RoomError(
            Refusal.GUEST_PENDING_LIMIT,
            f"That guest already has {_songs(mine)} waiting, the most this room allows at once.",
        )
    if _count(conn, room_requests.c.room_id == room.id, pending) >= room.settings.pending_per_room:
        raise RoomError(
            Refusal.ROOM_BUSY, "The room already has as many requests waiting as it allows."
        )


def pass_request(
    ctx: RoomContext,
    workspace_id: str,
    room_id: str,
    request_id: str,
    *,
    now: float | None = None,
) -> RoomRequest:
    """The host passes on a request. The guest sees "The host passed on this one"."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, workspace_id, room_id)
        target = load_request(conn, room, request_id)
        if target.status not in WAITING:
            raise RoomError(Refusal.NOT_ALLOWED)
        set_request(conn, target.id, status=RequestStatus.PASSED, reason="host", resolved_at=now)
        ctx.publish(conn, room, "room.request", {"request_id": target.id})
        done = load_request(conn, room, target.id)
    withdraw_from_planner(ctx, workspace_id, [target.song_request_id])
    pump(ctx, workspace_id, room_id, now=now)
    return done


def take_back(
    ctx: RoomContext,
    workspace_id: str,
    room_id: str,
    request_id: str,
    was: RequestStatus | str,
    *,
    now: float | None = None,
) -> RoomRequest:
    """Undo the host's answer to a request: one taken (accepted) or passed goes back to what it
    was before (`was`: sent, accepted or unfit), as long as the room is live and the song has
    not played. A taken one is withdrawn from the planner; one put back to waiting counts
    against the guest's and the room's limits again, as taking an unfit one does."""
    was = RequestStatus(was)
    if was not in WAITING:
        raise RoomError(Refusal.NOT_ALLOWED)
    withdraw: str | None = None
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = live_room(conn, workspace_id, room_id)
        target = load_request(conn, room, request_id)
        if target.status is was:
            return target
        if target.status is RequestStatus.ACCEPTED and was is not RequestStatus.ACCEPTED:
            withdraw = target.song_request_id
        elif target.status is not RequestStatus.PASSED:
            # played, withdrawn by the guest, or answered again since: nothing to take back
            raise RoomError(Refusal.NOT_ALLOWED)
        elif was is not RequestStatus.UNFIT:
            _check_reapproval(conn, room, target)
        set_request(
            conn,
            target.id,
            status=was,
            reason=None,
            resolved_at=None,
            approved_at=now if was is RequestStatus.ACCEPTED else None,
            song_request_id=None,
            submitted_at=None,
        )
        ctx.publish(conn, room, "room.request", {"request_id": target.id})
    withdraw_from_planner(ctx, workspace_id, [withdraw])
    pump(ctx, workspace_id, room_id, now=now)
    return _reload(ctx, room, request_id)


def record_outcome(
    ctx: RoomContext,
    workspace_id: str,
    song_request_id: str,
    outcome: Outcome | str,
    *,
    now: float | None = None,
) -> RoomRequest | None:
    """What the planner did with a room request. None if it isn't a room request.

    The planner keeps one request per waiting song, so an ended room's request and a new room's
    request for the same song can share it; the outcome applies to each of them. The newest is
    returned."""
    outcome = Outcome(outcome)
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        targets = [
            request_from_row(row)
            for row in conn.execute(
                sa.select(room_requests)
                .where(
                    room_requests.c.workspace_id == workspace_id,
                    room_requests.c.song_request_id == str(song_request_id),
                    room_requests.c.status.in_([status.value for status in WAITING]),
                )
                .order_by(room_requests.c.created_at.desc(), room_requests.c.id.desc())
            ).mappings()
        ]
        if not targets:
            return None
        done: list[RoomRequest] = []
        live: dict[str, None] = {}
        for target in targets:
            room = load_room(conn, workspace_id, target.room_id, lock=True)
            if outcome is Outcome.PLAYED:
                set_request(conn, target.id, status=RequestStatus.PLAYED, resolved_at=now)
            elif outcome is Outcome.UNFIT and target.status is RequestStatus.ACCEPTED:
                set_request(conn, target.id, status=RequestStatus.UNFIT)
            elif outcome is Outcome.SONG_GONE:
                set_request(
                    conn,
                    target.id,
                    status=RequestStatus.WITHDRAWN,
                    reason="song_gone",
                    resolved_at=now,
                )
            ctx.publish(conn, room, "room.request", {"request_id": target.id})
            done.append(load_request(conn, room, target.id))
            if room.live:
                live[room.id] = None
    for room_id in live:
        pump(ctx, workspace_id, room_id, now=now)
    return done[0]


def song_removed(
    ctx: RoomContext, workspace_id: str, song_id: int, *, now: float | None = None
) -> list[RoomRequest]:
    """The host deleted or set aside a song: waiting requests for it are withdrawn, saying why,
    in every room that still has one (an ended room's request may still be with the planner)."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room_ids = sorted(
            set(
                conn.execute(
                    sa.select(room_requests.c.room_id).where(
                        room_requests.c.workspace_id == workspace_id,
                        room_requests.c.song_id == song_id,
                        room_requests.c.status.in_([status.value for status in WAITING]),
                    )
                ).scalars()
            )
        )
        affected: list[RoomRequest] = []
        live: list[str] = []
        for room_id in room_ids:
            room = load_room(conn, workspace_id, room_id, lock=True)
            for target in room_requests_where(conn, room, WAITING, song_id=song_id):
                set_request(
                    conn,
                    target.id,
                    status=RequestStatus.WITHDRAWN,
                    reason="song_gone",
                    resolved_at=now,
                )
                ctx.publish(conn, room, "room.request", {"request_id": target.id})
                affected.append(target)
            if room.live:
                live.append(room.id)
    withdraw_from_planner(ctx, workspace_id, [target.song_request_id for target in affected])
    for room_id in live:
        pump(ctx, workspace_id, room_id, now=now)
    return affected


def accepted_order(
    ctx: RoomContext, workspace_id: str, room_id: str, *, now: float | None = None
) -> list[RoomRequest]:
    """Accepted requests in the order they reach the mix: approval time, then votes, dealt
    round-robin across guests."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = load_room(conn, workspace_id, room_id)
        return queue_order(conn, room, now)


def room_renders_left(
    ctx: RoomContext, workspace_id: str, room_id: str, *, now: float | None = None
) -> int:
    """How many more requests the planner may take from this room this hour."""
    with transaction(ctx.engine, workspace_id) as conn:
        now = resolve_now(conn, now)
        room = load_room(conn, workspace_id, room_id)
        return renders_left(conn, room, now)
