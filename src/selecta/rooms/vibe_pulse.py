"""Positive-only Room Live Vibe Pulse (ADR-0488 compliant: zero negative taps, zero PII).

Guests tap an optional positive direction pill (`higher` = Lift energy, `steady` = Keep pace,
`chill` = Chill down). Votes live in a rolling 10-minute ephemeral window per room, one active
choice per guest (overwritten if changed), and are exposed only as anonymous counts. Nothing is
stored: a restart forgets the window, and an ended room's window is cleared.

A tap is held to the same rules as a heart (`reactions._tap`): the room must be live with
reactions on, and the guest let in and not put out.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Literal

from selecta.persistence import transaction
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.store import RoomContext, active_guest, live_room, resolve_guest, resolve_now

VibeDirection = Literal["higher", "steady", "chill"]
VALID_DIRECTIONS = frozenset({"higher", "steady", "chill"})
WINDOW_SECONDS = 600.0
MAX_ROOMS_TRACKED = 5000


class VibePulseStore:
    """Thread-safe ephemeral 10-minute rolling vibe window per live room."""

    def __init__(self, window_s: float = WINDOW_SECONDS) -> None:
        self._window = float(window_s)
        self._lock = threading.Lock()
        # room_id -> {guest_id: (direction, timestamp)}
        self._votes: dict[str, dict[str, tuple[str, float]]] = {}

    def record(
        self, room_id: str, guest_id: str, direction: str, *, now: float | None = None
    ) -> dict[str, Any]:
        if direction not in VALID_DIRECTIONS:
            raise ValueError(f"Unsupported vibe direction: {direction!r}")
        at = time.monotonic() if now is None else float(now)
        with self._lock:
            if len(self._votes) >= MAX_ROOMS_TRACKED and room_id not in self._votes:
                self._prune_locked(at)
            room_map = self._votes.setdefault(room_id, {})
            room_map[guest_id] = (direction, at)
            return self._summarize_locked(room_id, at)

    def summary(self, room_id: str, *, now: float | None = None) -> dict[str, Any]:
        at = time.monotonic() if now is None else float(now)
        with self._lock:
            return self._summarize_locked(room_id, at)

    def clear_room(self, room_id: str) -> None:
        with self._lock:
            self._votes.pop(room_id, None)

    def forget_guest(self, room_id: str, guest_id: str) -> None:
        with self._lock:
            room_map = self._votes.get(room_id)
            if room_map is not None:
                room_map.pop(guest_id, None)

    def _prune_locked(self, at: float) -> None:
        cutoff = at - self._window
        stale_rooms = []
        for rid, room_map in self._votes.items():
            for gid in [k for k, (_, ts) in room_map.items() if ts < cutoff]:
                del room_map[gid]
            if not room_map:
                stale_rooms.append(rid)
        for rid in stale_rooms:
            del self._votes[rid]

    def _summarize_locked(self, room_id: str, at: float) -> dict[str, Any]:
        room_map = self._votes.get(room_id)
        if not room_map:
            return {"higher": 0, "steady": 0, "chill": 0, "total": 0, "direction": None}
        cutoff = at - self._window
        counts = {"higher": 0, "steady": 0, "chill": 0}
        expired = []
        for gid, (direction, ts) in room_map.items():
            if ts < cutoff:
                expired.append(gid)
            elif direction in counts:
                counts[direction] += 1
        for gid in expired:
            del room_map[gid]
        total = sum(counts.values())
        dominant: str | None = None
        if total > 0:
            ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            if len(ranked) == 1 or ranked[0][1] > ranked[1][1]:
                dominant = ranked[0][0]
            else:
                dominant = "steady"
        return {**counts, "total": total, "direction": dominant}


VIBE_PULSES = VibePulseStore()


def cast(
    ctx: RoomContext, guest_token: str, direction: str, *, store: VibePulseStore = VIBE_PULSES
) -> dict[str, Any]:
    """This guest's direction for the room, checked as a heart is: refused when the room has
    ended, its reactions are off, or the guest is not (or no longer) in it."""
    if direction not in VALID_DIRECTIONS:
        raise RoomError(Refusal.NOT_ALLOWED)
    ref = resolve_guest(ctx, guest_token)
    with transaction(ctx.engine, ref.workspace_id) as conn:
        now = resolve_now(conn, None)
        room = live_room(conn, ref.workspace_id, ref.room_id)
        if not room.settings.reactions:
            raise RoomError(Refusal.FEATURE_OFF)
        active_guest(conn, room, ref.guest_id, now)
    return store.record(ref.room_id, ref.guest_id, direction)


__all__ = [
    "VALID_DIRECTIONS",
    "VIBE_PULSES",
    "VibeDirection",
    "VibePulseStore",
    "WINDOW_SECONDS",
    "cast",
]
