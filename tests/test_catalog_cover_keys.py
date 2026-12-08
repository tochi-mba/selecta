"""Catalogue covers live outside the storage key layouts, and nothing deletes them by accident
(T-20261125-cc4b; the `storage.keys` module notes).

Covers (ADR-0478) are public cover art shared by every account, stored once in the derived
bucket under `catalog/v1/art/`. No workspace owns one, so no workspace store, worker or signing
route may name one, no sweep may list or delete one, and no bucket rule may expire one. Eviction
and export expiry delete what their rows name, so they keep any key that is not the workspace's
own derived file: a bad row loses its row, never a cover.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from support.cloud_export_expiry import NOW, _export
from support.cloud_jobs import made_provenance
from support.cloud_r2_lifecycle import ages, rules

from selecta.catalog import service
from selecta.persistence import transaction
from selecta.storage import derived_gc, eviction, export_expiry, keys
from selecta.storage.deletion import Deletion, DeletionKind, physical_targets
from selecta.work.schema import artifacts

WS = "ws-a"
COVER = f"{keys.CATALOG_ART_PREFIX}{'0' * 32}/500.jpg"


class Objects:
    """The object client the catalogue writes with, and the store eviction deletes through."""

    def __init__(self) -> None:
        self.put: list[str] = []
        self.deleted: list[str] = []

    def put_object(self, _bucket, key, _data, **_options) -> None:
        self.put.append(key)

    def delete(self, key: str) -> None:
        self.deleted.append(key)


def test_covers_are_written_where_the_keys_module_says():
    assert service.ART_PREFIX == keys.CATALOG_ART_PREFIX == "catalog/v1/art/"
    objects = Objects()
    made = service._store_cover(objects, "derived", b"not really a jpeg", "image/jpeg")
    assert objects.put == [made["sizes"]["500"]]
    assert made["sizes"]["500"].startswith(keys.CATALOG_ART_PREFIX)
    assert made["sizes"]["500"].endswith("/500.jpg")


def test_no_store_worker_or_signing_route_can_name_a_cover():
    # each of them checks a key with `validate_key` before reading, signing or deleting it
    with pytest.raises(keys.UnsafeKey):
        keys.validate_key(COVER)
    assert not keys.is_safe_key(COVER)
    for workspace in (WS, "v1", "catalog"):
        assert not keys.is_workspace_derived(COVER, workspace)
    own = keys.derived_key(WS, "stems", "1" * 64, "attempt-1", "stem.flac")
    assert keys.is_workspace_derived(own, WS) and not keys.is_workspace_derived(own, "ws-b")
    assert not keys.is_workspace_derived(keys.shared_seam_key("2" * 64), WS)
    assert not keys.is_workspace_derived(None, WS)


def test_every_prefix_a_sweep_lists_misses_the_covers():
    # an account's deletion: the workspace's own prefix in originals, derived and exports
    account = Deletion("deletion-1", WS, DeletionKind.ACCOUNT, WS, 0, 0.0, 0.0)
    swept = physical_targets(account).prefixes
    assert swept and all(prefixes == [keys.workspace_prefix(WS)] for prefixes in swept.values())
    assert not COVER.startswith(keys.workspace_prefix(WS))
    # the derived-files collector lists one workspace's prefix and refuses anything else in it
    assert derived_gc._parse(COVER, WS, keys.workspace_prefix(WS)) is None
    # the shared seam cache deletes only its own content-addressed keys
    assert not COVER.startswith("shared/")


def test_no_bucket_rule_expires_a_cover():
    assert ages("derived", "delete_objects_transition", COVER) == []
    assert all("delete_objects_transition" not in rule for rule in rules("derived"))


def test_eviction_keeps_a_cover_a_bad_row_names(sqlite_engine):
    own = keys.derived_key(WS, "stems", "1" * 64, "attempt-1", "stem.flac")
    with transaction(sqlite_engine, WS) as conn:
        conn.execute(artifacts.insert().values(
            id="bad-row", workspace_id=WS, kind="stems", input_hash="1" * 64, keys=[own, COVER],
            checksum="c" * 64, size_bytes=1_000, provenance=made_provenance("stems"),
            created_at=0.0, last_used_at=0.0))
    store = Objects()
    assert eviction.evict(sqlite_engine, WS, store, budget_bytes=0).removed == ("bad-row",)
    assert store.deleted == [own]


def test_export_expiry_keeps_a_cover_a_bad_row_names(sqlite_engine):
    with transaction(sqlite_engine) as conn:
        made = _export(conn, "ws-free", 8, charged=False)  # Free keeps an export 7 days
        (own,) = conn.execute(sa.select(artifacts.c["keys"]).where(artifacts.c.id == made)).scalar()
        conn.execute(artifacts.update().where(artifacts.c.id == made).values(keys=[own, COVER]))
    deleted: list[str] = []
    (expired,) = export_expiry.expire_exports(sqlite_engine, deleted.append, now=NOW)
    assert expired.export_id == made
    assert deleted == [own]
