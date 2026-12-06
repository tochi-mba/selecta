"""Cloud Lucy's data port: the only thing her WeftAI operations touch (`cloud_ops`).

One `CloudData` wraps one turn's `CloudCtx`. Make it once per turn and share it with every model
attempt of that turn: it holds what the turn has already read (the catalogue as typed rows, where
each song is kept, the current mix) and the record of what was proposed this turn, so a turn
that restarts on another model never proposes the same thing twice.

Reads stay in memory over what the turn loaded. Each first read is one short
`transaction(engine, workspace_id)`, so PostgreSQL's row-level security scopes it to the account.
The one write is a proposal revision (`cloud_proposals.add_revision`), with a statement timeout
where the database has one. Nothing here changes a mix: only the person's Save does.

Song text is untrusted. It is cleaned (`policy.clean_text`) and travels as data in typed rows.
A refusal is a `Refused` with one plain sentence the model can pass on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import Connection, Engine

from selecta.local_media import store, versions
from selecta.lucy import cloud_proposals, cloud_tools, policy
from selecta.lucy.cloud_tools import CloudCtx
from selecta.mix_contract import MAX_SONGS, NAME_LIMIT
from selecta.persistence import is_postgres, transaction

log = logging.getLogger("selecta.lucy.cloud")

MAX_QUERIES = 8
"""Searches one `tracks.search` runs at once, as `search_songs` allows today."""
PLACE_BATCH = 500
"""Song ids per read of where songs are kept; safely under every bound-variable limit."""
WRITE_TIMEOUT_MS = 5_000
"""The longest one statement of the proposal write may take on PostgreSQL."""
BASE_FIELDS = ("title", "artist", "album", "minutes", "never_play", "where")
MEASURED_FIELDS = ("bpm", "key", "energy", "blendable", "intro_bars", "outro_bars")
"""What analysis measured that a song carries (`lucy.cloud_measured`): its tempo, key and
energy, whether its beat is steady enough to beatmatch, and how many bars its intro and its
outro run (`measured_value`). Each is a field only when some song of the account has it."""
TAG_FIELDS = ("genre", "family", "year")
"""What a song's own file tags say (`lucy.cloud_tags`): its genre, the broad style family that
genre belongs to (`analysis.song.genre_family`) and its release year."""
ENERGY_STEPS = 10
"""Energy is given as a rank within the person's own library, 1 (calmest) to this (most
intense): the measurement has no fixed scale, and a rank is what ordering by energy needs."""
NEW_MIX, CHANGED_MIX = "new mix", "change to the current mix"


class Refused(Exception):
    """Something the port will not do, as one plain sentence.

    `message` is what the model reads, and may end by saying what to do next. `person` is what
    the step's activity card shows the person: the same sentence unless one is given, which a
    refusal does when its message names an operation or speaks to the model."""

    def __init__(self, message: str, person: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.person = message if person is None else person


class Said(str):
    """A notice for the model that may also have words for the person.

    It is the model's sentence wherever a string is wanted, so what the model reads never
    changes. `person` is what the step's activity card may show beside it, or None when the
    notice is only for the model. A plain string has no words for the person at all."""

    person: str | None

    def __new__(cls, model: str, person: str | None = None) -> Said:
        made = super().__new__(cls, model)
        made.person = person
        return made


def for_person(notices: Iterable[Any]) -> list[str]:
    """The words a step's card shows for these notices, in order: only the ones written for a
    person (`Said.person`). Anything else was written for the model and is left off."""
    return [words for words in (getattr(notice, "person", None) for notice in notices)
            if isinstance(words, str) and words]


class Track(BaseModel):
    """One song of the catalogue. Only measured facts: an unknown one is None, never a guess."""

    model_config = ConfigDict(frozen=True)

    id: int
    title: str
    artist: str
    album: str | None = None
    minutes: float | None = None
    never_play: bool = False
    where: Literal["device", "cloud"] | None = None
    """"cloud": kept in the cloud library. "device": an open device of the person's holds it
    now. None: neither is known, so it plays once a device that has it is open."""
    bpm: float | None = None
    key: str | None = None
    energy: int | None = None
    """1 (calmest) to `ENERGY_STEPS` (most intense), ranked within this library."""
    genre: str | None = None
    family: str | None = None
    year: int | None = None
    blendable: bool | None = None
    """True when the beat grid is steady enough for beatmatched blends; False for free tempo."""
    intro_bars: int | None = None
    """How many bars the intro runs, when analysis found one: a clean stretch to mix into."""
    outro_bars: int | None = None
    """How many bars the outro (or a closing break) runs, when analysis found one."""


class MixSong(BaseModel):
    """One song of the current mix, at its 1-based position."""

    model_config = ConfigDict(frozen=True)

    position: int
    song_id: int
    title: str
    artist: str
    minutes: float | None = None
    bpm: float | None = None
    key: str | None = None
    energy: int | None = None


class Mix(BaseModel):
    """One saved mix."""

    model_config = ConfigDict(frozen=True)

    name: str
    songs: int | None = None
    current: bool = False


@dataclass(frozen=True)
class CurrentMix:
    mix_id: str
    revision: str
    name: str
    songs: tuple[MixSong, ...]

    @property
    def minutes(self) -> int:
        return round(sum(song.minutes or 0 for song in self.songs))


def _songs(count: int) -> str:
    return "1 song" if count == 1 else f"{count} songs"


def label(artist: str, title: str) -> str:
    """How a song is written for the model and the person: a hyphen, never a dash character."""
    return f"{artist} - {title}"


def bound_statement(conn: Connection, ms: int = WRITE_TIMEOUT_MS) -> None:
    """Limit each statement of this transaction where the database can (PostgreSQL); SQLite
    has the engine's own busy timeout."""
    if is_postgres(conn):
        conn.execute(sa.text("SELECT set_config('statement_timeout', :ms, true)"),
                     {"ms": str(int(ms))})


def read_measured(engine: Engine, workspace_id: str) -> dict[int, dict[str, Any]]:
    """The account's measured facts by song id, the member's own corrections first: tempo,
    key, energy, loudness (LUFS), whether the tempo holds steady, and the sections analysis
    found (`cloud_measured.fact_of`). Tempo, key, energy (as a rank), a steady beat and the
    intro and outro runways become fields a model reads (`MEASURED_FIELDS`). An account with no
    measurements, or a database with no engine store yet, has none."""
    from selecta.lucy import cloud_measured

    return cloud_measured.read_all(engine, workspace_id)


def measured_value(fact: Mapping[str, Any], name: str) -> Any:
    """One of `MEASURED_FIELDS` as a song carries it, None when it was not measured. Whether
    the beat is steady enough to beatmatch is True or False; an intro or outro runway counts
    only when it has bars (analysis gives 0 for a song whose first or last section is no intro
    or outro, and for one with no sections at all, so 0 is never sent as if measured)."""
    value = fact.get(name)
    if name == "blendable":
        return value if isinstance(value, bool) else None
    if name in ("intro_bars", "outro_bars"):
        whole = isinstance(value, int) and not isinstance(value, bool)
        return value if whole and value > 0 else None
    return value


def energy_ranks(measured: Mapping[int, Mapping[str, Any]]) -> dict[int, int]:
    """Each measured song's energy as a rank in its library: 1 (calmest) to `ENERGY_STEPS`."""
    values = sorted((float(fact["energy"]), song_id) for song_id, fact in measured.items()
                    if isinstance(fact.get("energy"), int | float))
    if not values:
        return {}
    last = max(1, len(values) - 1)
    # halves round up, so the middle of three songs is 6, never the 5 of round-half-even
    return {song_id: 1 + int((ENERGY_STEPS - 1) * at / last + 0.5)
            for at, (_energy, song_id) in enumerate(values)}


def changed_order(
    order: list[int], *, add: Iterable[int] = (), position: int | None = None,
    remove: Iterable[int] = (), move: Iterable[int] = (), to: int | None = None,
    after_song: int | None = None,
) -> tuple[list[int], dict[str, Any]]:
    """A mix's order after one change, by `propose_mix_change`'s rules: removes first, then
    adds (a block right after `after_song`, else at the 1-based `position`, in front of the
    song there, else at the end; a song already there stays), then moves (a block to the
    1-based `to`). Also what happened, for the checks and notices."""
    removing = set(remove)
    absent = sorted(removing - set(order))
    after = [song for song in order if song not in removing]
    start = None if position is None else max(0, min(len(after), position - 1))
    if after_song is not None:
        if after_song in after:
            start = after.index(after_song) + 1
        else:  # the song itself is removed: the block goes where it was
            at = order.index(after_song) if after_song in order else len(order)
            start = sum(1 for song in order[:at] if song not in removing)
    added: list[int] = []
    already = 0
    for song in dict.fromkeys(add):
        if song in after:
            already += 1
            continue
        after.insert(len(after) if start is None else start + len(added), song)
        added.append(song)
    moving = [song for song in dict.fromkeys(move) if song in after] if to is not None else []
    for song in moving:
        after.remove(song)
    at = max(0, min(len(after), (to or 1) - 1))
    after[at:at] = moving
    return after, {"added": added, "already": already, "absent": absent,
                   "removing": len(removing), "moved": len(moving)}


_ALIASES = (
    (re.compile(r"\b(?:dnb|d\s*&\s*b|d\s*n\s*b|drum\s*(?:&|and|n|'n'|'n)\s*bass|drum'?n'?bass)\b"),
     "drum bass"),
    (re.compile(r"\br\s*&\s*b\b"), "rnb"),
    (re.compile(r"\bhip[\s-]+hop\b"), "hiphop"),
)
"""Short and spelled-out names of one style read the same way, in a search and in a genre tag:
"dnb", "D&B" and "Drum & Bass" are all "drum bass"."""


def _aliased(text: str) -> str:
    for pattern, said in _ALIASES:
        text = pattern.sub(said, text)
    return text


def _in_front(order: list[int], added: Iterable[int], now: MixSong | None,
              playing: int | None) -> int:
    """How many of the `added` songs come before the song playing now in `order` (its place
    nearest where it played, as the speaker finds it). 0 when nothing plays or it left."""
    if now is None or playing is None:
        return 0
    places = [at for at, song in enumerate(order) if song == now.song_id]
    if not places:
        return 0
    at = min(places, key=lambda place: abs(place - (playing - 1)))
    new = set(added)
    return sum(1 for song in order[:at] if song in new)


_UNREAD: Any = object()

REQUESTS_FLAG = "rooms.lucy_requests"
"""The plan flag Lucy asks before reading a room's requests (`billing.plans.ROOM_FEATURE_FLAGS`)."""


class CloudData:
    """One turn's view of one account. Not thread-safe: operations run one at a time."""

    def __init__(self, ctx: CloudCtx, *,
                 measured: Mapping[int, Mapping[str, Any]] | None = None,
                 facts: Any = None, tags: bool = False, room_requests: bool = True) -> None:
        self.ctx = ctx
        self.room_requests = room_requests
        """Whether the account's plan lets Lucy read its open room's requests
        (`REQUESTS_FLAG`, Pro rooms from plan catalogue v3; v1 and v2 keep it). Off, `room`
        reads nothing and answers None."""
        self.tags = tags
        """Whether songs carry their genre, style family and year (`lucy.cloud_tags`)."""
        self.facts = facts
        """The turn's `cloud_facts.Facts`, which `plans.list` and `account.me` answer from.
        Left out, those two say they could not read the account; nothing is made up."""
        self.done: dict[str, dict[str, Any]] = {}
        """Proposals written this turn, by what they would store: the first result of each."""
        self._measured: Mapping[int, Mapping[str, Any]] = measured or {}
        """Measured tempo and key by song id, only when the caller passes them in (for
        example `read_measured(engine, workspace_id)`). Left out, nothing measured is read,
        no song has a tempo or key, and neither is a field: what the AI provider is sent does
        not change until the caller chooses."""
        self._energy: dict[int, int] | None = None
        self._fields: tuple[str, ...] | None = None
        self._tracks: dict[int, Track] = {}
        self._where: dict[int, str | None] = {}
        self._index: list[tuple[dict[str, Any], str, str, str]] | None = None
        self._all: list[Track] | None = None
        self._mix: Any = _UNREAD
        self._mixes: list[Mix] | None = None
        self.room_id: str | None = None
        """The room the page named. Read only when it is this account's own open room
        (`cloud_requests.own_room`); with none named, the account's open room is read."""
        self._room: Any = _UNREAD
        self._taste: Any = _UNREAD
        self.page: Any = None
        """The page the message came from (`page_context`). Its word on what plays counts only
        when the account's playback session says nothing (`cloud_seeds.playing_position`)."""

    # The catalogue -------------------------------------------------------------------------

    def songs(self) -> list[Track]:
        """The whole catalogue as typed rows, by artist then title."""
        if self._all is None:
            rows = sorted(self.ctx.songs(), key=lambda song: (
                cloud_tools.fold(song["artist"]), cloud_tools.fold(song["title"]), song["id"]))
            self._all = self._typed(rows)
        return self._all

    def tracks_by_id(self, ids: Iterable[int]) -> list[Track]:
        """The songs with these ids that are still in the library, in the order given, as the
        same typed rows a search returns. An id that has left the library is left out."""
        by_id = self.ctx.by_id()
        return self._typed([by_id[one] for one in ids if one in by_id])

    def measured(self) -> Mapping[int, Mapping[str, Any]]:
        return self._measured

    def energy(self) -> dict[int, int]:
        """Each measured song's energy rank in this library (`energy_ranks`)."""
        if self._energy is None:
            self._energy = energy_ranks(self.measured())
        return self._energy

    def track_fields(self) -> tuple[str, ...]:
        """The fields this account's songs have: a tag only when some song has it (and
        `tags` is on), a measurement only when some song is measured."""
        if self._fields is None:
            songs = self.ctx.songs()
            known = {song["id"] for song in songs}
            facts = [fact for song_id, fact in self.measured().items() if song_id in known]
            tagged = tuple(name for name in TAG_FIELDS
                           if self.tags and any(self._tag(song, name) for song in songs))
            extra = tuple(name for name in MEASURED_FIELDS
                          if any(measured_value(fact, name) is not None for fact in facts))
            self._fields = BASE_FIELDS + tagged + extra
        return self._fields

    def library(self) -> dict[str, Any]:
        """Counts and the leading music artists, for the turn's library line; with `tags`, also
        how many songs have a genre from their own tags (`genre_known`), so Lucy never says a
        style is missing when the library simply doesn't say."""
        summary = cloud_tools.library_summary(self.ctx)
        if self.tags:
            summary["genre_known"] = sum(1 for song in self.ctx.songs()
                                         if self._tag(song, "genre"))
        return summary

    def search(self, text: str | None = None,
               queries: Iterable[Any] | None = None) -> tuple[list[Track], list[str]]:
        """Songs with every word of `text` in their title, artist or album, and the same for
        each of `queries`, joined; neither gives the whole library. Also what to tell the
        model. Every match is returned, so a count of the result is exact."""
        asked = [" ".join(str(one).split()) for one in [text, *(queries or [])]
                 if isinstance(one, str) and one.strip()]
        if not asked:
            everything = self.songs()
            return everything, [
                Said(f"The whole library: {len(everything)} songs.",
                     f"Your whole library: {_songs(len(everything))}.") if everything else
                Said("The library is empty: the person needs to connect their music first.",
                     "Your library is empty. Connect your music first.")]
        notices: list[str] = []
        if len(asked) > MAX_QUERIES:
            notices.append(Said(
                f"Only the first {MAX_QUERIES} searches ran; search for the other "
                f"{len(asked) - MAX_QUERIES} in another step.",
                f"Only the first {MAX_QUERIES} names were searched for in this step."))
            asked = asked[:MAX_QUERIES]
        found: dict[int, dict[str, Any]] = {}
        searched = 0
        for one in asked:
            words = [w for w in cloud_tools._WORD.findall(_aliased(cloud_tools.fold(one)))
                     if w not in cloud_tools.STOP]
            shown = policy.clean_text(one, 80)
            if not words:
                nothing = f"'{shown}' has no title, artist or album word to search for."
                notices.append(Said(nothing, nothing))
                continue
            searched += 1
            rows = self._matching(one, words)
            if not rows:
                notices.append(self._nothing(shown, words))
            for row in rows:
                found.setdefault(row["id"], row)
        if not searched:
            raise Refused("Give a title, an artist or an album to search for, or leave text "
                          "out to get the whole library.",
                          person="There was no title, artist or album to search for.")
        return self._typed(list(found.values())), notices

    def _folded(self) -> list[tuple[dict[str, Any], str, str, str]]:
        """Each song with its folded title and artist, and the text a search looks in: title,
        artist and album, and with `tags` its genre too, so "drum bass" or "house" finds songs
        whose own tags say so."""
        if self._index is None:
            fold = cloud_tools.fold
            self._index = [
                (song, fold(song["title"]), fold(song["artist"]),
                 _aliased(f"{fold(song['title'])} {fold(song['artist'])} {fold(song['album'])}"
                          + (f" {fold(genre)}" if self.tags and (genre := self._tag(song, "genre"))
                             else "")))
                for song in self.ctx.songs()
            ]
        return self._index

    def _matching(self, query: str, words: list[str]) -> list[dict[str, Any]]:
        exact = cloud_tools.fold(query).strip()
        hits = [(exact not in (title, artist), artist, title, song["id"], song)
                for song, title, artist, haystack in self._folded()
                if all(word in haystack for word in words)]
        hits.sort(key=lambda hit: hit[:4])
        return [hit[4] for hit in hits]

    def _nothing(self, shown: str, words: list[str]) -> Said:
        """Why a search is empty, so the model's next step is a better one, not a guess."""
        if len(words) > 1:
            each = [(word, sum(1 for _s, _t, _a, haystack in self._folded() if word in haystack))
                    for word in words]
            if any(count for _word, count in each):
                counts = ", ".join(f"{word}: {count}" for word, count in each)
                return Said(
                    f"No song has every word of '{shown}' (songs with each word: {counts}). "
                    "Search fewer words, or one name per entry of queries.",
                    f"No song in your library has every word of '{shown}'.")
        return Said(f"Nothing in this library matches '{shown}'.",
                    f"Nothing in your library matches '{shown}'.")

    @staticmethod
    def _tag(row: Mapping[str, Any], name: str) -> Any:
        """A song's genre, style family or year from its tags; None when it has none."""
        genre = policy.clean_text(row.get("genre"), 60) or None
        if name == "genre":
            return genre
        if name == "family":
            from selecta.analysis.song import genre_family

            family = genre_family(genre) if genre else None
            return family if family and family != "other" else None
        year = row.get("year")
        return int(year) if isinstance(year, int) and 1900 <= year <= 2100 else None

    def _typed(self, rows: list[dict[str, Any]]) -> list[Track]:
        new = [row for row in rows if row["id"] not in self._tracks]
        if new:
            self._place([row["id"] for row in new])
            facts = self.measured()
            energy = self.energy()
            tagged = [name for name in TAG_FIELDS if name in self.track_fields()]
            for row in new:
                fact = facts.get(row["id"]) or {}
                bpm = fact.get("bpm")
                self._tracks[row["id"]] = Track(
                    id=row["id"],
                    title=policy.clean_text(row["title"]) or "Untitled",
                    artist=policy.clean_text(row["artist"]) or "Unknown artist",
                    album=policy.clean_text(row["album"]) or None,
                    minutes=cloud_tools.minutes(row["duration_s"]) if row["duration_s"] else None,
                    never_play=bool(row["never"]),
                    where=self._where.get(row["id"]),
                    bpm=round(float(bpm), 1) if bpm else None,
                    key=policy.clean_text(fact.get("key"), 8) or None,
                    energy=energy.get(row["id"]),
                    blendable=measured_value(fact, "blendable"),
                    intro_bars=measured_value(fact, "intro_bars"),
                    outro_bars=measured_value(fact, "outro_bars"),
                    **{name: self._tag(row, name) for name in tagged},
                )
        self.ctx.seen_ids.update(row["id"] for row in rows)
        return [self._tracks[row["id"]] for row in rows]

    def _place(self, ids: list[int]) -> None:
        """Where each of these songs is kept, read once per song per turn (ADR-0475): any
        version of a song counts for it, as `CloudCtx.mark_where` counts."""
        ctx = self.ctx
        with transaction(ctx.engine, ctx.workspace_id) as conn:
            for start in range(0, len(ids), PLACE_BATCH):
                batch = ids[start:start + PLACE_BATCH]
                groups = versions.groups_of(conn, ctx.workspace_id, batch)
                members = {member for group in groups.values() for member in group} | set(batch)
                copies = store.cloud_copies(conn, ctx.workspace_id, members)
                held = store.availability_counts(conn, ctx.workspace_id, members)
                for song in batch:
                    group = groups.get(song, [song])
                    self._where[song] = ("cloud" if any(m in copies for m in group) else
                                         "device" if any(held.get(m) for m in group) else None)

    # Mixes ---------------------------------------------------------------------------------

    def current_mix(self) -> CurrentMix | None:
        """The current mix in play order, read once per turn; None when there is no mix."""
        if self._mix is _UNREAD:
            mix = cloud_tools.current_recipe(self.ctx)
            facts, energy = self.measured(), self.energy()
            self._mix = None if mix is None else CurrentMix(
                mix_id=mix["mix_id"], revision=mix["revision"],
                name=policy.clean_text(mix["name"]),
                songs=tuple(
                    MixSong(position=at, song_id=int(song["song_id"]),
                            title=policy.clean_text(song["title"]) or "Untitled",
                            artist=policy.clean_text(song["artist"]) or "Unknown artist",
                            minutes=cloud_tools.minutes(song.get("duration"))
                            if song.get("duration") else None,
                            **self._measured_of(int(song["song_id"]), facts, energy))
                    for at, song in enumerate(mix["songs"], 1)),
            )
            if self._mix is not None:
                self.ctx.seen_ids.update(song.song_id for song in self._mix.songs)
        return self._mix

    @staticmethod
    def _measured_of(song_id: int, facts: Mapping[int, Mapping[str, Any]],
                     energy: Mapping[int, int]) -> dict[str, Any]:
        """A mix song's tempo, key and energy rank, as its catalogue row has them."""
        fact = facts.get(song_id) or {}
        bpm = fact.get("bpm")
        return {"bpm": round(float(bpm), 1) if bpm else None,
                "key": policy.clean_text(fact.get("key"), 8) or None,
                "energy": energy.get(song_id)}

    def room(self) -> Any:
        """The open room's waiting requests and vibe (`cloud_requests.RoomView`), read once per
        turn; None when the account has no open room, the page named one that is not its, or
        its plan does not let Lucy weave room requests (`room_requests`)."""
        if self._room is _UNREAD:
            if not self.room_requests:
                self._room = None  # the plan has no Lucy request weaving: nothing is read
                return self._room
            from selecta.lucy import cloud_requests

            self._room = cloud_requests.read(self.ctx.engine, self.ctx.workspace_id,
                                             self.room_id, self.ctx.by_id())
        return self._room

    def taste(self) -> Any:
        """The account's taste snapshot (`selecta.taste.graph.load_taste`): favourites, the
        harmonic pairs the member rated, house rules. Read once per turn."""
        if self._taste is _UNREAD:
            from selecta.taste.graph import load_taste

            self._taste = load_taste(self.ctx.engine, self.ctx.workspace_id)
        return self._taste

    def mixes(self) -> list[Mix]:
        """The saved mixes, newest first, and which one is current."""
        if self._mixes is None:
            self._mixes = [
                Mix(name=policy.clean_text(mix["name"]), songs=mix.get("songs"),
                    current=bool(mix["current"]))
                for mix in cloud_tools.list_mixes(self.ctx)["mixes"]
            ]
        return self._mixes

    # Proposals -----------------------------------------------------------------------------

    def propose_new(self, tracks: Iterable[Track], *, name: str = "",
                    summary: str = "") -> tuple[dict[str, Any], list[str]]:
        """Propose a new mix of these songs in this order. The same proposal again in one turn
        returns the first answer and writes nothing. Also what to tell the model: which of the
        songs are marked never play, so it can say so."""
        chosen = list(tracks)
        ids = list(dict.fromkeys(int(track.id) for track in chosen))
        if len(ids) < 2:
            has = "none" if not ids else "only one"
            raise Refused(f"A mix needs at least two songs and this one would have {has}, so "
                          "nothing was proposed.")
        notices = self._addable(chosen, ids)
        if len(ids) > MAX_SONGS:
            raise Refused(f"A mix holds at most {MAX_SONGS} songs and this one would have "
                          f"{len(ids)}, so nothing was proposed. Pick fewer.",
                          person=f"A mix holds at most {MAX_SONGS} songs and this one would "
                                 f"have {len(ids)}, so nothing was proposed.")
        title = policy.clean_text(name)[:NAME_LIMIT].strip() or "Lucy's mix"
        return self._propose("proposals.new", None, None, title, ids, summary), notices

    def playing_position(self) -> int | None:
        """The 1-based place in the current mix of the song playing now, found by the song
        itself (`cloud_seeds.playing_position`); None when nothing plays or it can't be told."""
        from selecta.lucy import cloud_seeds  # it imports this module

        try:
            return cloud_seeds.playing_position(self, self.page)
        except Exception:  # noqa: BLE001 - not knowing is said as not knowing
            log.exception("Cloud Lucy: the song playing now could not be placed in the mix")
            return None

    def propose_change(
        self, *, add: Iterable[Track] = (), position: int | None = None,
        after_playing: bool = False, remove: Iterable[MixSong] = (),
        move: Iterable[MixSong] = (), to: int | None = None, summary: str = "",
    ) -> tuple[dict[str, Any], list[str]]:
        """Propose a change to the current mix, by `propose_mix_change`'s rules, with added
        songs right after the song playing now when `after_playing`. Returns the answer and
        what to tell the model about parts that did nothing, and about added songs that would
        go in front of the song playing now (they would not play this time through)."""
        mix = self.current_mix()
        if mix is None:
            raise Refused("There is no current mix to change, so nothing was proposed. Use "
                          "proposals.new to make one.",
                          person="There is no current mix to change, so nothing was proposed.")
        adding = list(add)
        before = [song.song_id for song in mix.songs]
        playing = self.playing_position()
        if after_playing and playing is None:
            raise Refused("Nothing is playing, so there is no song to add after and nothing "
                          "was proposed. Leave after_playing out to add at the end, or give a "
                          "position.",
                          person="Nothing is playing right now, so there is no song to add "
                                 "after. Nothing was proposed.")
        now = mix.songs[playing - 1] if playing is not None else None
        order, did = changed_order(
            before, add=[int(track.id) for track in adding], position=position,
            remove=[int(song.song_id) for song in remove],
            move=[int(song.song_id) for song in move], to=to,
            after_song=now.song_id if after_playing and now is not None else None)
        notices = self._addable([t for t in adding if t.id in did["added"]], did["added"])
        early = _in_front(order, did["added"], now, playing)
        if early and now is not None:
            said = label(now.artist, now.title)
            goes = "goes" if early == 1 else "go"
            notices.append(Said(
                f"{early} of the added songs {goes} in front of the song playing now (song "
                f"{playing}, {said}), so {'it' if early == 1 else 'they'} won't play this time "
                "through. To put them after it, propose again with after_playing: true and no "
                "position.",
                f"{early} of these songs {goes} in front of the song playing now, so "
                f"{'it' if early == 1 else 'they'} won't play this time through."))
        if did["absent"] and not did["added"] and did["removing"] == len(did["absent"]):
            raise Refused("None of the songs to remove are in the current mix, so nothing was "
                          "proposed. Read it again with mix.current.",
                          person="None of the songs to remove are in your current mix, so "
                                 "nothing was proposed.")
        if order == before:
            raise Refused("That changes nothing in the mix, so nothing was proposed.")
        if len(order) < 2:
            raise Refused("A mix needs at least two songs and that change would leave "
                          f"{'none' if not order else 'only one'}, so nothing was proposed.")
        if len(order) > MAX_SONGS:
            raise Refused(f"A mix holds at most {MAX_SONGS} songs and that change would make "
                          f"{len(order)}, so nothing was proposed.")
        if did["already"]:
            stayed = (f"{did['already']} of the songs to add already in the mix stayed "
                      "where they are.")
            notices.append(Said(stayed, stayed))
        if did["absent"]:
            absent = f"{len(did['absent'])} of the songs to remove are not in the mix."
            notices.append(Said(absent, absent))
        made = self._propose("proposals.change", mix.mix_id, mix.revision, mix.name, order,
                             summary)
        return made, notices

    def _addable(self, tracks: list[Track], ids: list[int]) -> list[str]:
        """Refuse songs that left the library. Songs the person marked never play are allowed,
        as today (the person may have asked for one by name), and each is named in a notice."""
        names = {int(track.id): label(track.artist, track.title) for track in tracks}

        def listed(some: list[int]) -> str:
            shown = ", ".join(names.get(song, "a song") for song in some[:3])
            return shown + (f" and {len(some) - 3} more" if len(some) > 3 else "")

        gone = cloud_tools._unknown(self.ctx, ids)
        if gone:
            raise Refused(f"Not in this library any more: {listed(gone)}. Nothing was proposed. "
                          "Search again and use the fresh result.",
                          person=f"Not in your library any more: {listed(gone)}. Nothing was "
                                 "proposed.")
        by_id = self.ctx.by_id()
        never = [song for song in ids if by_id[song].get("never")]
        if not never:
            return []
        named = "; ".join(names.get(song, "a song") for song in never[:10])
        more = f" and {len(never) - 10} more" if len(never) > 10 else ""
        return [Said(f"Marked never play and included: {named}{more}. Keep one only if the "
                     "person asked for it by name, and say that it is marked never play.",
                     f"Includes songs you marked never play: {named}{more}.")]

    def _propose(self, operation: str, mix_id: str | None, base: str | None, name: str,
                 order: list[int], summary: str) -> dict[str, Any]:
        key = hashlib.sha256(
            json.dumps([operation, mix_id, base, name, order]).encode()).hexdigest()
        first = self.done.get(key)
        if first is not None:
            return dict(first)
        ctx = self.ctx
        try:
            with transaction(ctx.engine, ctx.workspace_id) as conn:
                bound_statement(conn)
                made = cloud_proposals.add_revision(
                    conn, ctx.workspace_id, ctx.conversation_id, ctx.turn_id, mix_id=mix_id,
                    base_revision=base, name=name, song_ids=order,
                    summary=(summary or "")[:600],
                )
        except sa.exc.SQLAlchemyError as problem:
            log.exception("Cloud Lucy: a proposal could not be stored")
            raise Refused("The proposal could not be stored just now, so nothing was "
                          "proposed. Try once more.") from problem
        ctx.proposed.append(made["id"])
        songs = ctx.by_id()
        total = sum(songs[i]["duration_s"] or 0 for i in order if i in songs)
        answer = {"songs": len(order), "minutes": round(total / 60),
                  "kind": CHANGED_MIX if mix_id else NEW_MIX}
        self.done[key] = answer
        return dict(answer)


__all__ = ["BASE_FIELDS", "ENERGY_STEPS", "MEASURED_FIELDS", "TAG_FIELDS", "CloudData",
           "CurrentMix", "Mix", "MixSong", "Refused", "Said", "Track", "bound_statement",
           "changed_order", "energy_ranks", "for_person", "label", "measured_value",
           "read_measured"]
