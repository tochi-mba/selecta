"""Authoritative workspace music storage mode and durable migration state machine.

One active storage mode per workspace:
- ``device`` ("On this device"): audio stays on the user's devices; all hosted upload and
  hosted processing write routes are fenced; queued/running hosted worker jobs are drained/stopped;
  authorized reads/downloads/exports/deletes of existing cloud originals stay open for recovery.
- ``cloud`` ("Cloud storage"): uploads and hosted processing are enabled when the workspace holds
  the ``cloud.hosted_media`` grant and applicable legal attestations.

A ``NULL`` value in ``workspaces.music_storage_mode`` preserves grandfathered accounts by deriving
``cloud`` when ``cloud.hosted_media`` is granted and ``device`` otherwise. Temporary upload
outages, quota limits, kill switches, or expiring staff previews never mutate the persisted mode.

Only a switch to ``device`` starts a migration: one item for every song with a cloud original,
each verified as a device saves or finds its copy (RestoreCloudLibrary reports them). A switch to
``cloud`` starts none: songs on the member's devices stay there until they are uploaded, and
nothing uploads them by itself, so a count of them would never move (T-20261129-39ab).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.identity.schema import workspaces
from selecta.identity.storage_mode_schema import (
    ITEM_STATES,
    workspace_storage_migration_items,
    workspace_storage_migrations,
)
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id
from selecta.storage.schema import upload_sessions
from selecta.work import flag_gates, outbox
from selecta.work.model import Job, JobState
from selecta.work.schema import jobs

DEVICE = "device"
CLOUD = "cloud"
MODES = (DEVICE, CLOUD)

# Every write/processing flag family that must refuse requests while workspace mode is `device`.
HOSTED_WRITE_FLAGS = frozenset({
    "cloud.uploads",
    "cloud.hosted_render",
    "cloud.studio_seams",
    "storage.upload_identity",
    "cloud.move_to_cloud",
})
HOSTED_JOB_TYPES = ("analyse.song", "seam.render", "export.render")
TOPIC = "workspace.storage_mode_changed"


class StorageModeError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def stored_state(conn: Connection, workspace_id: str) -> tuple[str | None, int]:
    row = conn.execute(
        sa.select(
            workspaces.c.music_storage_mode,
            workspaces.c.music_storage_revision,
        ).where(workspaces.c.id == workspace_id)
    ).mappings().first()
    if row is None:
        return None, 1
    mode = row["music_storage_mode"]
    rev = int(row["music_storage_revision"] or 1)
    return (str(mode) if mode in MODES else None), rev


def effective_mode(
    conn: Connection, workspace_id: str, *, hosted_media_granted: bool
) -> tuple[str, int, str | None]:
    """Return ``(effective_mode, mode_revision, explicit_stored_mode)``."""
    stored, revision = stored_state(conn, workspace_id)
    if stored == DEVICE:
        return DEVICE, revision, stored
    if stored == CLOUD:
        return CLOUD, revision, stored
    return (CLOUD if hosted_media_granted else DEVICE), revision, None


def is_device_fenced(conn: Connection, workspace_id: str) -> bool:
    """True when the workspace is explicitly pinned to ``device`` mode."""
    stored, _rev = stored_state(conn, workspace_id)
    return stored == DEVICE


def write_fence_error(
    conn: Connection,
    workspace_id: str,
    *,
    method: str,
    flag_id: str | None,
    rev_header: str | None,
) -> tuple[str, str] | None:
    """Return ``(code, message)`` if a hosted write must be refused with 409, else None."""
    if method not in {"POST", "PUT", "PATCH"} or flag_id not in HOSTED_WRITE_FLAGS:
        return None
    stored, live_rev = stored_state(conn, workspace_id)
    if stored == DEVICE:
        return (
            "device_storage_mode",
            "Music storage is set to On this device, so uploading and work on songs in your "
            "cloud library are off. Change it in Account, under Music storage.",
        )
    if rev_header and (not rev_header.isdigit() or int(rev_header) != live_rev):
        return (
            "mode_revision_stale",
            "Music storage was changed on another device. Reload this page to carry on.",
        )
    return None


def migration_summary(
    conn: Connection, workspace_id: str, mode_revision: int
) -> dict[str, Any] | None:
    mig = conn.execute(
        sa.select(workspace_storage_migrations).where(
            workspace_storage_migrations.c.workspace_id == workspace_id,
            workspace_storage_migrations.c.mode_revision == mode_revision,
        )
    ).mappings().first()
    if mig is None:
        return None
    counts_rows = conn.execute(
        sa.select(
            workspace_storage_migration_items.c.state,
            sa.func.count(),
        )
        .where(
            workspace_storage_migration_items.c.workspace_id == workspace_id,
            workspace_storage_migration_items.c.mode_revision == mode_revision,
        )
        .group_by(workspace_storage_migration_items.c.state)
    ).all()
    by_state = {str(st): int(cnt) for st, cnt in counts_rows}
    total = sum(by_state.values())
    return {
        "id": mig["id"],
        "mode_revision": int(mig["mode_revision"]),
        "target_mode": mig["target_mode"],
        "status": mig["status"],
        "total": total,
        "verified": by_state.get("verified", 0),
        "pending": by_state.get("pending", 0) + by_state.get("leased", 0),
        "in_progress": by_state.get("uploading", 0) + by_state.get("downloading", 0),
        "waiting_device": by_state.get("waiting_device", 0),
        "failed": by_state.get("failed", 0),
        "created_at": mig["created_at"],
        "updated_at": mig["updated_at"],
        "completed_at": mig["completed_at"],
    }


def describe(
    conn: Connection, workspace_id: str, *, hosted_media_granted: bool
) -> dict[str, Any]:
    mode, revision, explicit = effective_mode(
        conn, workspace_id, hosted_media_granted=hosted_media_granted
    )
    migration = migration_summary(conn, workspace_id, revision)
    # a switch to Cloud storage made before 2026-12-06 kept a migration that nothing carries out
    if migration is not None and migration["target_mode"] == CLOUD:
        migration = None
    return {
        "mode": mode,
        "explicit_mode": explicit,
        "revision": revision,
        "can_use_cloud": hosted_media_granted,
        "cloud_active": mode == CLOUD and hosted_media_granted,
        "migration": migration,
    }


def fence_device_mode(conn: Connection, workspace_id: str, now: float) -> dict[str, int]:
    """Stop all open uploads and hosted worker jobs when a workspace enters ``device`` mode.

    Existing cloud originals are NEVER deleted here; authorized reads/exports/deletes stay open.
    """
    aborted_uploads = (
        conn.execute(
            sa.update(upload_sessions)
            .where(
                upload_sessions.c.workspace_id == workspace_id,
                upload_sessions.c.status.in_(("planned", "uploading", "completing")),
            )
            .values(status="aborted", updated_at=now, error="switched_to_device_mode")
        ).rowcount
        or 0
    )
    # Park/cancel queued & stop claimed/running hosted jobs so stale workers never continue.
    fencable_states = (
        JobState.QUEUED.value,
        JobState.WAITING_DEPS.value,
        JobState.RETRY_SCHEDULED.value,
        JobState.LEASED.value,
        JobState.RUNNING.value,
        JobState.VALIDATING.value,
    )
    job_rows = conn.execute(
        sa.select(jobs).where(
            jobs.c.workspace_id == workspace_id,
            jobs.c.type.in_(HOSTED_JOB_TYPES),
            jobs.c.state.in_(fencable_states),
        )
    ).mappings().all()
    fenced_jobs = 0
    for row in job_rows:
        job = Job.from_row(row)
        if job.state in (JobState.QUEUED, JobState.WAITING_DEPS, JobState.RETRY_SCHEDULED):
            flag_gates.park(conn, job, now)
            fenced_jobs += 1
        elif job.state in (JobState.LEASED, JobState.RUNNING, JobState.VALIDATING):
            if flag_gates.stop_running(conn, job.id, now):
                fenced_jobs += 1
    return {"aborted_uploads": int(aborted_uploads), "fenced_jobs": fenced_jobs}


def _inventory_items(
    conn: Connection,
    workspace_id: str,
    mode_revision: int,
    now: float,
) -> int:
    """One item for every song of a switch to ``device``: pending where a cloud original is to be
    saved or found on a device, verified where the song never went to the cloud. A song's cloud
    original is its copy as the rest of the account finds it (`store.cloud_copies`): an upload of
    its own file or of one of its other known files, never a venue's (T-20261129-744e)."""
    from selecta.local_media import store

    song_rows = conn.execute(
        sa.select(
            local_songs.c.id,
            local_songs.c.content_sha256,
            local_songs.c.audio_id,
        ).where(
            local_songs.c.workspace_id == workspace_id,
            local_songs.c.deleted_at.is_(None),
        )
    ).all()
    copies = store.cloud_copies(conn, workspace_id, [int(row.id) for row in song_rows])
    created = 0
    for row in song_rows:
        sha = str(row.content_sha256).lower()
        copy = copies.get(int(row.id))
        asset_id = str(copy["asset_id"]) if copy is not None else None
        # songs without a cloud original don't need restoring from cloud
        state = "pending" if asset_id is not None else "verified"
        conn.execute(
            sa.insert(workspace_storage_migration_items).values(
                id=new_id(),
                workspace_id=workspace_id,
                mode_revision=mode_revision,
                song_id=int(row.id),
                source_sha256=sha,
                audio_id=row.audio_id,
                state=state,
                asset_id=asset_id,
                updated_at=now,
            )
        )
        created += 1
    return created


def switch_mode(
    conn: Connection,
    workspace_id: str,
    *,
    target_mode: str,
    actor_user_id: str | None,
    workspace_kind: str,
    workspace_role: str,
    hosted_media_granted: bool,
    admin_initiated: bool = False,
    approval_kind: str = "user_switch",
    expected_revision: int | None = None,
) -> dict[str, Any]:
    """Switch the workspace's active music storage mode atomically and durably."""
    if target_mode not in MODES:
        raise StorageModeError("invalid_mode", "Storage mode must be 'device' or 'cloud'.", 422)
    if not admin_initiated:
        allowed_roles = {"owner", "business_member"} if workspace_kind == "business" else {"owner"}
        if workspace_role not in allowed_roles:
            raise StorageModeError(
                "forbidden",
                "Only the workspace's owner or an organisation admin can change where its "
                "music is kept.",
                403,
            )
    if target_mode == CLOUD and not hosted_media_granted:
        raise StorageModeError(
            "cloud_storage_unavailable",
            "Cloud storage isn't on for this account.",
            403,
        )
    current_mode, current_rev, _explicit = effective_mode(
        conn, workspace_id, hosted_media_granted=hosted_media_granted
    )
    if expected_revision is not None and expected_revision != current_rev:
        raise StorageModeError(
            "mode_revision_stale",
            "Music storage was changed on another device. Reload this page to see it as it "
            "is now.",
            409,
        )
    now = float(db_now(conn))
    next_rev = current_rev + 1
    # Supersede any previous active migration.
    conn.execute(
        sa.update(workspace_storage_migrations)
        .where(
            workspace_storage_migrations.c.workspace_id == workspace_id,
            workspace_storage_migrations.c.status == "active",
        )
        .values(status="superseded", updated_at=now)
    )
    conn.execute(
        sa.update(workspaces)
        .where(workspaces.c.id == workspace_id)
        .values(
            music_storage_mode=target_mode,
            music_storage_revision=next_rev,
            music_storage_updated_at=now,
            music_storage_updated_by=actor_user_id,
        )
    )
    fenced = {"aborted_uploads": 0, "fenced_jobs": 0}
    if target_mode == DEVICE:
        fenced = fence_device_mode(conn, workspace_id, now)
        _start_restore(conn, workspace_id, next_rev, actor_user_id, approval_kind, now)
    # a switch to Cloud storage starts no transfer (module docstring, T-20261129-39ab)
    outbox.emit(
        conn,
        TOPIC,
        workspace_id,
        {
            "mode": target_mode,
            "previous_mode": current_mode,
            "revision": next_rev,
        },
        now=now,
    )
    return {
        **describe(conn, workspace_id, hosted_media_granted=hosted_media_granted),
        "fenced": fenced,
    }


def _start_restore(
    conn: Connection,
    workspace_id: str,
    next_rev: int,
    actor_user_id: str | None,
    approval_kind: str,
    now: float,
) -> None:
    """The migration of a switch to ``device``, complete at once when nothing is to be saved."""
    mig_id = new_id()
    conn.execute(
        sa.insert(workspace_storage_migrations).values(
            id=mig_id,
            workspace_id=workspace_id,
            mode_revision=next_rev,
            target_mode=DEVICE,
            status="active",
            requested_by=actor_user_id,
            approval_kind=approval_kind,
            created_at=now,
            updated_at=now,
        )
    )
    total = _inventory_items(conn, workspace_id, next_rev, now)
    # Mark completed immediately if every item is already verified (rapid switch-back or empty).
    pending_left = int(
        conn.execute(
            sa.select(sa.func.count())
            .select_from(workspace_storage_migration_items)
            .where(
                workspace_storage_migration_items.c.workspace_id == workspace_id,
                workspace_storage_migration_items.c.mode_revision == next_rev,
                workspace_storage_migration_items.c.state != "verified",
            )
        ).scalar_one()
    )
    if total == 0 or pending_left == 0:
        conn.execute(
            sa.update(workspace_storage_migrations)
            .where(workspace_storage_migrations.c.id == mig_id)
            .values(status="completed", completed_at=now, updated_at=now)
        )


def lease_items(
    conn: Connection,
    workspace_id: str,
    *,
    mode_revision: int,
    device_id: str,
    song_ids: list[int] | None = None,
    limit: int = 25,
    lease_ttl_s: float = 300.0,
) -> list[dict[str, Any]]:
    """Claim pending or expired migration items for one device (multi-device handoff). A device
    claims again at once the items it holds itself, so a run it stopped part way carries on
    without waiting for its own leases to run out; another device waits for them."""
    _stored, current_rev = stored_state(conn, workspace_id)
    if mode_revision != current_rev:
        raise StorageModeError("mode_revision_stale", "This transfer was superseded.", 409)
    now = float(db_now(conn))
    claimable = sa.or_(
        workspace_storage_migration_items.c.state == "pending",
        sa.and_(
            workspace_storage_migration_items.c.state.in_(("leased", "uploading", "downloading")),
            sa.or_(
                workspace_storage_migration_items.c.lease_expires_at < now,
                workspace_storage_migration_items.c.owner_device_id == device_id,
            ),
        ),
    )
    query = (
        sa.select(workspace_storage_migration_items)
        .where(
            workspace_storage_migration_items.c.workspace_id == workspace_id,
            workspace_storage_migration_items.c.mode_revision == mode_revision,
            claimable,
        )
        .order_by(workspace_storage_migration_items.c.song_id)
        .limit(max(1, min(limit, 100)))
    )
    if song_ids is not None:
        query = query.where(workspace_storage_migration_items.c.song_id.in_(song_ids))
    rows = conn.execute(query).mappings().all()
    leased: list[dict[str, Any]] = []
    expires = now + lease_ttl_s
    for row in rows:
        conn.execute(
            sa.update(workspace_storage_migration_items)
            .where(workspace_storage_migration_items.c.id == row["id"])
            .values(
                state="leased",
                owner_device_id=device_id,
                lease_expires_at=expires,
                updated_at=now,
            )
        )
        leased.append({
            "song_id": int(row["song_id"]),
            "source_sha256": row["source_sha256"],
            "audio_id": row["audio_id"],
            "asset_id": row["asset_id"],
            "lease_expires_at": expires,
        })
    return leased


def report_item(
    conn: Connection,
    workspace_id: str,
    *,
    mode_revision: int,
    song_id: int,
    state: str,
    device_id: str | None = None,
    asset_id: str | None = None,
    error_code: str | None = None,
) -> dict[str, Any]:
    """Update one migration item's verified or failed state and complete the migration when done."""
    if state not in ITEM_STATES:
        raise StorageModeError("invalid_item_state", f"Unknown item state {state!r}.", 422)
    _stored, current_rev = stored_state(conn, workspace_id)
    if mode_revision != current_rev:
        raise StorageModeError("mode_revision_stale", "This transfer was superseded.", 409)
    now = float(db_now(conn))
    values: dict[str, Any] = {
        "state": state,
        "error_code": error_code,
        "updated_at": now,
    }
    if device_id is not None:
        values["owner_device_id"] = device_id
    if asset_id is not None:
        values["asset_id"] = asset_id
    if state in ("verified", "failed", "waiting_device"):
        values["lease_expires_at"] = None
    updated = (
        conn.execute(
            sa.update(workspace_storage_migration_items)
            .where(
                workspace_storage_migration_items.c.workspace_id == workspace_id,
                workspace_storage_migration_items.c.mode_revision == mode_revision,
                workspace_storage_migration_items.c.song_id == song_id,
            )
            .values(**values)
        ).rowcount
        or 0
    )
    if updated == 0:
        raise StorageModeError("item_not_found", "No such migration item.", 404)
    remaining = int(
        conn.execute(
            sa.select(sa.func.count())
            .select_from(workspace_storage_migration_items)
            .where(
                workspace_storage_migration_items.c.workspace_id == workspace_id,
                workspace_storage_migration_items.c.mode_revision == mode_revision,
                workspace_storage_migration_items.c.state != "verified",
            )
        ).scalar_one()
    )
    if remaining == 0:
        conn.execute(
            sa.update(workspace_storage_migrations)
            .where(
                workspace_storage_migrations.c.workspace_id == workspace_id,
                workspace_storage_migrations.c.mode_revision == mode_revision,
                workspace_storage_migrations.c.status == "active",
            )
            .values(status="completed", completed_at=now, updated_at=now)
        )
    return migration_summary(conn, workspace_id, mode_revision) or {}


__all__ = [
    "CLOUD",
    "DEVICE",
    "HOSTED_WRITE_FLAGS",
    "MODES",
    "TOPIC",
    "StorageModeError",
    "describe",
    "effective_mode",
    "fence_device_mode",
    "is_device_fenced",
    "lease_items",
    "migration_summary",
    "report_item",
    "stored_state",
    "switch_mode",
]
