"""Every module that declares tables, so `metadata` is complete before migrations look at it.

A package that adds a table module adds it to `TABLE_MODULES`; `load_all_tables()` imports them all.
`include_object` keeps Alembic away from the original hand-made SQLite tables, which aren't
declared here and must never be altered or dropped by a migration.
"""

from __future__ import annotations

import importlib

from selecta.persistence import metadata

TABLE_MODULES: tuple[str, ...] = (
    "selecta.identity.schema",
    "selecta.identity.storage_mode_schema",
    "selecta.authz.schema",
    "selecta.billing.schema",
    "selecta.usage.schema",
    "selecta.storage.schema",
    "selecta.storage.seam_cache_schema",
    "selecta.storage.rights_schema",
    "selecta.local_media.schema",
    "selecta.local_media.recipe_schema",
    "selecta.local_media.lyrics_schema",
    "selecta.local_media.current_mix_schema",
    "selecta.local_media.versions_schema",
    "selecta.local_media.hashes_schema",
    "selecta.lucy.cloud_schema",
    "selecta.lucy.cloud_plan_schema",
    "selecta.lucy.cloud_action_schema",
    "selecta.work.schema",
    "selecta.ai.schema",
    "selecta.ai.usage_schema",
    "selecta.flags.rules",
    "selecta.lucy.schema",
    "selecta.playback.schema",
    "selecta.playback.zone_schema",
    "selecta.playback.default_speaker_schema",
    "selecta.rooms.schema",
    "selecta.rooms.social_schema",
    "selecta.admin.schema",
    "selecta.admin.settings_schema",
    "selecta.business.schema",
    "selecta.business.hours_schema",
    "selecta.business.commercial_schema",
    "selecta.business.content.schema",
    "selecta.business.rooms.schema",
    "selecta.business.rooms.social_schema",
    "selecta.business.people.schema",
    "selecta.business.people.setup_schema",
    "selecta.replay.schema",
    "selecta.catalog.schema",
    "selecta.engine_store.schema",
    "selecta.engine_store.chord_index_schema",
    "selecta.engine_store.mix_review_schema",
    "selecta.engine_store.sweep_due_schema",
    "selecta.taste.schema",
    "selecta.survey.schema",
    "selecta.observability.health_schema",
)


def load_all_tables() -> None:
    for name in TABLE_MODULES:
        importlib.import_module(name)


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Only objects that belong to tables declared on our metadata take part in migrations."""
    if type_ == "table":
        return name in metadata.tables
    table = getattr(obj, "table", None)
    if table is not None:
        return table.name in metadata.tables
    return True
