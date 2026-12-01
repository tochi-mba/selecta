"""The account's current mix changed: every open device hears it (`mix.current`).

`local_media/current_mix.py` says which recipe is current. With `cloud.account_mixes` the current
mix is the account's own (the `queue` rows), so each route that changes which mix is current (a
whole new order, playing a draft, Undo, clearing) sends the same topic, marked `account`, with
what the mix now is: its song ids in order, its name, and the device that changed it. A device
that already shows that order does nothing; another reads `GET /api/mix` again; a speaker keeps
playing and offers the new mix (web/src/cloud/useAccountMix.tsx). Two devices: the last change
stands, and Undo brings back the one before it, which every device hears the same way.

The event is sent inside the route's own write, so it goes out only when the change does.
`mix_id` and `revision` read as "no recipe chosen" to a browser built before this.

`origin` says what made the change: `device` (a person on a device), `lucy` (Lucy, asked from
the device named), or `undo`. `keep_playing` marks a change to the mix that is playing rather
than a whole new mix: with `cloud.live_merge` the speaker merges it into the music (the song
playing carries on and the next song is the new next one) and says so briefly, with Undo, instead
of offering a new mix. Undo always keeps playing; Lucy keeps playing unless told otherwise; a
device's change is a new mix unless it says `keep_playing`. A route reads both from its query
(`origin=lucy`, `keep_playing=1`); `undo` is never taken from a query, only from the Undo
route. `updated_by_device_id` lets the device that made a change know its own.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.engine_store.mixes import StoreMixes
from selecta.local_media.current_mix import TOPIC

# the query parameter a change names its device by, as `/requests/insert` does
DEVICE_PARAM = "device_id"
# the query parameters a change says what made it by, and whether the music keeps playing
ORIGIN_PARAM = "origin"
KEEP_PLAYING_PARAM = "keep_playing"
ORIGINS = ("device", "lucy", "undo")
_YES = frozenset({"1", "true", "yes"})
_NO = frozenset({"0", "false", "no"})


def asked(origin: str | None, keep_playing: str | None) -> tuple[str, bool]:
    """`origin` and `keep_playing` from a route's query: only `lucy` is taken as an origin there
    (anything else is a device), and Lucy keeps playing unless `keep_playing` says no."""
    who = "lucy" if origin == "lucy" else "device"
    said = (keep_playing or "").strip().lower()
    if said in _YES:
        return who, True
    if said in _NO:
        return who, False
    return who, who == "lucy"


def device_name(mixes: StoreMixes, device_id: str | None) -> str | None:
    """The changing device's name, when it is a signed-in device of this workspace."""
    from selecta.playback.schema import devices

    if not device_id or len(device_id) > 64:
        return None
    return mixes.connection.execute(
        sa.select(devices.c.name).where(
            devices.c.workspace_id == mixes.store.workspace_id, devices.c.id == device_id
        )
    ).scalar()


def told(
    mixes: StoreMixes,
    answer: dict,
    device_id: str | None,
    *,
    origin: str = "device",
    keep_playing: bool = False,
) -> dict:
    """Send `mix.current` for the current mix in `answer` (the route's own reply, so the order is
    the one every device reads back). Returns `answer`.

    `origin` says who changed it when it was not a device's own edit: "lucy" for one of Lucy's
    actions the person accepted, "undo" for its Undo (docs/engineering/lucy-actions.md). Such
    a change keeps the music playing (`keep_playing`): the speaker merges the new order in
    rather than offering to start it from the top. Left out, the event is exactly as before."""
    from selecta.persistence import db_now
    from selecta.work import outbox

    if origin not in ORIGINS:
        raise ValueError(f"unknown origin: {origin}")
    connection = mixes.connection
    songs = [item["song_id"] for item in answer["mix"]]
    now = db_now(connection)
    named = device_name(mixes, device_id)
    event = {
        "account": True,
        "mix_id": None,
        "revision": 0,
        "order": ",".join(str(song) for song in songs),
        "songs": len(songs),
        "name": answer["name"],
        "updated_at": now,
        "updated_by_device_name": named,
        # only a device of this workspace is named, by id as by name
        "updated_by_device_id": device_id if named is not None else None,
        "origin": origin,
        "keep_playing": bool(keep_playing),
    }
    outbox.emit(connection, TOPIC, mixes.store.workspace_id, event, now)
    return answer


__all__ = [
    "DEVICE_PARAM",
    "KEEP_PLAYING_PARAM",
    "ORIGINS",
    "ORIGIN_PARAM",
    "asked",
    "device_name",
    "told",
]
