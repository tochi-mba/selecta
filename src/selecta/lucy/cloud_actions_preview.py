"""What an action's card says before the person decides (each operation's WeftAI `preview`).

A preview only reads. It runs in Lucy's turn when a step waits for the person (ADR-0016) and
returns:

- `title` and `summary`: the card's headline and one line about the change;
- `card`: the contract's preview, `{before?, after?, removed?, added?, minutes?, next_up?}` (for
  a mix change: "-21 songs, 82 to 61, next up: X"), or None;
- `base`: what the change is made against, which the action re-checks when it runs (the mix
  order the page sends as `x-mix-order`, the room, the speaker, the songs' marks);
- `target`: what it changes, so a newer action of the same kind and target replaces this one.

`cloud_actions.keep_step` splits them into the action's row; the page sees `card` as `preview`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from selecta.lucy import cloud_actions_run as run
from selecta.lucy import cloud_cards, policy
from selecta.persistence import transaction


def _songs(count: int) -> str:
    return "1 song" if count == 1 else f"{count} songs"


def _named(words: dict[str, str] | None) -> str:
    return f"{words['artist']} - {words['title']}" if words else ""


def _minutes(mixes: Any, songs: Sequence[int]) -> int:
    known = mixes.songs_by_id(list(songs))
    return round(sum(float((known.get(one) or {}).get("duration") or 0) for one in songs) / 60)


def _mix_state(env: run.Env) -> tuple[Any, list[int], int | None]:
    """The account mix's items, its order and where it is playing, read in one look."""
    from selecta import mix

    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        items = mix._items(mixes)
        order = [int(item[0]) for item in items]
        at = run.playing_index(run.session_of(mixes.connection, env.workspace_id), order)
    return items, order, at


def _proposal_songs(env: run.Env, revision: str) -> tuple[Any, list[int]]:
    from selecta.lucy import cloud_proposals

    with transaction(env.engine, env.workspace_id) as conn:
        row = cloud_proposals.row_by_id(conn, env.workspace_id, revision)
    return row, list(dict.fromkeys(int(one) for one in row.song_ids))


def _in_front(old: Sequence[int], new: Sequence[int], at: int | None) -> int:
    """How many songs new to the mix come before the song playing now (`old[at]`) in `new`, at
    its place nearest where it played, as the speaker's merge finds it."""
    if at is None:
        return 0
    places = [place for place, one in enumerate(new) if one == old[at]]
    if not places:
        return 0
    here = min(places, key=lambda place: abs(place - at))
    known = set(old)
    return sum(1 for one in new[:here] if one not in known)


def _apply(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    from selecta import mix

    row, new = _proposal_songs(env, args["revision"])
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        items = mix._items(mixes)
        old = [int(item[0]) for item in items]
        session = run.session_of(mixes.connection, env.workspace_id)
        coming = run.next_up(mixes, items, [(one,) for one in new], session)
        at = run.playing_index(session, old)
        locked_out = [one for one, _seam, lock in items if lock and int(one) not in new]
        minutes = _minutes(mixes, new)
    removed = sum(1 for one in old if one not in new)
    added = sum(1 for one in new if one not in old)
    summary = policy.clean_text(row.summary, 300) or (
        f"{_songs(removed)} out, {_songs(added)} in." if removed or added else
        "The same songs in a new order.")
    early = _in_front(old, new, at)
    if early:
        # checked here, not taken from Lucy's summary: the person sees it before Apply
        summary += (f" {early} of the added songs {'goes' if early == 1 else 'go'} in front "
                    f"of the song playing now, so {'it' if early == 1 else 'they'} won't play "
                    "this time through.")
    if locked_out:
        summary += f" It cuts {_songs(len(locked_out))} you locked."
    card = {"before": len(old), "after": len(new), "removed": removed, "added": added,
            "minutes": minutes}
    if coming:
        card["next_up"] = coming
    return {"title": cloud_cards.action_title("mix.apply"), "summary": summary, "card": card,
            "base": run.fingerprint(items), "target": "account"}


def _play_new(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    row, new = _proposal_songs(env, args["revision"])
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        from selecta import mix

        before = len(mix._items(mixes))
        minutes = _minutes(mixes, new)
        first = run.song_words(mixes, new[0]) if new else None
    card = {"before": before, "after": len(new), "minutes": minutes}
    if first:
        card["next_up"] = first
    return {"title": cloud_cards.action_title("mix.playNew", row.name),
            "summary": policy.clean_text(row.summary, 300)
            or f"{_songs(len(new))}, about {minutes} minutes. Your mix now becomes a draft.",
            "card": card, "base": None, "target": "account"}


def _save_draft(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    songs = args.get("songs")
    name = args.get("name") or ""
    if songs:
        count = len(songs)
        what = f"{_songs(count)} as a draft" + (f" called {name}" if name else "")
    else:
        items, _order, _at = _mix_state(env)
        count = len(items)
        what = "Your current mix as a draft" + (f" called {name}" if name else "")
    return {"title": cloud_cards.action_title("mix.saveDraft", name or None),
            "summary": f"{what}, in My Mixes. Nothing that plays changes.",
            "card": {"after": count}, "base": None, "target": f"draft:{name.casefold()}"}


def _play_next(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    items, order, at = _mix_state(env)
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        words = run.song_words(mixes, int(args["song"]))
    where = "right after the song playing now" if at is not None else "first, as nothing plays"
    return {"title": cloud_cards.action_title("mix.playNext", _named(words)),
            "summary": f"{_named(words)} plays {where}.",
            "card": {"before": len(order),
                     "after": len(order) + (0 if int(args["song"]) in order else 1),
                     "next_up": words},
            "base": run.fingerprint(items), "target": "account:next"}


def _skip_to(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    items, _order, _at = _mix_state(env)
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        words = run.song_words(mixes, int(args["song"]))
    return {"title": cloud_cards.action_title("mix.skipTo", _named(words)),
            "summary": f"Jumps to song {args['position']} now. Skipping can't be undone.",
            "card": {"next_up": words}, "base": run.fingerprint(items), "target": "playback"}


def _steer(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    direction = {"lift": "build up", "calm": "cool down"}.get(args["direction"], "hold steady")
    items, order, _at = _mix_state(env)
    return {"title": cloud_cards.action_title("mix.steer", direction),
            "summary": (f"Adds songs after the song playing now, about {args['minutes']} "
                        f"minutes of them, that {direction}." if args.get("minutes") else
                        f"Adds up to {_songs(args['songs'])} after the song playing now that "
                        f"{direction}."),
            "card": {"before": len(order)}, "base": run.fingerprint(items),
            "target": "account:steer"}


def _transition(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    items, _order, _at = _mix_state(env)
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        into = run.song_words(mixes, int(args["into"]))
    move = str(args["move"]).replace("_", " ")
    return {"title": cloud_cards.action_title("mix.transition", f"into {into['title']}"),
            "summary": f"The move into {_named(into)} becomes {move}.", "card": None,
            "base": run.fingerprint(items), "target": f"seam:{args['from']}-{args['into']}"}


def _lock(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    items, _order, _at = _mix_state(env)
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        words = run.song_words(mixes, int(args["song"]))
    said = ("stays at song {} through later changes" if args["locked"]
            else "can move again from song {}").format(args["position"])
    return {"title": cloud_cards.action_title("mix.lock", words["title"]),
            "summary": f"{_named(words)} {said}.", "card": None,
            "base": run.fingerprint(items), "target": f"lock:{args['song']}"}


def _marks(env: run.Env, args: dict[str, Any], kind: str) -> dict[str, Any]:
    from selecta.local_media.schema import local_songs

    songs = [int(one) for one in args["songs"]]
    import sqlalchemy as sa

    with transaction(env.engine, env.workspace_id) as conn:
        rows = conn.execute(
            sa.select(local_songs.c.id, local_songs.c.title, local_songs.c.artist,
                      local_songs.c.never_play)
            .where(local_songs.c.workspace_id == env.workspace_id, local_songs.c.id.in_(songs))
        ).all()
    found = {int(row.id): row for row in rows}
    first = found.get(songs[0]) if songs else None
    about = (f"{policy.clean_text(first.artist, 80)} - {policy.clean_text(first.title, 80)}"
             if first is not None and len(songs) == 1 else _songs(len(songs)))
    if kind == "songs.neverPlay":
        on = args.get("never", True)
        summary = (f"{about}: left out of every mix SelectaDJ makes." if on
                   else f"{about}: can play again.")
        base = json.dumps({str(one): bool(row.never_play) for one, row in found.items()},
                          sort_keys=True)
    else:
        on = args.get("favourite", True)
        summary = f"{about}: {'added to' if on else 'taken out of'} your favourites."
        base = None
    target = f"{kind}:" + ",".join(str(one) for one in sorted(songs))
    return {"title": cloud_cards.action_title(kind, about), "summary": summary, "card": None,
            "base": base, "target": target[:200]}


def _rate(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    key, state = run.seam_key(env, int(args["from"]), int(args["into"]))
    ready = key is not None and state.get("status") == "ready"
    with run.account(env.engine, env.workspace_id, write=False) as mixes:
        into = run.song_words(mixes, int(args["into"]))
    summary = (f"Rates the transition into {_named(into)} {args['rating']}." if ready else
               "That transition hasn't been prepared yet, so it can't be rated yet.")
    return {"title": cloud_cards.action_title("transitions.rate", f"into {into['title']}"),
            "summary": summary, "card": None, "base": key if ready else None,
            "target": f"rate:{args['from']}-{args['into']}"}


def _open_room(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    preset = f" ({policy.clean_text(args['preset'], 40)})" if args.get("preset") else ""
    return {"title": cloud_cards.action_title("room.open", args["name"]),
            "summary": f"Opens a room called {args['name']}{preset} that guests can join.",
            "card": None, "base": None, "target": "room"}


def _live_room(env: run.Env) -> Any:
    import sqlalchemy as sa

    from selecta.lucy import cloud_requests
    from selecta.rooms.schema import rooms

    with transaction(env.engine, env.workspace_id) as conn:
        room = cloud_requests.own_room(conn, env.workspace_id, None)
        name = None if room is None else conn.execute(sa.select(rooms.c.name).where(
            rooms.c.workspace_id == env.workspace_id, rooms.c.id == room)).scalar()
    return room, name


def _end_room(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    room, name = _live_room(env)
    return {"title": cloud_cards.action_title("room.end", name),
            "summary": "Ends the room: guests can't request songs any more." if room
            else "You have no room open.", "card": None, "base": room, "target": "room"}


def _requests(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    room, _name = _live_room(env)
    take = args.get("decision") != "decline"
    count = len(args.get("songs") or [])
    return {"title": cloud_cards.action_title(
                "room.requests", f"{'take' if take else 'turn down'} {_songs(count)}"),
            "summary": ("Takes these guests' songs into your mix." if take
                        else "Turns these guests' songs down."),
            "card": None, "base": room,
            "target": "requests:" + ",".join(str(one) for one in sorted(args.get("songs") or
                                                                       []))[:180]}


def _move_to(env: run.Env, args: dict[str, Any]) -> dict[str, Any]:
    row, speaker = run.device_named(env, args["device"])
    name = policy.clean_text(row.name, 60)
    return {"title": cloud_cards.action_title("playback.moveTo", f"to {name}"),
            "summary": f"The music carries on from {name}.", "card": None,
            "base": speaker or "", "target": "playback"}


DESCRIBE = {
    "mix.apply": _apply, "mix.playNew": _play_new, "mix.saveDraft": _save_draft,
    "mix.playNext": _play_next, "mix.skipTo": _skip_to, "mix.steer": _steer,
    "mix.transition": _transition, "mix.lock": _lock,
    "songs.neverPlay": lambda env, args: _marks(env, args, "songs.neverPlay"),
    "songs.favourite": lambda env, args: _marks(env, args, "songs.favourite"),
    "transitions.rate": _rate, "room.open": _open_room, "room.end": _end_room,
    "room.requests": _requests, "playback.moveTo": _move_to,
}


def describe(kind: str, args: dict[str, Any], env: run.Env) -> dict[str, Any]:
    """The preview of one action (module notes). A refusal is said as its summary, so the card
    still shows; the action says the same again if the person accepts it."""
    try:
        return DESCRIBE[kind](env, args)
    except run.Refusal as refused:
        return {"title": cloud_cards.action_title(kind), "summary": refused.message,
                "card": None, "base": None, "target": ""}


__all__ = ["DESCRIBE", "describe"]
