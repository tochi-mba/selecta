"""Saved Host Room Presets (`room_host_presets`) + built-in starter templates.

The built-in ones leave "Learn from guests" unticked, as a new room does (T-20261129-20f7): a
host who wants it ticks it, and can save that as a preset of their own."""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta.persistence import new_id, transaction
from selecta.rooms.settings import RoomSettings
from selecta.taste.schema import room_host_presets

MAX_PRESETS_PER_WORKSPACE = 20

BUILTIN_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "builtin:house_party",
        "name": "House Party",
        "builtin": True,
        "settings": RoomSettings(
            votes=True,
            reactions=True,
            rounds=True,
            dedications=True,
            learn_from_guests=False,
            recap=True,
        ).to_json(),
    },
    {
        "id": "builtin:dinner_chill",
        "name": "Dinner Chill",
        "builtin": True,
        "settings": RoomSettings(
            votes=True,
            reactions=True,
            rounds=False,
            dedications=True,
            learn_from_guests=False,
            recap=True,
        ).to_json(),
    },
    {
        "id": "builtin:family_clean",
        "name": "Family Clean",
        "builtin": True,
        "settings": RoomSettings(
            votes=True,
            reactions=True,
            rounds=False,
            dedications=False,
            learn_from_guests=False,
            recap=True,
        ).to_json(),
    },
)


def list_presets(engine: Engine, workspace_id: str) -> list[dict[str, Any]]:
    """Return built-in templates followed by the workspace's saved host presets."""
    with transaction(engine, workspace_id) as conn:
        rows = conn.execute(
            sa.select(
                room_host_presets.c.id,
                room_host_presets.c.name,
                room_host_presets.c.settings,
                room_host_presets.c.updated_at,
            )
            .where(room_host_presets.c.workspace_id == workspace_id)
            .order_by(room_host_presets.c.updated_at.desc())
            .limit(MAX_PRESETS_PER_WORKSPACE)
        ).all()
    saved = [
        {
            "id": str(row.id),
            "name": str(row.name),
            "builtin": False,
            "settings": dict(row.settings) if isinstance(row.settings, Mapping) else {},
            "updated_at": float(row.updated_at),
        }
        for row in rows
    ]
    return [*BUILTIN_PRESETS, *saved]


def save_preset(
    engine: Engine,
    workspace_id: str,
    name: str,
    settings: Mapping[str, Any],
) -> dict[str, Any]:
    """Create or update a named host room preset after validating with `RoomSettings`."""
    cleaned = " ".join((name or "").split()).strip()
    if not cleaned or len(cleaned) > 48:
        raise ValueError("Preset name must be between 1 and 48 characters.")
    validated = RoomSettings.from_json(dict(settings)).to_json()
    now = time.time()
    with transaction(engine, workspace_id) as conn:
        existing = conn.execute(
            sa.select(room_host_presets.c.id).where(
                room_host_presets.c.workspace_id == workspace_id,
                room_host_presets.c.name == cleaned,
            )
        ).first()
        if existing is not None:
            preset_id = str(existing[0])
            conn.execute(
                sa.update(room_host_presets)
                .where(
                    room_host_presets.c.workspace_id == workspace_id,
                    room_host_presets.c.id == preset_id,
                )
                .values(settings=validated, updated_at=now)
            )
        else:
            count = int(
                conn.execute(
                    sa.select(sa.func.count())
                    .select_from(room_host_presets)
                    .where(room_host_presets.c.workspace_id == workspace_id)
                ).scalar_one()
            )
            if count >= MAX_PRESETS_PER_WORKSPACE:
                raise ValueError(f"You can keep at most {MAX_PRESETS_PER_WORKSPACE} room presets.")
            preset_id = new_id()
            conn.execute(
                sa.insert(room_host_presets).values(
                    id=preset_id,
                    workspace_id=workspace_id,
                    name=cleaned,
                    settings=validated,
                    created_at=now,
                    updated_at=now,
                )
            )
    return {
        "id": preset_id,
        "name": cleaned,
        "builtin": False,
        "settings": validated,
        "updated_at": now,
    }


def delete_preset(engine: Engine, workspace_id: str, preset_id: str) -> bool:
    """Delete a saved preset belonging to `workspace_id`; returns True if removed."""
    with transaction(engine, workspace_id) as conn:
        changed = conn.execute(
            sa.delete(room_host_presets).where(
                room_host_presets.c.workspace_id == workspace_id,
                room_host_presets.c.id == preset_id,
            )
        ).rowcount
    return bool(changed)


__all__ = [
    "BUILTIN_PRESETS",
    "MAX_PRESETS_PER_WORKSPACE",
    "delete_preset",
    "list_presets",
    "save_preset",
]
