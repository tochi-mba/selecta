"""Saved-mix render reviews & listening notices (Phase 6).

Tracks the accepted rendered transition clip digest per `(workspace_id, mix_key, pair_key)`.
When a rerender produces a DIFFERENT rendered clip digest than what was previously saved/heard
for that mix, marks ONLY that mix and those affected transitions as needing listen-through:

    "Some transitions in this mix may sound different after rendering. Listen through before
    playing it live."

Suppression guarantees:
- First render (no prior accepted digest) NEVER raises a notice.
- Identical-original transfers and exact cache hits (same `clip_digest`) NEVER raise a notice.
- Unaffected mixes are untouched.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.engine_store import EngineStore
from selecta.engine_store.mix_review_schema import mix_render_reviews
from selecta.engine_store.schema import drafts, queue
from selecta.persistence import db_now, transaction

log = logging.getLogger(__name__)

LISTEN_THROUGH_NOTICE = (
    "Some transitions in this mix may sound different after rendering. "
    "Listen through before playing it live."
)


def mix_key_for(draft_id: int | None) -> str:
    return "current" if draft_id is None else f"draft:{int(draft_id)}"


def pair_key_for(a_song_id: int, b_song_id: int) -> str:
    return f"{int(a_song_id)}>{int(b_song_id)}"


def record_rendered_transition(
    conn: Connection,
    workspace_id: str,
    mix_key: str,
    pair_key: str,
    clip_digest: str,
    *,
    heard: bool = False,
) -> dict[str, Any]:
    """Record a rendered transition clip digest for `(workspace_id, mix_key, pair_key)`.

    Returns `{"changed": bool, "needs_listen_through": bool}`.
    """
    digest = clip_digest.strip().lower()
    now = float(db_now(conn))
    existing = conn.execute(
        sa.select(mix_render_reviews).where(
            mix_render_reviews.c.workspace_id == workspace_id,
            mix_render_reviews.c.mix_key == mix_key,
            mix_render_reviews.c.pair_key == pair_key,
        )
    ).mappings().first()
    if existing is None:
        conn.execute(
            mix_render_reviews.insert().values(
                workspace_id=workspace_id,
                mix_key=mix_key,
                pair_key=pair_key,
                accepted_digest=digest,
                latest_digest=digest,
                needs_listen_through=False,
                accepted_at=now,
                updated_at=now,
            )
        )
        return {"changed": False, "needs_listen_through": False}

    if heard:
        conn.execute(
            sa.update(mix_render_reviews)
            .where(
                mix_render_reviews.c.workspace_id == workspace_id,
                mix_render_reviews.c.mix_key == mix_key,
                mix_render_reviews.c.pair_key == pair_key,
            )
            .values(
                accepted_digest=digest,
                latest_digest=digest,
                needs_listen_through=False,
                accepted_at=now,
                updated_at=now,
            )
        )
        return {"changed": False, "needs_listen_through": False}

    changed = str(existing["accepted_digest"]).lower() != digest
    conn.execute(
        sa.update(mix_render_reviews)
        .where(
            mix_render_reviews.c.workspace_id == workspace_id,
            mix_render_reviews.c.mix_key == mix_key,
            mix_render_reviews.c.pair_key == pair_key,
        )
        .values(
            latest_digest=digest,
            needs_listen_through=changed,
            updated_at=now,
        )
    )
    return {"changed": changed, "needs_listen_through": changed}


def review_for_mix(
    conn: Connection,
    workspace_id: str,
    mix_key: str,
    active_pair_keys: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Current listening-notice status for one mix."""
    query = sa.select(
        mix_render_reviews.c.pair_key,
        mix_render_reviews.c.needs_listen_through,
    ).where(
        mix_render_reviews.c.workspace_id == workspace_id,
        mix_render_reviews.c.mix_key == mix_key,
        mix_render_reviews.c.needs_listen_through.is_(True),
    )
    if active_pair_keys is not None:
        wanted = list(dict.fromkeys(active_pair_keys))
        if not wanted:
            return {"needs_listen_through": False, "affected_transitions": [], "notice": None}
        query = query.where(mix_render_reviews.c.pair_key.in_(wanted))
    rows = list(conn.execute(query).scalars())
    if active_pair_keys is not None:
        order = {k: i for i, k in enumerate(active_pair_keys)}
        rows.sort(key=lambda k: order.get(k, 10**9))
    else:
        rows.sort()
    needs = bool(rows)
    return {
        "needs_listen_through": needs,
        "affected_transitions": rows,
        "notice": LISTEN_THROUGH_NOTICE if needs else None,
    }


def acknowledge_mix_review(
    conn: Connection,
    workspace_id: str,
    mix_key: str,
    pair_keys: Sequence[str] | None = None,
) -> int:
    """Clear listen-through notice for reviewed transition(s) in a mix."""
    now = float(db_now(conn))
    query = (
        sa.update(mix_render_reviews)
        .where(
            mix_render_reviews.c.workspace_id == workspace_id,
            mix_render_reviews.c.mix_key == mix_key,
        )
        .values(
            accepted_digest=mix_render_reviews.c.latest_digest,
            needs_listen_through=False,
            accepted_at=now,
            updated_at=now,
        )
    )
    if pair_keys is not None:
        wanted = list(dict.fromkeys(pair_keys))
        if not wanted:
            return 0
        query = query.where(mix_render_reviews.c.pair_key.in_(wanted))
    result = conn.execute(query)
    return int(result.rowcount or 0)


def _mix_pairs_in_workspace(conn: Connection, workspace_id: str) -> dict[str, set[str]]:
    """Map each saved mix (`current` and `draft:{id}`) to its set of `{a}>{b}` pair keys."""
    by_mix: dict[str, set[str]] = {}
    q_ids = [
        int(song_id)
        for song_id in conn.execute(
            sa.select(queue.c.song_id)
            .where(queue.c.workspace_id == workspace_id)
            .order_by(queue.c.position.asc())
        ).scalars()
    ]
    if len(q_ids) >= 2:
        by_mix["current"] = {pair_key_for(q_ids[i], q_ids[i + 1]) for i in range(len(q_ids) - 1)}
    for row in conn.execute(
        sa.select(drafts.c.id, drafts.c["items"]).where(drafts.c.workspace_id == workspace_id)
    ).mappings():
        try:
            items = json.loads(row["items"] or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(items, list) or len(items) < 2:
            continue
        ids = [int(entry[0]) for entry in items if isinstance(entry, list) and entry]
        if len(ids) >= 2:
            by_mix[mix_key_for(int(row["id"]))] = {
                pair_key_for(ids[i], ids[i + 1]) for i in range(len(ids) - 1)
            }
    return by_mix


def record_for_hosted_seams(
    engine: Engine, workspace_id: str, ready: Sequence[dict[str, Any]]
) -> int:
    """Production hook called from `hosted_brain.keep_seams` for every ready hosted seam.

    Updates `mix_render_reviews` for every saved mix in `workspace_id` that contains that
    `(a_song_id, b_song_id)` transition pair. Never raises so playback is never interrupted.
    """
    if not ready:
        return 0
    from selecta.hosted_brain import catalogue_ids

    try:
        store = EngineStore(engine, workspace_id)
        shas = [
            sha
            for item in ready
            for sha in (item.get("a_sha256"), item.get("b_sha256"))
            if sha
        ]
        ids_by_sha = catalogue_ids(store, shas)
        if not ids_by_sha:
            return 0
        updates: list[tuple[str, str]] = []
        for item in ready:
            a_id = ids_by_sha.get(str(item.get("a_sha256") or "").lower())
            b_id = ids_by_sha.get(str(item.get("b_sha256") or "").lower())
            checksum = str((item.get("row") or {}).get("checksum") or "").strip().lower()
            if a_id and b_id and checksum:
                updates.append((pair_key_for(a_id, b_id), checksum))
        if not updates:
            return 0
        recorded = 0
        with transaction(engine, workspace_id) as conn:
            mix_pairs = _mix_pairs_in_workspace(conn, workspace_id)
            for pair_key, checksum in updates:
                for mkey, pairs in mix_pairs.items():
                    if pair_key in pairs:
                        record_rendered_transition(conn, workspace_id, mkey, pair_key, checksum)
                        recorded += 1
        return recorded
    except Exception:  # noqa: BLE001 - review tracking must never block playback
        log.exception("Could not record mix render reviews for workspace %s", workspace_id)
        return 0


__all__ = [
    "LISTEN_THROUGH_NOTICE",
    "acknowledge_mix_review",
    "mix_key_for",
    "pair_key_for",
    "record_for_hosted_seams",
    "record_rendered_transition",
    "review_for_mix",
]
