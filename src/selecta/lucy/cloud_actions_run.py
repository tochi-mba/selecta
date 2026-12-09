"""What each of Lucy's actions does once the person accepts it, and how it is undone.

Every action runs the same store code as the page's own button (docs/engineering/
lucy-actions.md, section 2): the account mix through `selecta.mix` on the engine store with the
checks of `cloud_brain.mixes_routes`, "never play" through `local_media.store.set_never`,
favourites through `taste.favourites`, a transition's rating through `engine_store.seams.rate`,
rooms through the Rooms service and its own gate (`rooms.api_host.may_open`), and a skip through
the account's playback session (`playback.session.submit_command_in`), the channel remotes use
and the speaker follows. Nothing here writes a copy of any of them.

Each one checks what it changes before it changes it. `Env.base` is what the action was made
against: for the mix, the order the page sends as `x-mix-order` (`fingerprint`). When the thing
has changed since, it refuses with `Refusal(stale=True)` in plain words, and nothing changes.

An action returns a `dict`: `message` (one sentence for the person and the model), `next_up`
(`{title, artist}` or None), `undo` (what its Undo needs, or None when it has none) and, for a
kind the page carries out, `run_on_page`. A mix change is remembered for the mix's own Undo
(`mix.remember`) before it is made; its Undo runs `mix.undo` only while that change is still the
latest one (`undo_mix`), else it refuses with the reason.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import sqlalchemy as sa
from fastapi import HTTPException

from selecta.lucy import cloud_cards, policy
from selecta.numbers import songs_word
from selecta.persistence import db_now, new_id, transaction
from selecta.storage.catalogue_link import clean_names, clean_titles_on

log = logging.getLogger("selecta.lucy.cloud")

ACCOUNT = "account"
"""The `mix_id` of the account's own mix (`CurrentMix`, a proposal's `mix_id`): the engine store
`queue` that plays, with `cloud.account_mixes` on."""
MOST_SONGS = 200
GONE = "Some of these songs are no longer in your library, so nothing changed. Ask Lucy again."
NOTHING_PLAYS = "Nothing is playing right now, so there is nothing to skip."
NOT_YOURS = "That music is playing on someone else's device, so Lucy can't change it."


class Refusal(Exception):
    """An action that will not run as asked, as one plain sentence for the person and the
    model. `stale`: what it changes is no longer what it was made against."""

    def __init__(self, message: str, *, stale: bool = False) -> None:
        super().__init__(message)
        self.message, self.stale = message, stale


@dataclass
class Env:
    """What an action runs with: the account, and what the accept route adds."""

    engine: Any
    workspace_id: str
    user_id: str
    conversation_id: str | None = None
    action_id: str | None = None
    base: str | None = None
    """What the action was made against (module notes); None in the turn itself."""
    option: str | None = None
    """The button the person pressed (`after_this_song`, `now` ...), from the accept route."""
    rooms: Any = None
    """The Rooms service getter, in the accept route; rooms never run in a turn."""
    principal: Any = None
    rules: Any = None
    data: Any = None
    """The `cloud_port.CloudData` of the turn or the accept route."""


def env_of(ctx: Any) -> Env:
    """The `Env` of a run context: a turn (`cloud_weft.PlanTurn`) or the accept route's
    (`cloud_actions.ActionCtx`). Both hold a `CloudData` as `data`; only the accept route's adds
    the action, the person and the rules."""
    # cloud_actions imports this module, so its context class is read when an action runs
    from selecta.lucy.cloud_actions import ActionCtx

    data = ctx.data
    cloud = data.ctx
    env = Env(engine=cloud.engine, workspace_id=cloud.workspace_id, user_id=cloud.user_id,
              conversation_id=cloud.conversation_id, data=data)
    if isinstance(ctx, ActionCtx):
        env = replace(env, action_id=ctx.action_id, base=ctx.action_base,
                      option=ctx.action_option, rooms=ctx.rooms, principal=ctx.principal,
                      rules=ctx.rules)
    return env


# The account mix --------------------------------------------------------------------------------


def fingerprint(items: Sequence[Sequence[Any]]) -> str:
    """A mix's song order as the page sends it (`x-mix-order`): song ids joined by commas."""
    return ",".join(str(item[0]) for item in items)


def order_hash(order: str) -> str:
    """A short stand-in for an order, where a column holds 64 characters at most."""
    return hashlib.sha256(order.encode()).hexdigest()[:32]


def digest(items: Sequence[Sequence[Any]]) -> str:
    """The whole mix (songs, seams, locks), to tell whether anything at all changed."""
    return hashlib.sha256(json.dumps([list(item) for item in items]).encode()).hexdigest()


def _store(engine: Any, workspace_id: str) -> Any:
    """The account's engine store, with its recipes and Cloud mixes brought in as drafts first,
    as the mix routes do on their first use (cheap when there is nothing new)."""
    from selecta.engine_store import EngineStore, mix_import

    store = EngineStore(engine, workspace_id)
    mix_import.import_recipes(store)
    mix_import.import_cloud_mixes(store)
    return store


@contextlib.contextmanager
def account(engine: Any, workspace_id: str, *, write: bool) -> Iterator[Any]:
    """The account mix in one store transaction, as a `StoreMixes`."""
    from selecta.engine_store.mixes import StoreMixes

    store = _store(engine, workspace_id)
    with store.write() if write else store.read() as connection:
        yield StoreMixes(connection, store)


def account_recipe(engine: Any, workspace_id: str) -> dict[str, Any] | None:
    """The account mix in the shape `cloud_tools.current_recipe` gives a recipe, or None when
    it is empty. Its `revision` is `order_hash` of its order; `order` is the order itself."""
    from selecta import mix

    with account(engine, workspace_id, write=False) as mixes:
        rows = mix._rows(mixes)
        name = mix.mix_name(mixes)
    if not rows:
        return None
    order = fingerprint([(row["song_id"],) for row in rows])
    return {
        "mix_id": ACCOUNT, "revision": order_hash(order), "order": order, "name": name,
        "songs": [{"song_id": int(row["song_id"]), "title": row["title"] or "",
                   "artist": row["artist"] or "", "duration": row["duration"],
                   "locked": bool(row["locked"])} for row in rows],
    }


def session_of(conn: Any, workspace_id: str) -> Any:
    from selecta.playback import store as playback_store

    return playback_store.load_session(conn, workspace_id)


def playing_index(session: Any, order: Sequence[int]) -> int | None:
    """Where in `order` (from 0) the account's speaker is playing, or None when nothing plays.
    With a programme the session names its song, found at the place nearest its index; without
    one, the session's index is a place in the account mix."""
    from selecta.playback.model import PlayState

    if session is None or session.state is PlayState.STOPPED or not order:
        return None
    index = session.song_index
    programme = session.programme
    if programme:
        if not 0 <= index < len(programme):
            return None
        song = programme[index].song_id
        places = [at for at, one in enumerate(order) if one == song]
        return min(places, key=lambda at: abs(at - index)) if places else None
    return index if 0 <= index < len(order) else None


def song_words(mixes: Any, song_id: int) -> dict[str, str]:
    row = mixes.songs_by_id([song_id]).get(song_id) or {}
    title, artist = policy.clean_text(row.get("title")), policy.clean_text(row.get("artist"))
    if clean_titles_on() and title:
        # `library.clean_titles`: a row stored before the import cleaned it reads clean too
        title, artist = clean_names(title, artist or "")
    return {"title": title or "Untitled", "artist": artist or "Unknown artist"}


def next_up(mixes: Any, before: Sequence[Sequence[Any]], after: Sequence[Sequence[Any]],
            session: Any) -> dict[str, str] | None:
    """The song that plays next once the speaker merges `after` in: the one after the playing
    song, or, when the playing song was cut, whatever slid into its place. None when nothing
    plays or the mix ends."""
    old = [int(item[0]) for item in before]
    new = [int(item[0]) for item in after]
    at = playing_index(session, old)
    if at is None:
        return None
    places = [place for place, one in enumerate(new) if one == old[at]]
    upcoming = (min(places, key=lambda place: abs(place - at)) + 1) if places else at
    return song_words(mixes, new[upcoming]) if upcoming < len(new) else None


def _check_base(env: Env, items: Sequence[Sequence[Any]]) -> None:
    if env.base is not None and fingerprint(items) != env.base:
        raise Refusal(cloud_cards.STALE_WORDS, stale=True)


def _ours(mixes: Any, songs: Sequence[int]) -> None:
    from selecta.cloud_brain import mixes_routes

    try:
        mixes_routes._ours(mixes, list(songs))
    except HTTPException as refused:
        raise Refusal(GONE, stale=True) from refused


def _room_for_draft(mixes: Any) -> None:
    from selecta.cloud_brain import mixes_routes

    try:
        mixes_routes._a_new_draft(mixes)
    except HTTPException as refused:
        raise Refusal(str(refused.detail)) from refused


def told(mixes: Any, origin: str = "lucy") -> None:
    """Every open device hears the account mix changed, and keeps playing (`mix_current`)."""
    from selecta.cloud_brain import mix_current, mixes_routes

    mix_current.told(mixes, mixes_routes.payload(mixes), None, origin=origin,
                     keep_playing=True)


def write_order(mixes: Any, song_ids: Sequence[int], label: str, *,
                name: str | None = None) -> list[tuple]:
    """The account mix as these songs, by the rule of `PUT /api/mix/order`: each seam kept where
    it still joins the same two songs (`mixes_routes.reordered`). A locked song that stays keeps
    its lock. The mix is remembered for Undo first. Returns the mix as it was."""
    from selecta import mix
    from selecta.cloud_brain import mixes_routes

    before = mix._items(mixes)
    locked = {song for song, _seam, lock in before if lock}
    after = [(song, seam, 1 if song in locked else 0)
             for song, seam, _lock in mixes_routes.reordered(before, list(song_ids))]
    mix.remember(mixes, label)
    mix.write_order(mixes, after)
    if name:
        mix.set_mix_name(mixes, name)
    return before


def undo_record(label: str, before: Sequence[Sequence[Any]],
                after: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """What `undo_mix` checks: the change is still the latest one when the mix is exactly as it
    left it and the mix's last Undo step is the one it remembered."""
    return {"label": label, "before": digest(before), "after": digest(after)}


def undo_mix(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    """Undo a mix change while it is still the latest one (`/mix/undo`), else refuse."""
    from selecta import mix

    with account(env.engine, env.workspace_id, write=True) as mixes:
        items = mix._items(mixes)
        history = mix._history(mixes, None)
        last = history[-1] if history else None
        if (digest(items) != undo.get("after") or last is None
                or last.get("label") != undo.get("label")
                or digest([tuple(one) for one in last.get("items", [])]) != undo.get("before")):
            raise Refusal(cloud_cards.NOT_LATEST, stale=True)
        name = mix.mix_name(mixes)
        mix.undo(mixes)
        after = mix._items(mixes)
        if fingerprint(after) != fingerprint(items) or mix.mix_name(mixes) != name:
            told(mixes, origin="undo")
        coming = next_up(mixes, items, after, session_of(mixes.connection, env.workspace_id))
    return {"message": "Undone: your mix is back as it was.", "next_up": coming}


def _said_next(message: str, coming: dict[str, str] | None) -> str:
    if coming is None:
        return message + "."
    return f"{message}. Next up: {coming['artist']} - {coming['title']}."


# Proposals into the mix that plays ------------------------------------------------------------


def _proposal(conn: Any, env: Env, revision: str) -> Any:
    from selecta.lucy import cloud_proposals

    try:
        row = cloud_proposals.row_by_id(conn, env.workspace_id, revision)
    except cloud_proposals.ProposalError as missing:
        raise Refusal("That proposal isn't here any more. Ask Lucy again.") from missing
    if env.conversation_id is not None and row.conversation_id != env.conversation_id:
        raise Refusal("That proposal isn't here any more. Ask Lucy again.")
    return row


def mark_saved(conn: Any, workspace_id: str, row: Any, after: Sequence[Sequence[Any]], *,
               played: bool) -> None:
    """The proposal is in the mix now, so its pane says saved and its Save is not offered again
    (`cloud_proposals.commit` reads `commit_key`)."""
    from selecta.lucy.cloud_schema import lucy_cloud_proposals as proposals

    conn.execute(
        proposals.update()
        .where(proposals.c.workspace_id == workspace_id, proposals.c.id == row.id,
               proposals.c.commit_key.is_(None))
        .values(commit_key=f"lucy-action:{row.id}"[:64], played=played,
                saved_revision=order_hash(fingerprint(after))))


def apply_change(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.apply`: Lucy's proposed change becomes the account mix that plays."""
    from selecta import mix

    with account(env.engine, env.workspace_id, write=True) as mixes:
        row = _proposal(mixes.connection, env, args["revision"])
        if row.mix_id != ACCOUNT:
            raise Refusal("That proposal was made for another mix. Ask Lucy again.", stale=True)
        ids = list(dict.fromkeys(int(one) for one in row.song_ids))
        items = mix._items(mixes)
        _check_base(env, items)
        _ours(mixes, ids)
        label = "Lucy's change"
        before = write_order(mixes, ids, label)
        after = mix._items(mixes)
        mark_saved(mixes.connection, env.workspace_id, row, after, played=True)
        told(mixes)
        coming = next_up(mixes, before, after, session_of(mixes.connection, env.workspace_id))
    return {"message": _said_next(f"Your mix now has {len(after)} songs", coming),
            "next_up": coming, "undo": undo_record(label, before, after)}


def play_new(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.playNew`: Lucy's new mix plays after this song (its first song comes next) or now;
    the old mix becomes a draft, and Undo puts everything back (`mix.play_draft`)."""
    from selecta import mix

    option = env.option if env.option in ("after_this_song", "now") else "after_this_song"
    with account(env.engine, env.workspace_id, write=True) as mixes:
        row = _proposal(mixes.connection, env, args["revision"])
        if row.mix_id is not None:
            raise Refusal("That proposal changes your mix rather than making a new one.")
        ids = list(dict.fromkeys(int(one) for one in row.song_ids))
        _ours(mixes, ids)
        _room_for_draft(mixes)
        before = mix._items(mixes)
        at = playing_index(session_of(mixes.connection, env.workspace_id),
                           [int(item[0]) for item in before])
        songs = ids
        if option == "after_this_song" and at is not None:
            now_playing = int(before[at][0])
            songs = [now_playing, *[one for one in ids if one != now_playing]]
        draft = mix.create_draft(mixes, row.name, [(one, None, 0) for one in songs])
        name = mix.play_draft(mixes, draft)
        after = mix._items(mixes)
        mark_saved(mixes.connection, env.workspace_id, row, after, played=True)
        told(mixes)
        first = 1 if option == "after_this_song" and at is not None and len(songs) > 1 else 0
        coming = song_words(mixes, songs[first])
    message = _said_next(f"Playing {name}" + (" after this song" if first else ""), coming)
    if option == "now" and at is not None:
        status = queue_skip(env, int(after[0][0]), 0)
        if status == "deferred":
            message += " It starts once the speaker is back."
    return {"message": message, "next_up": coming,
            "undo": undo_record(f"playing {name}", before, after)}


def save_draft(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.saveDraft`: these songs (or the current mix) kept as a draft in My Mixes."""
    from selecta import mix

    songs = args.get("songs")
    with account(env.engine, env.workspace_id, write=True) as mixes:
        _room_for_draft(mixes)
        if songs:
            _ours(mixes, songs)
            draft = mix.create_draft(mixes, args.get("name") or "Lucy's draft",
                                     [(one, None, 0) for one in songs])
        else:
            if not mix._items(mixes):
                raise Refusal("There is no mix to save yet.")
            draft = mix.copy_current(mixes, args.get("name") or None)
        name = mix.mix_name(mixes, draft)
    return {"message": f"Saved as the draft {name} in My Mixes.", "next_up": None,
            "undo": {"draft": draft}, "draft_id": draft}


def undo_draft(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    from selecta import mix

    with account(env.engine, env.workspace_id, write=True) as mixes:
        draft = int(undo["draft"])
        if mixes.items_of(draft) is None:
            raise Refusal("That draft isn't there any more.", stale=True)
        name = mix.delete_draft(mixes, draft)
    return {"message": f"Deleted the draft {name}; you can bring it back from My Mixes.",
            "next_up": None}


# One song or one transition ---------------------------------------------------------------------


def play_next(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.playNext`: the song right after the one playing (first when nothing plays)."""
    from selecta import mix

    song = int(args["song"])
    with account(env.engine, env.workspace_id, write=True) as mixes:
        items = mix._items(mixes)
        _check_base(env, items)
        _ours(mixes, [song])
        order = [int(item[0]) for item in items]
        at = playing_index(session_of(mixes.connection, env.workspace_id), order)
        if at is not None and order[at] == song:
            raise Refusal("That song is playing now.")
        if at is not None and at + 1 < len(order) and order[at + 1] == song:
            return {"message": "It already plays next.", "next_up": song_words(mixes, song),
                    "undo": None}
        rest = [one for one in order if one != song]
        if len(rest) + 1 > MOST_SONGS:
            raise Refusal(f"A mix holds at most {MOST_SONGS} songs.")
        place = 0 if at is None else rest.index(order[at]) + 1
        rest.insert(place, song)
        words = song_words(mixes, song)
        label = f"playing {words['title']} next"
        before = write_order(mixes, rest, label)
        after = mix._items(mixes)
        told(mixes)
    where = "plays next" if at is not None else "plays first"
    return {"message": f"{words['artist']} - {words['title']} {where}.", "next_up": words,
            "undo": undo_record(label, before, after)}


def queue_skip(env: Env, song: int, index: int) -> str:
    """Queue a skip on the account's playback session, the channel remotes use; the speaker
    follows it. Returns "applied", or "deferred" while the speaker is away."""
    from selecta.playback import session as playback_session
    from selecta.playback import store as playback_store
    from selecta.playback.model import PlayState
    from selecta.rooms.cloud_ports import OutboxPlaybackEvents

    with transaction(env.engine, env.workspace_id) as conn:
        now = db_now(conn)
        session = playback_store.lock_session(conn, env.workspace_id, now)
        speaker = session.active_device_id
        if speaker is None or session.state is PlayState.STOPPED:
            raise Refusal(NOTHING_PLAYS)
        device = playback_store.load_device(conn, env.workspace_id, speaker)
        if device is None or device.user_id != env.user_id:
            raise Refusal(NOT_YOURS)
        target = index
        if session.programme:
            places = [at for at, one in enumerate(session.programme) if one.song_id == song]
            if not places:
                raise Refusal("The player doesn't have that song just now. Try again.")
            target = min(places, key=lambda at: abs(at - index))
        key = f"lucy-action:{env.action_id or new_id()}:skip"
        result = playback_session.submit_command_in(
            conn, session, speaker, "skip", {"song_index": target}, session.seq, key, now,
            OutboxPlaybackEvents(), fence=session.fence)
    status = result.status.value
    if status not in ("applied", "deferred"):
        raise Refusal("The player didn't take the skip just now. Try again.")
    return status


def skip_to(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.skipTo`: jump to that song now; whether it blends or cuts is the player's rule."""
    from selecta import mix

    song, position = int(args["song"]), int(args["position"])
    with account(env.engine, env.workspace_id, write=False) as mixes:
        items = mix._items(mixes)
        _check_base(env, items)
        if not 1 <= position <= len(items) or int(items[position - 1][0]) != song:
            raise Refusal(cloud_cards.STALE_WORDS, stale=True)
        words = song_words(mixes, song)
    status = queue_skip(env, song, position - 1)
    later = " as soon as the speaker is back" if status == "deferred" else ""
    return {"message": f"Skipping to {words['artist']} - {words['title']}{later}.",
            "next_up": words, "undo": None}


STEER_UNKNOWN_MINUTES = 4.0
"""The length counted for a song with no recorded length, when steering fills minutes."""


def filled(picked: Sequence[int], pool: Sequence[Mapping[str, Any]], minutes: float) -> list[int]:
    """The first of `picked` whose lengths together reach `minutes`: the songs a steer that
    fills N minutes adds. A song with no recorded length counts `STEER_UNKNOWN_MINUTES`."""
    length = {int(song["id"]): song.get("duration_s") for song in pool}
    kept: list[int] = []
    total = 0.0
    for song in picked:
        if total >= minutes:
            break
        seconds = length.get(int(song))
        total += seconds / 60 if isinstance(seconds, int | float) and seconds > 0 else (
            STEER_UNKNOWN_MINUTES)
        kept.append(int(song))
    return kept


def steer(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.steer`: the next songs after the one playing, each a small step up, level or down,
    picked as Lucy's `proposals.liveSteer` picks them (`cloud_jobs_music.steer`). With
    `minutes`, songs are added until they fill that long, as far as the mix's 200 songs allow."""
    from selecta import mix
    from selecta.lucy import cloud_jobs_music as music

    data = env.data
    facts = data.measured() if data is not None else {}
    if not facts:
        raise Refusal("Tempo and key aren't measured for these songs yet, so Lucy can't steer "
                      "from them.")
    rated_no = {music.pair(*one) for one in data.taste().harmonic_no}
    direction = str(args.get("direction") or "hold")
    count = max(1, min(8, int(args.get("songs") or 4)))
    minutes = max(0, min(180, int(args.get("minutes") or 0)))
    with account(env.engine, env.workspace_id, write=True) as mixes:
        items = mix._items(mixes)
        _check_base(env, items)
        order = [int(item[0]) for item in items]
        at = playing_index(session_of(mixes.connection, env.workspace_id), order)
        if at is None:
            raise Refusal("Play your mix first: Lucy steers from the song playing now.")
        pool = data.ctx.songs()
        room = max(0, MOST_SONGS - len(order))
        picked = music.steer(order[at], direction, pool, facts, rated_no,
                             count=room if minutes else count, leave_out=set(order))
        if minutes:
            picked = filled(picked, pool, minutes)
        if not picked:
            raise Refusal("No song in your library takes that step from the song playing now.")
        new = [*order[:at + 1], *picked, *order[at + 1:]][:MOST_SONGS]
        label = {"lift": "building up", "calm": "cooling down"}.get(direction, "holding steady")
        before = write_order(mixes, new, label)
        after = mix._items(mixes)
        told(mixes)
        coming = song_words(mixes, picked[0])
    return {"message": _said_next(f"Added {len(picked)} songs after this one, {label}", coming),
            "next_up": coming, "undo": undo_record(label, before, after)}


def _place_of(items: Sequence[Sequence[Any]], first: int, into: int) -> int:
    """Where the transition from `first` into `into` is (the place of `into`), or stale."""
    order = [int(item[0]) for item in items]
    for place in range(1, len(order)):
        if order[place] == into and order[place - 1] == first:
            return place
    raise Refusal(cloud_cards.STALE_WORDS, stale=True)


def transition(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.transition`: the move into a song (`POST /api/mix/{i}/seam`, with its checks)."""
    from selecta import mix
    from selecta.cloud_brain import mixes_routes

    body = mixes_routes.SeamBody(move=str(args["move"]))
    try:
        mixes_routes._placement(body)
    except HTTPException as refused:
        raise Refusal(f"SelectaDJ doesn't know the move {body.move}.") from refused
    except mixes_routes._Refused as refused:
        raise Refusal("That move is turned off here.") from refused
    with account(env.engine, env.workspace_id, write=True) as mixes:
        items = mix._items(mixes)
        _check_base(env, items)
        place = _place_of(items, int(args["from"]), int(args["into"]))
        words = song_words(mixes, int(args["into"]))
        label = f"changing the move into {words['title']}"
        mix.remember(mixes, label)
        mix.set_seam(mixes, place, body.model_dump())
        after = mix._items(mixes)
    move = body.move.replace("_", " ")
    return {"message": f"The move into {words['title']} is now {move}.", "next_up": None,
            "undo": undo_record(label, items, after)}


def lock(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`mix.lock`: keep a song in place through later changes, or let it go."""
    from selecta import mix

    song, position, wanted = int(args["song"]), int(args["position"]), bool(args["locked"])
    with account(env.engine, env.workspace_id, write=True) as mixes:
        items = mix._items(mixes)
        _check_base(env, items)
        if not 1 <= position <= len(items) or int(items[position - 1][0]) != song:
            raise Refusal(cloud_cards.STALE_WORDS, stale=True)
        words = song_words(mixes, song)
        if bool(items[position - 1][2]) == wanted:
            state = "locked" if wanted else "not locked"
            return {"message": f"{words['title']} was already {state}.", "next_up": None,
                    "undo": None}
        label = f"{'locking' if wanted else 'unlocking'} {words['title']}"
        mix.remember(mixes, label)
        mix.toggle_lock(mixes, position - 1)
        after = mix._items(mixes)
    said = "stays where it is" if wanted else "can move again"
    return {"message": f"{words['title']} {said}.", "next_up": None,
            "undo": undo_record(label, items, after)}


# Songs and transitions --------------------------------------------------------------------------


def never_play(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`songs.neverPlay`: "Never play" on or off for these songs (`local_media.store.set_never`),
    checked against what the card showed."""
    from selecta.local_media import store as media
    from selecta.local_media.schema import local_songs

    songs = [int(one) for one in args["songs"]]
    never = bool(args.get("never", True))
    shown = json.loads(env.base) if env.base else None
    with transaction(env.engine, env.workspace_id) as conn:
        if shown is None:
            shown = {str(row.id): bool(row.never_play) for row in conn.execute(
                sa.select(local_songs.c.id, local_songs.c.never_play)
                .where(local_songs.c.workspace_id == env.workspace_id)
                .where(local_songs.c.id.in_(songs)))}
        entries = [(one, bool(shown.get(str(one), False))) for one in songs]
        try:
            changed = media.set_never(conn, env.workspace_id, entries, never)
        except media.NeverConflict as conflict:
            raise Refusal(GONE if conflict.missing else cloud_cards.CHANGED_WORDS,
                          stale=True) from conflict
    count = len(changed)
    songs_said = songs_word(count)
    message = (f"{songs_said} marked never play." if never
               else f"{songs_said} can play again.") if count else "Nothing needed changing."
    return {"message": message, "next_up": None,
            "undo": {"songs": changed, "never": never} if changed else None}


def undo_never(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    from selecta.local_media import store as media

    never = bool(undo["never"])
    with transaction(env.engine, env.workspace_id) as conn:
        try:
            media.set_never(conn, env.workspace_id, [(int(one), never) for one in undo["songs"]],
                            not never)
        except media.NeverConflict as conflict:
            raise Refusal(cloud_cards.CHANGED_WORDS, stale=True) from conflict
    return {"message": "Undone: those songs are back as they were.", "next_up": None}


def favourite(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`songs.favourite`: mark or unmark favourites (`taste.favourites`)."""
    from selecta.taste import favourites

    songs = [int(one) for one in args["songs"]]
    wanted = bool(args.get("favourite", True))
    with transaction(env.engine, env.workspace_id) as conn:
        if favourites.songs_here(conn, env.workspace_id, songs) != set(songs):
            raise Refusal(GONE, stale=True)
        now = time.time()
        changed = [one for one in songs
                   if (favourites.add(conn, env.workspace_id, one, now) if wanted
                       else favourites.remove(conn, env.workspace_id, one))]
    count = len(changed)
    songs_said = songs_word(count)
    message = ((f"{songs_said} added to your favourites." if wanted
                else f"{songs_said} taken out of your favourites.") if count
               else "Nothing needed changing.")
    return {"message": message, "next_up": None,
            "undo": {"songs": changed, "favourite": wanted} if changed else None}


def undo_favourite(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    from selecta.taste import favourites

    with transaction(env.engine, env.workspace_id) as conn:
        now = time.time()
        for one in undo["songs"]:
            if undo["favourite"]:
                favourites.remove(conn, env.workspace_id, int(one))
            else:
                favourites.add(conn, env.workspace_id, int(one), now)
    return {"message": "Undone: your favourites are back as they were.", "next_up": None}


def seam_key(env: Env, first: int, into: int) -> tuple[str | None, dict[str, Any]]:
    """The seam key and state of the transition from `first` into `into` in the account mix,
    as `GET /api/mix` shows it."""
    from selecta.cloud_brain import mixes_routes

    with account(env.engine, env.workspace_id, write=False) as mixes:
        items = mixes_routes.payload(mixes)["mix"]
    for place in range(1, len(items)):
        if (int(items[place]["song_id"]) == into
                and int(items[place - 1]["song_id"]) == first):
            state = (items[place].get("seam") or {}).get("state") or {}
            return state.get("key"), state
    raise Refusal(cloud_cards.STALE_WORDS, stale=True)


def rate(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`transitions.rate`: Good or Bad, as the editor's buttons rate (`seams.rate`)."""
    from selecta.engine_store import EngineStore
    from selecta.engine_store import seams as stored

    key, state = seam_key(env, int(args["from"]), int(args["into"]))
    if key is None or state.get("status") != "ready":
        raise Refusal("That transition hasn't been prepared yet, so it can't be rated yet.")
    if env.base is not None and key != env.base:
        raise Refusal(cloud_cards.CHANGED_WORDS, stale=True)
    rating = "good" if args.get("rating") == "good" else "bad"
    previous = state.get("rating") if state.get("rating") in ("good", "bad") else "none"
    try:
        stored.rate(EngineStore(env.engine, env.workspace_id), key, rating, rated_by=env.user_id)
    except (LookupError, stored.SeamRefused) as refused:
        raise Refusal("That transition can't be rated just now.") from refused
    return {"message": f"Rated that transition {rating}.", "next_up": None,
            "undo": {"key": key, "previous": previous}}


def undo_rate(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    from selecta.engine_store import EngineStore
    from selecta.engine_store import seams as stored

    try:
        stored.rate(EngineStore(env.engine, env.workspace_id), str(undo["key"]),
                    str(undo.get("previous") or "none"), rated_by=env.user_id)
    except (LookupError, stored.SeamRefused) as refused:
        raise Refusal(cloud_cards.CHANGED_WORDS, stale=True) from refused
    return {"message": "Undone: that transition's rating is back as it was.", "next_up": None}


# Rooms -------------------------------------------------------------------------------------------


def _rooms(env: Env) -> Any:
    if env.rooms is None:
        raise Refusal("Rooms can only be changed from the card.")
    service = env.rooms() if callable(env.rooms) else env.rooms
    if service is None:
        raise Refusal("Rooms aren't available just now.")
    return service


def _room_words(error: Exception) -> str:
    message = getattr(error, "message", None)
    if not message and isinstance(error, HTTPException):
        detail = error.detail
        message = detail.get("message") if isinstance(detail, dict) else str(detail)
    return policy.clean_text(message, 300) or "That room can't be changed just now."


def open_room(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`room.open`: opens a room with the page's own gate and refusals."""
    from selecta.rooms import api_host
    from selecta.rooms.errors import RoomError

    service = _rooms(env)
    if env.principal is None:
        raise Refusal("Rooms can only be opened from the card.")
    try:
        api_host.may_open(env.engine, env.principal, env.rules)
        opened = service.open_room(env.workspace_id, str(args["name"])[:200],
                                   preset_settings(env, args.get("preset")))
    except (HTTPException, RoomError) as refused:
        raise Refusal(_room_words(refused)) from refused
    except ValueError as refused:
        raise Refusal(f"Those room settings can't be used: {refused}") from refused
    return {"message": f"Opened the room {opened.room.name}.", "next_up": None,
            "undo": {"room": opened.room.id}}


def preset_settings(env: Env, preset: Any) -> dict[str, Any]:
    """A built-in room preset's settings, by its id or name; nothing for none."""
    if not preset:
        return {}
    from selecta.rooms import presets

    wanted = str(preset).casefold().replace("builtin:", "").replace("_", " ")
    for one in presets.BUILTIN_PRESETS:
        names = {str(one["name"]).casefold(), str(one["id"]).casefold().replace("builtin:", "")
                 .replace("_", " ")}
        if wanted in names:
            return dict(one["settings"])
    raise Refusal(f"There's no room preset called {policy.clean_text(preset, 60)}.")


def undo_room(env: Env, undo: dict[str, Any]) -> dict[str, Any]:
    from selecta.rooms.errors import RoomError

    service = _rooms(env)
    try:
        service.end_room(env.workspace_id, str(undo["room"]))
    except RoomError as refused:
        raise Refusal(_room_words(refused), stale=True) from refused
    return {"message": "Ended the room.", "next_up": None}


def _open_room(env: Env, service: Any) -> Any:
    room = service.current_room(env.workspace_id)
    if room is None:
        raise Refusal("You have no room open.", stale=env.base is not None)
    if env.base is not None and room.id != env.base:
        raise Refusal(cloud_cards.CHANGED_WORDS, stale=True)
    return room


def end_room(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`room.end`: ends the open room, as its End button does."""
    from selecta.rooms.errors import RoomError

    service = _rooms(env)
    room = _open_room(env, service)
    try:
        service.end_room(env.workspace_id, room.id)
    except RoomError as refused:
        raise Refusal(_room_words(refused)) from refused
    return {"message": f"Ended the room {room.name}.", "next_up": None, "undo": None}


def room_requests(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`room.requests`: take or turn down guests' songs, as the room panel's buttons do (a taken
    song joins the mix the way it always has)."""
    from selecta.rooms.errors import RoomError
    from selecta.rooms.schema import WAITING_REQUEST_STATUSES
    from selecta.rooms.schema import room_requests as table

    service = _rooms(env)
    room = _open_room(env, service)
    songs = [int(one) for one in args["songs"]]
    with transaction(env.engine, env.workspace_id) as conn:
        found = conn.execute(
            sa.select(table.c.id, table.c.status).where(
                table.c.workspace_id == env.workspace_id, table.c.room_id == room.id,
                table.c.song_id.in_(songs or [-1]),
                table.c.status.in_(WAITING_REQUEST_STATUSES))
        ).all()
    if not found:
        raise Refusal("Those requests aren't waiting any more.", stale=True)
    take = args.get("decision") != "decline"
    answered: list[list[str]] = []
    for request_id, was in found:
        try:
            if take:
                service.approve(env.workspace_id, room.id, str(request_id))
            else:
                service.pass_request(env.workspace_id, room.id, str(request_id))
            answered.append([str(request_id), str(was)])
        except RoomError as refused:
            log.info("Cloud Lucy: a room request was not answered: %s", refused)
    if not answered:
        raise Refusal("Those requests can't be answered just now.")
    said = "1 request" if len(answered) == 1 else f"{len(answered)} requests"
    return {"message": f"{'Took' if take else 'Turned down'} {said}.", "next_up": None,
            "undo": {"room_id": room.id, "requests": answered}}


def undo_requests(env: Env, data: dict[str, Any]) -> dict[str, Any]:
    """Undo of `room.requests`: each answered request goes back to what it was before
    (`rooms.requesting.take_back`), while the room is open and the song has not played."""
    from selecta.rooms.errors import RoomError

    service = _rooms(env)
    room = _open_room(env, service)
    if str(data.get("room_id") or "") != str(room.id):
        raise Refusal("That room has ended, so its requests can't be taken back.")
    back = 0
    for request_id, was in data.get("requests") or []:
        try:
            service.take_back(env.workspace_id, room.id, str(request_id), str(was))
            back += 1
        except RoomError as refused:
            log.info("Cloud Lucy: a room request was not taken back: %s", refused)
    if not back:
        raise Refusal("Those requests were answered again or played since, so they can't be "
                      "taken back.")
    said = "1 request is" if back == 1 else f"{back} requests are"
    return {"message": f"{said.capitalize()} waiting for your answer again."}


# Playback ----------------------------------------------------------------------------------------


def device_named(env: Env, name: str) -> Any:
    """This person's signed-in device with that name, seen recently enough to be asked."""
    from selecta.playback.schema import devices
    from selecta.playback.start_asks import TARGET_ONLINE_SECONDS

    wanted = " ".join(str(name).split()).casefold()
    with transaction(env.engine, env.workspace_id) as conn:
        now = db_now(conn)
        rows = conn.execute(
            sa.select(devices.c.id, devices.c.name, devices.c.last_seen_at)
            .where(devices.c.workspace_id == env.workspace_id, devices.c.user_id == env.user_id,
                   devices.c.signed_out_at.is_(None))
        ).all()
        session = session_of(conn, env.workspace_id)
    matches = [row for row in rows if row.name.casefold() == wanted] or [
        row for row in rows if wanted and wanted in row.name.casefold()]
    if not matches:
        raise Refusal(f"You have no device called {policy.clean_text(name, 60)}.")
    row = max(matches, key=lambda one: one.last_seen_at)
    if now - float(row.last_seen_at) > TARGET_ONLINE_SECONDS:
        raise Refusal(f"{policy.clean_text(row.name, 60)} isn't open right now.")
    speaker = getattr(session, "active_device_id", None)
    return row, speaker


def _device_name(env: Env, device_id: str) -> str | None:
    """The name of one of this person's signed-in devices, or None."""
    from selecta.playback.schema import devices

    with transaction(env.engine, env.workspace_id) as conn:
        name = conn.execute(
            sa.select(devices.c.name).where(
                devices.c.workspace_id == env.workspace_id, devices.c.user_id == env.user_id,
                devices.c.id == device_id, devices.c.signed_out_at.is_(None))
        ).scalar()
    return policy.clean_text(name, 60) if name else None


def _move_page(device_id: str, name: str, *, back: bool = False) -> dict[str, Any]:
    """The page's part of a move (`run_on_page`); `undo` marks the move back of an Undo."""
    args: dict[str, Any] = {"device_id": device_id, "device_name": name, "move": True}
    if back:
        args["undo"] = True
    return {"kind": "playback.moveTo", "args": args}


def move_to(env: Env, args: dict[str, Any]) -> dict[str, Any]:
    """`playback.moveTo`: the page asks that device to take the music over (the existing move
    offer, `POST /api/playback/start-asks` with `move`): only a device can make itself the
    speaker (ADR-0461), so the card's page does it and reports back (`/done`). The device that
    was playing is kept for Undo, which moves the music back to it the same way."""
    row, speaker = device_named(env, str(args["device"]))
    if env.base is not None and (speaker or "") != env.base:
        raise Refusal("The music moved since Lucy asked. Ask Lucy to redo it.", stale=True)
    if speaker == row.id:
        raise Refusal(f"The music is already playing on {policy.clean_text(row.name, 60)}.")
    name = policy.clean_text(row.name, 60)
    was = _device_name(env, speaker) if speaker else None
    back = {"device_id": speaker, "device_name": was} if speaker and was else None
    return {"message": f"Moving the music to {name}.", "next_up": None, "undo": back,
            "run_on_page": _move_page(row.id, name)}


def undo_move(env: Env, data: dict[str, Any]) -> dict[str, Any]:
    """Undo of `playback.moveTo`: the page asks the device that was playing to take the music
    back (`run_on_page` marked `undo`), and says how it went through `/done`."""
    device = str(data.get("device_id") or "")
    name = _device_name(env, device) if device else None
    if not name:
        raise Refusal("The device that was playing isn't signed in any more, so the music "
                      "can't go back to it.")
    return {"message": f"Moving the music back to {name}.", "run_on_page": _move_page(
        device, name, back=True)}


DO = {
    "mix.apply": apply_change, "mix.playNew": play_new, "mix.saveDraft": save_draft,
    "mix.playNext": play_next, "mix.skipTo": skip_to, "mix.steer": steer,
    "mix.transition": transition, "mix.lock": lock, "songs.neverPlay": never_play,
    "songs.favourite": favourite, "transitions.rate": rate, "room.open": open_room,
    "room.end": end_room, "room.requests": room_requests, "playback.moveTo": move_to,
}
"""What each kind does once accepted."""
UNDO = {
    "mix.apply": undo_mix, "mix.playNew": undo_mix, "mix.saveDraft": undo_draft,
    "mix.playNext": undo_mix, "mix.steer": undo_mix, "mix.transition": undo_mix,
    "mix.lock": undo_mix, "songs.neverPlay": undo_never, "songs.favourite": undo_favourite,
    "transitions.rate": undo_rate, "room.open": undo_room, "playback.moveTo": undo_move,
    "room.requests": undo_requests,
}
"""How each kind is undone. A kind not here has no Undo (`cloud_cards.NO_UNDO` says why)."""


__all__ = ["ACCOUNT", "DO", "UNDO", "Env", "Refusal", "account", "account_recipe", "digest",
           "env_of", "fingerprint", "next_up", "order_hash", "playing_index", "queue_skip",
           "session_of", "song_words", "undo_mix", "undo_record", "write_order"]
