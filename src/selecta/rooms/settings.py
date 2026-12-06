"""A room's settings, with the defaults from the proposal (11A.2).

Anyone with the code can join, requests are accepted automatically from all mix-ready songs, each
guest can have three requests waiting and ask for twenty an hour, a song that played can't be
asked for again for twenty minutes, at most fifty wait in the room, votes are on, nicknames are
seen by the host only, there is no big screen, and the room ends after twelve hours or an hour
with neither a speaker nor the host's browser online.

The host chooses the per-guest numbers: 1 to 20 waiting at once, and 1 to 60 an hour or no hourly
limit at all (stored as 0). These are not plan limits. A room that is already open keeps the
numbers it was saved with; only the defaults for new rooms are set here.

The plan's limits (guests, hours, request renders an hour) are copied into the settings when the
room opens, so a host who downgrades mid-party keeps the room they opened until it ends.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from selecta.roomsocial import dedications

if TYPE_CHECKING:
    from selecta.rooms.ports import RoomEntitlement

MAX_CRATE_SONGS = 20_000


class JoinMode(StrEnum):
    ANYONE = "anyone"
    APPROVE = "approve"  # the host lets each new guest in
    LOCKED = "locked"  # no new guests


class RequestMode(StrEnum):
    AUTO = "auto"
    APPROVE = "approve"  # the host approves each request
    OFF = "off"  # a watch-only room


# The range each number may take, whatever the host asks for.
BOUNDS: dict[str, tuple[float, float]] = {
    "pending_per_guest": (1, 20),
    "requests_per_guest_per_hour": (0, 60),  # 0: no hourly limit
    "replay_cooldown_minutes": (0, 24 * 60),
    "pending_per_room": (1, 500),
    "max_hours": (0.5, 12),
    "no_speaker_minutes": (5, 12 * 60),
    "renders_per_hour": (1, 600),
    "max_guests": (1, 1000),
    "round_seconds": (30, 120),
    "round_every_songs": (0, 10),  # 0: only when the host starts one
}
# Settings that are simply on or off.
SWITCHES = (
    "votes",
    "names_shown",
    "display",
    "keeps",
    "reactions",
    "rounds",
    "round_auto_add",
    "dedications",
    "recap",
    "screen_rounds",
    "screen_reactions",
    "screen_dedications",
    "screen_recap",
    "host_invite",
    "learn_from_guests",
)


@dataclass(frozen=True)
class RoomSettings:
    join_mode: JoinMode = JoinMode.ANYONE
    request_mode: RequestMode = RequestMode.AUTO
    crate_song_ids: tuple[int, ...] | None = None  # None: every mix-ready song
    pending_per_guest: int = 3
    requests_per_guest_per_hour: int = 20  # 0: no hourly limit
    replay_cooldown_minutes: int = 20
    pending_per_room: int = 50
    votes: bool = True
    names_shown: bool = False  # nicknames seen by the host only
    display: bool = False
    max_hours: float = 12.0
    no_speaker_minutes: int = 60
    renders_per_hour: int = 60
    max_guests: int = 100
    # What the room does together (ADR-0488). Each one also needs its flag on for the host.
    keeps: bool = True  # a heart keeps the playing song on the guest's own phone
    reactions: bool = True  # love and blend taps, shown as counts
    rounds: bool = True  # the room votes for the next song
    round_seconds: int = 45  # how long a vote stays open
    round_every_songs: int = 0  # a vote by itself every so many songs; 0: only when started
    round_auto_add: bool = True  # the winner goes into the mix without a tap from the host
    dedications: bool = True  # a line from the fixed list on a guest's own request
    dedications_hidden: tuple[str, ...] = ()  # lines this host has switched off
    recap: bool = True  # tonight in numbers, when the room ends
    # What a paired big screen adds. Every feature works on phones alone, so these only say
    # whether the screen joins in; they are offered to the host only while a screen is paired.
    screen_rounds: bool = True
    screen_reactions: bool = True
    screen_dedications: bool = True
    screen_recap: bool = True
    # `rooms.guest_invite`: once a guest's request has been accepted, their page shows one small
    # link, "Host your own night with SelectaDJ". The host can take it off their room.
    host_invite: bool = True
    # Whether guests' song/blend reactions feed into this account's long-term DJ engine memory.
    # Off keeps the room isolated (live counts & recap still work, zero effect on personal engine).
    # Unticked for a new room (T-20261129-20f7); `host_features.learns_from_guests` reads it, and
    # with `rooms.learn_from_guests` off rooms learn as they always did.
    learn_from_guests: bool = False
    # T-20261130-b4c0: the Rooms flags this room opened with, set from the plan at opening
    # (`within`) and never by the host (`keeping_limits_of` keeps them). While the room runs the
    # host keeps them even if the plan drops (`rooms.keep_opening_features`).
    opened_with: tuple[str, ...] = ()

    @property
    def crate(self) -> frozenset[int] | None:
        return None if self.crate_song_ids is None else frozenset(self.crate_song_ids)

    def to_json(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["join_mode"] = self.join_mode.value
        raw["request_mode"] = self.request_mode.value
        raw["crate_song_ids"] = None if self.crate_song_ids is None else list(self.crate_song_ids)
        raw["dedications_hidden"] = list(self.dedications_hidden)
        raw["opened_with"] = list(self.opened_with)
        return raw

    @classmethod
    def from_json(cls, raw: Mapping[str, Any] | None) -> RoomSettings:
        """Settings from stored or submitted JSON. Unknown keys are ignored and missing ones take
        the default; a value of the wrong kind raises `ValueError`."""
        raw = dict(raw or {})
        values: dict[str, Any] = {}
        for field in fields(cls):
            if field.name not in raw:
                continue
            value = raw[field.name]
            if field.name == "join_mode":
                values[field.name] = JoinMode(value)
            elif field.name == "request_mode":
                values[field.name] = RequestMode(value)
            elif field.name == "crate_song_ids":
                values[field.name] = _crate(value)
            elif field.name in SWITCHES:
                if not isinstance(value, bool):
                    raise ValueError(f"{field.name} must be true or false")
                values[field.name] = value
            elif field.name == "dedications_hidden":
                if not isinstance(value, (list, tuple)):
                    raise ValueError("dedications_hidden must be a list of dedication lines")
                # Ids this list does not have are dropped, so a line retired later never
                # leaves a setting nobody can clear.
                values[field.name] = dedications.known_ids(value)
            elif field.name == "opened_with":
                if not isinstance(value, (list, tuple)) or not all(
                    isinstance(item, str) for item in value
                ):
                    raise ValueError("opened_with must be a list of flag ids")
                values[field.name] = tuple(sorted(set(value)))
            else:
                values[field.name] = _number(field.name, value, float_ok=field.name == "max_hours")
        return cls(**values).checked()

    def checked(self) -> RoomSettings:
        """The same settings with every number pulled inside its allowed range."""
        changes: dict[str, Any] = {}
        for name, (low, high) in BOUNDS.items():
            value = getattr(self, name)
            clamped = min(max(value, low), high)
            if clamped != value:
                changes[name] = type(value)(clamped)
        if changes.get("round_every_songs", self.round_every_songs) == 1:
            # A vote after every single song would leave no song the room did not vote on.
            changes["round_every_songs"] = 2
        return replace(self, **changes) if changes else self

    def within(self, entitlement: RoomEntitlement) -> RoomSettings:
        """The same settings held to what the host's plan allows."""
        return replace(
            self,
            max_guests=min(self.max_guests, entitlement.max_guests),
            max_hours=min(self.max_hours, entitlement.max_hours),
            renders_per_hour=min(self.renders_per_hour, entitlement.renders_per_hour),
            opened_with=tuple(sorted(entitlement.room_flags)),
        ).checked()

    def keeping_limits_of(self, current: RoomSettings) -> RoomSettings:
        """New settings for an open room: the host can lower the plan limits copied in at
        opening, never raise them."""
        return replace(
            self,
            max_guests=min(self.max_guests, current.max_guests),
            max_hours=min(self.max_hours, current.max_hours),
            renders_per_hour=min(self.renders_per_hour, current.renders_per_hour),
            opened_with=current.opened_with,
        ).checked()


def _number(name: str, value: Any, *, float_ok: bool) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if float_ok:
        return float(value)
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{name} must be a whole number")
    return int(value)


def _crate(value: Any) -> tuple[int, ...] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("crate_song_ids must be a list of song ids")
    ids: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError("crate_song_ids must be a list of song ids")
        ids.append(item)
    unique = tuple(dict.fromkeys(ids))
    if len(unique) > MAX_CRATE_SONGS:
        raise ValueError(f"A crate can hold at most {MAX_CRATE_SONGS} songs")
    return unique
