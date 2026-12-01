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
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.engine_store.mixes import StoreMixes
from selecta.local_media.current_mix import TOPIC

# the query parameter a change names its device by, as `/requests/insert` does
DEVICE_PARAM = "device_id"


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


def told(mixes: StoreMixes, answer: dict, device_id: str | None, *,
         origin: str | None = None) -> dict:
    """Send `mix.current` for the current mix in `answer` (the route's own reply, so the order is
    the one every device reads back). Returns `answer`.

    `origin` says who changed it when it was not a device's own edit: "lucy" for one of Lucy's
    actions the person accepted, "undo" for its Undo (docs/engineering/lucy-actions.md). Such
    a change keeps the music playing (`keep_playing`): the speaker merges the new order in
    rather than offering to start it from the top. Left out, the event is exactly as before."""
    from selecta.persistence import db_now
    from selecta.work import outbox

    connection = mixes.connection
    songs = [item["song_id"] for item in answer["mix"]]
    now = db_now(connection)
    event = {
        "account": True,
        "mix_id": None,
        "revision": 0,
        "order": ",".join(str(song) for song in songs),
        "songs": len(songs),
        "name": answer["name"],
        "updated_at": now,
        "updated_by_device_name": device_name(mixes, device_id),
    }
    if origin is not None:
        event["origin"] = origin
        event["keep_playing"] = True
    outbox.emit(connection, TOPIC, mixes.store.workspace_id, event, now)
    return answer


__all__ = ["DEVICE_PARAM", "device_name", "told"]
