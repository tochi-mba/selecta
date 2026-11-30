"""Venue Lucy's operations as one bundle of the core (ADR-0490 LR-0490-10, ADR-0450).

When Lucy programmes a business zone her songs are only the zone's effective pool, a proposal
is checked against the zone's music rules before it can apply, and she may only suggest a rule
change for a manager to approve (`selecta.business.content.lucy_venue`, whose host functions
these operations wrap). This is that profile's own `Builder("venue")` bundle: its operations,
its tiers (read and propose only) and its card words. It shares nothing with Cloud's or local
Lucy's bundles: its own collection, its own registry and its own runtimes.

Every handler reads the zone from `run.ctx.venue` (an object with `conn` and `scope`, a
`lucy_venue.VenueScope`), never from the model's input, so a plan cannot name another zone.
"""

from __future__ import annotations

import functools
from typing import Any

from weftai import BaseModel, FieldSpec, collection, ref, value
from weftai.schema.spec import any_schema, integer_schema, object_schema, string_schema

from selecta.lucy import policy
from selecta.lucy.core import Builder, Bundle

MAX_SONGS = 200
"""Songs one search returns at most (`lucy_venue.LIMIT`)."""
SUGGESTION_CHARS = 400


class VenueSong(BaseModel):
    """One song the zone's rules allow now. Only what the zone's catalogue knows."""

    song_id: str
    title: str
    artist: str
    bpm: float | None = None
    energy: float | None = None


VenueSongs = collection(
    "venueSongs",
    VenueSong,
    label=lambda s: f"{s.artist} - {s.title}",
    key=lambda s: s.song_id,
    description="Songs this zone's music rules allow now (only known facts; unknown is null).",
    fields=lambda _ctx: [
        FieldSpec("title", lambda s: s.title, aliases=("name", "song")),
        FieldSpec("artist", lambda s: s.artist),
        FieldSpec("bpm", lambda s: s.bpm, aliases=("tempo",)),
        FieldSpec("energy", lambda s: s.energy),
    ],
)

CHECKED = value(object_schema({"allowed": integer_schema(), "refused": integer_schema(),
                               "message": string_schema().optional()}))
SUGGESTED = value(any_schema())


def _venue(run: Any) -> tuple[Any, Any]:
    venue = run.ctx.venue
    return venue.conn, venue.scope


def _search(run: Any) -> list[VenueSong]:
    from selecta.business.content import lucy_venue

    conn, scope = _venue(run)
    found = lucy_venue.venue_tracks(conn, scope, str(run.input.get("text") or ""))
    return [
        VenueSong(song_id=str(song["song_id"]),
                  title=policy.clean_text(song.get("title")) or "Untitled",
                  artist=policy.clean_text(song.get("artist")) or "Unknown artist",
                  bpm=song.get("bpm"), energy=song.get("energy"))
        for song in found[:MAX_SONGS]
    ]


def _check(run: Any) -> dict[str, Any]:
    from selecta.business.content import lucy_venue

    conn, scope = _venue(run)
    ids = [song.song_id for song in run.input["from"].items]
    answer = lucy_venue.check_proposal(conn, scope, ids)
    if answer.get("refused"):
        run.notice(lucy_venue.DOESNT_FIT)
    checked: dict[str, Any] = {"allowed": len(answer.get("allowed") or ()),
                               "refused": len(answer.get("refused") or ())}
    if answer.get("message"):
        checked["message"] = str(answer["message"])
    return checked


def _suggest(run: Any) -> dict[str, Any]:
    from selecta.business.content import lucy_venue

    conn, scope = _venue(run)
    words = policy.clean_text(run.input.get("suggestion"), SUGGESTION_CHARS)
    return lucy_venue.suggest_rule_change(conn, scope, words)


def _visual(operation: str, _step_input: Any, result: dict) -> dict[str, Any]:
    if result.get("status") != "ok" or operation != "venue.tracks.search":
        return {}
    items = list(result.get("items") or ())
    return {"filters": [], "matched": result.get("count") or len(items),
            "items": [{"title": s.title, "artist": s.artist} for s in items[:24]
                      if isinstance(s, VenueSong)]}


def _build() -> Bundle:
    b = Builder("venue", visual=_visual)
    b.define(
        "venue.tracks.search",
        "Songs this zone's music rules allow now, whose title or artist contains `text`. "
        "Start here: no other song may be used in this zone.",
        object_schema({"text": string_schema().optional()}), VenueSongs, _search,
        title="Searching this zone's songs", family="search",
    )
    b.add_standard(VenueSongs, only={"filter", "count", "pick"}, family="search",
                   subject="zone songs")
    b.define(
        "venue.proposal.check",
        "Check these songs against this zone's music rules before they are proposed. A song "
        "that does not fit is only counted; the rule itself is the manager's business.",
        object_schema({"from": ref(VenueSongs)}), CHECKED, _check,
        title="Checking the zone's music rules", family="planning",
    )
    b.define(
        "venue.rules.suggest",
        "Suggest a music rule change for a manager to approve. It never changes a rule.",
        object_schema({"suggestion": string_schema()}), SUGGESTED, _suggest, tier="propose",
        title="Suggesting a rule change", family="constraints",
    )
    return b.build()


@functools.cache
def bundle() -> Bundle:
    """Venue Lucy's bundle: built once per process, and never changed after."""
    return _build()


__all__ = ["MAX_SONGS", "VenueSong", "VenueSongs", "bundle"]
