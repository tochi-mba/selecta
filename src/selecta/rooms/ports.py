"""How Rooms talk to the rest of Selecta without importing it.

The host's library, the request planner, the plan and the speaker all live elsewhere. Rooms only
see them through these small interfaces, so the musical work stays with today's planner and a
room never reaches past what a guest may see.

Song ids are today's integer song ids. A planner request id is opaque here and kept as text.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.engine import Connection


@dataclass(frozen=True)
class SongSummary:
    """All a guest ever learns about a song."""

    song_id: int
    title: str
    artist: str
    length_s: float


def song_json(song: SongSummary | None) -> dict[str, Any] | None:
    """A song as the guest page and the pulse send it: the summary's four fields, or None."""
    if song is None:
        return None
    return {
        "song_id": song.song_id,
        "title": song.title,
        "artist": song.artist,
        "length_s": song.length_s,
    }


class SongCatalogPort(Protocol):
    def is_requestable(self, workspace_id: str, song_id: int) -> bool:
        """Mix-ready and not set aside, never-play or unanalysed."""
        ...

    def search(
        self, workspace_id: str, query: str, crate: frozenset[int] | None, limit: int
    ) -> list[SongSummary]: ...

    def last_played_at(self, workspace_id: str, song_id: int) -> float | None:
        """Epoch seconds the song last played in the host's mix, if it has."""
        ...

    def count_requestable(self, workspace_id: str, crate: frozenset[int] | None) -> int: ...

    def describe(self, workspace_id: str, song_ids: Collection[int]) -> Mapping[int, SongSummary]:
        """Title, artist and length for songs already requested, to show them back."""
        ...


class PlannerUnavailable(RuntimeError):
    """There is no planner for this workspace at all, so handing the request over again can't
    help. The room marks the request as not fitting instead of retrying it for ever."""


class RequestPlannerPort(Protocol):
    def submit(
        self,
        workspace_id: str,
        song_id: int,
        *,
        source: str = "room",
        room_id: str,
        guest_id: str,
    ) -> str:
        """Make a `song_requests` row for the planner and return its id."""
        ...

    def withdraw(self, workspace_id: str, song_request_id: str) -> None: ...


@dataclass(frozen=True)
class RoomEntitlement:
    allowed: bool
    max_guests: int = 100
    max_hours: float = 12.0
    renders_per_hour: int = 60
    # The first room is on us (`rooms.first_free`): `first_free` when opening a room now would
    # spend the workspace's free one, and where that free room stands (available, in_use, used)
    # for a workspace whose plan has no Rooms. Both empty for a plan with Rooms.
    first_free: bool = False
    first_free_state: str | None = None
    # A Party Night Pass (`billing.party_pass`): opening a room now spends it, on Pro's terms.
    party_pass: bool = False
    # Why a room can't open now, beyond the free room's state: a `Refusal` code (the plan's rooms
    # for this month are used, say) and the words that name the plan or pass that opens more.
    refusal: str | None = None
    message: str | None = None
    # T-20261130-b4c0: the Rooms flags the room opens with (its plan's, a pass's or the free
    # room's). They are copied into the room's settings and kept until it ends, whatever
    # happens to the plan meanwhile (`rooms.keep_opening_features`).
    room_flags: frozenset[str] = frozenset()


class PlanPort(Protocol):
    def rooms_entitlement(self, workspace_id: str) -> RoomEntitlement: ...


class SpeakerPort(Protocol):
    def speaker_online(self, workspace_id: str) -> bool: ...


@dataclass(frozen=True)
class NowPlaying:
    """The song the speaker is on, and what follows it.

    `current` is the loaded song, playing or paused; None when nothing is loaded or the music
    was stopped. The rest says which play of it this is (ADR-0488): a source that cannot say
    leaves the defaults, and the room then tells plays apart by song alone.
    """

    current: SongSummary | None
    up_next: tuple[SongSummary, ...] = ()
    state: str = "playing"  # playing or paused; only read while `current` is set
    mix_key: str = ""  # the mix revision the speaker named, if any
    song_index: int | None = None  # where in the programme the song sits
    offset_s: float | None = None  # how far into the song the speaker is

    @property
    def paused(self) -> bool:
        return self.current is not None and self.state != "playing"


class NowPlayingPort(Protocol):
    def now_playing(self, workspace_id: str) -> NowPlaying: ...

    def minutes_until(self, workspace_id: str, song_request_id: str) -> float | None:
        """Roughly when a planned request will play, for "playing in about 12 min"."""
        ...


class RoomEventsPort(Protocol):
    """Called inside the transaction that made the change, so an outbox row can join it."""

    def publish(
        self,
        conn: Connection,
        workspace_id: str,
        room_id: str,
        kind: str,
        payload: Mapping[str, Any],
    ) -> None: ...


class NoRoomEvents:
    def publish(
        self,
        conn: Connection,
        workspace_id: str,
        room_id: str,
        kind: str,
        payload: Mapping[str, Any],
    ) -> None:
        return None


class NothingPlaying:
    """For when no now-playing source is wired in."""

    def now_playing(self, workspace_id: str) -> NowPlaying:
        return NowPlaying(None)

    def minutes_until(self, workspace_id: str, song_request_id: str) -> float | None:
        return None
