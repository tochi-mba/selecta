"""Names seeded into a local Lucy turn from what the page shows (to-do T-20261130-50a8).

Cloud seeds a plan-path turn from the page (`cloud_seeds`); this is the desktop's side, over
the local library and the mix the conversation was opened from. Before the model starts, with
`lucy.local_seeds` on, a turn holds, when each is known:

- `$playing`: the song the page says is playing, as a song of the library.
- `$selected`: the songs the page has selected.
- `$selectedSeam`: the transition the page points at (counted from 1, transition N joins songs
  N and N + 1 of the mix the conversation reads), as its two songs.

The page's word is never proof: every id must be a song of this library, and a transition must
be inside the mix. Anything else is left out without a word. The names are read fresh each turn:
a name an earlier turn seeded is removed first, so a selection that is gone is never used.
Seeding never fails a turn.
"""

from __future__ import annotations

import logging
import time
from typing import Any

log = logging.getLogger("selecta.lucy")

FLAG = "lucy.local_seeds"
PLAYING, SELECTED, SELECTED_SEAM = "playing", "selected", "selectedSeam"
NAMES = (PLAYING, SELECTED, SELECTED_SEAM)


def _on() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG, build_only=True)


def _store(store: Any, session: str, name: str, items: list[Any], notice: str) -> bool:
    if not items:
        return False
    from selecta.lucy import tools

    held = tuple(items)
    store.set(session, {
        "id": name, "operation": "tracks.search", "kind": "collection",
        "type": tools.Tracks.name, "data": held, "items": held, "count": len(held),
        "notices": (notice,), "storedAt": time.time() * 1000,
    })
    return True


def _scope_ids(ctx: Any) -> list[int]:
    """The song ids of the mix this conversation reads, in order, or none."""
    from selecta.lucy import scope_ops

    try:
        items, _name = scope_ops._items(ctx)
    except ValueError:
        return []  # a conversation with no mix has no transitions
    except Exception:  # noqa: BLE001 - the seed is optional: the conversation goes on without it
        log.warning("reading the mix for Lucy's transitions failed", exc_info=True)
        return []
    return [int(item["song_id"]) for item in items]


def seed(store: Any, session: str, ctx: Any, page: Any) -> list[str]:
    """Seed this turn's names from its page, checked against the library. Returns the words
    the turn's context says about each name seeded; none with the flag off or no page."""
    for name in NAMES:
        try:
            store.delete(session, name)
        except Exception:  # noqa: BLE001 - a store with nothing to delete
            pass
    if page is None or not _on():
        return []
    said: list[str] = []
    try:
        from selecta.lucy.tools_ops import track_of

        lib = ctx.lib()

        def tracks(ids: list[int]) -> list[Any]:
            return [track_of(lib, lib.by_id[one]) for one in ids if one in lib.by_id]

        playing = getattr(page, "playing_song_id", None)
        if playing is not None and _store(store, session, PLAYING, tracks([int(playing)]),
                                          "Playing now, as the page says."):
            said.append("$playing: the song playing now")
        chosen = tracks(page.selected())
        if _store(store, session, SELECTED, chosen, "Selected by the person on the page."):
            said.append(f"$selected: {len(chosen)} songs the person selected")
        index = getattr(page, "selected_seam_index", None)
        order = _scope_ids(ctx) if index is not None else []
        if index is not None and 1 <= index < len(order):
            pair = tracks([order[index - 1], order[index]])
            if len(pair) == 2 and _store(store, session, SELECTED_SEAM, pair,
                                         f"Transition {index}: song {index} into song "
                                         f"{index + 1} of the mix."):
                said.append(f"$selectedSeam: transition {index}, as its two songs")
    except Exception:  # a turn starts without page names, never fails on them
        log.exception("Lucy: the page's names could not be seeded; the turn goes on")
    return said


__all__ = ["FLAG", "NAMES", "seed"]
