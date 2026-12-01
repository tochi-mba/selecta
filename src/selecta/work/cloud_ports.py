"""Cloud-backed scheduler adapters for plan eligibility, feature gates and R2 outputs."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from selecta import flags
from selecta.billing import plans, stripe_sync
from selecta.business import entitlement_gates
from selecta.flags import targeting
from selecta.flags.matching import Context
from selecta.flags.rules import RulesCache, user_preferences
from selecta.identity.schema import users, workspaces
from selecta.persistence import db_now, transaction
from selecta.storage import api as storage_api
from selecta.storage.keys import Bucket, derived_key, validate_key, workspace_of
from selecta.storage.objects import R2Error
from selecta.storage.r2 import file_sha256
from selecta.work.ports import AccountStanding, ArtifactOutput, Entitlements, OutputVerifier


class CloudJobEntitlements(Entitlements):
    """Read the plan and account deletion state at dispatch time, not when a job was queued."""

    def __init__(self, engine):
        self.engine = engine

    def standing(self, workspace_id: str) -> AccountStanding:
        with transaction(self.engine, workspace_id) as conn:
            return self.standing_in(conn, workspace_id)

    def standing_in(self, conn, workspace_id: str) -> AccountStanding:
        """The same answer read through the caller's connection. The claim path uses it: a
        second connection inside the claim's write transaction deadlocks SQLite (dev.cmd cloud
        never claimed a Cloud job), and on PostgreSQL it saves a connection per claim."""
        owner = conn.execute(
            sa.select(users.c.id, users.c.created_at, users.c.deleted_at)
            .select_from(workspaces.join(users, workspaces.c.owner_user_id == users.c.id))
            .where(workspaces.c.id == workspace_id)
        ).first()
        if owner is None:
            return AccountStanding(suspended=True)
        entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
        plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
        caps = dict(plan.concurrency) | {"speculative": 1}
        # ADR-0448: a business organisation's work runs at the open-hours weight while one
        # of its venues is open (from 30 minutes before), else at the business weight.
        business_tier = entitlement_gates.scheduler_tier(conn, workspace_id, db_now(conn))
        return AccountStanding(
            tier=business_tier or plan.id,
            suspended=owner.deleted_at is not None,
            entitlement_version=entitlement.snapshot_version,
            caps=caps,
        )


class CloudJobFlags:
    """Resolve the same build, rule and plan layers the account API reports to the user."""

    def __init__(self, engine, rules: RulesCache):
        self.engine = engine
        self.rules = rules

    def is_on(self, workspace_id: str, flag_id: str) -> bool:
        self.rules.refresh_if_stale()
        with transaction(self.engine, workspace_id) as conn:
            return self.is_on_in(conn, workspace_id, flag_id)

    def is_on_in(self, conn, workspace_id: str, flag_id: str) -> bool:
        """`is_on` through the caller's connection (see `CloudJobEntitlements.standing_in`)."""
        decided = self._inputs(conn, workspace_id)
        if decided is None:
            return False
        context, inputs = decided
        return targeting.decide(flag_id, context, **inputs).on

    def answers(self, workspace_id: str) -> dict[str, bool] | None:
        """Every flag as the workspace's owner gets it, for `flags.bound` to hold while one of
        its jobs runs; None when the workspace has no live owner."""
        self.rules.refresh_if_stale()
        with transaction(self.engine, workspace_id) as conn:
            decided = self._inputs(conn, workspace_id)
            if decided is None:
                return None
            context, inputs = decided
            return targeting.decide_all(context, **inputs).snapshot()

    def _inputs(self, conn, workspace_id: str):
        self.rules.refresh_if_stale(conn)
        owner = conn.execute(
            sa.select(users.c.id, users.c.created_at, users.c.deleted_at)
            .select_from(workspaces.join(users, workspaces.c.owner_user_id == users.c.id))
            .where(workspaces.c.id == workspace_id)
        ).first()
        if owner is None or owner.deleted_at is not None:
            return None
        now = db_now(conn)
        entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
        plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
        context = Context(
            environment="production",
            mode="cloud",
            workspace_id=workspace_id,
            user_id=owner.id,
            plan=plan.id,
            plan_version=plan.version,
            account_age_days=max(0.0, (now - owner.created_at) / 86_400),
        )
        return context, {
            "build_states": flags.effective(),
            "rules": self.rules.snapshot_for(conn),
            "entitled": plan.flags,
            "plan_gated": plans.plan_gated_flags(),
            "user_prefs": user_preferences(conn, owner.id),
            "now": now,
        }


class R2OutputVerifier(OutputVerifier):
    """Require every claimed artifact to exist under its workspace with matching metadata."""

    def verify(self, workspace_id: str, output: ArtifactOutput) -> bool:
        keys = output.keys if isinstance(output.keys, list) else [output.keys]
        if not keys or output.size_bytes is None or not output.checksum:
            return False
        client = storage_api._r2_client()
        buckets = storage_api._buckets()
        try:
            for key in keys:
                try:
                    if (
                        validate_key(key) is not Bucket.DERIVED
                        or workspace_of(key) != workspace_id
                        or f"/{output.kind}/{output.input_hash}/attempts/" not in key
                    ):
                        return False
                    head = client.head_object(buckets.derived, key)
                except (ValueError, R2Error):
                    return False
                if head.size != output.size_bytes:
                    return False
                with tempfile.TemporaryDirectory(prefix="selecta-output-check-") as temp:
                    path = Path(temp) / "artifact"
                    client.get_object(buckets.derived, key, path)
                    size, digest = file_sha256(path)
                if size != output.size_bytes or digest != output.checksum:
                    return False
            return True
        finally:
            client.close()


def staged_upload_key(engine, job: Any) -> tuple[str, int]:
    """The staged file an `upload.check` job may read, and its declared size: its own upload's,
    in its own workspace, while that upload is being checked. `ValueError` otherwise, so a job
    can never be pointed at another upload's bytes (`storage.upload_checks`)."""
    from selecta.storage.schema import upload_sessions

    ref = job.input_ref if isinstance(job.input_ref, dict) else {}
    session_id, staged = ref.get("session_id"), ref.get("staged")
    if not isinstance(session_id, str) or not isinstance(staged, str):
        raise ValueError("An upload check names its upload and staged file.")
    with transaction(engine, job.workspace_id) as conn:
        row = conn.execute(
            sa.select(upload_sessions.c.staging_key, upload_sessions.c.status,
                      upload_sessions.c.declared_size)
            .where(upload_sessions.c.id == session_id,
                   upload_sessions.c.workspace_id == job.workspace_id)
        ).first()
    if row is None or row.staging_key != staged or row.status not in ("completed", "checking"):
        raise ValueError("This upload is not waiting for its check.")
    if validate_key(staged) is not Bucket.STAGING:
        raise ValueError("An upload check reads only a staged file.")
    return staged, int(row.declared_size)


def signed_inputs(job: Any, engine: Any = None) -> list[dict[str, str]]:
    """Sign only keys declared by the job and owned by its workspace. An `upload.check` gets its
    own staged upload alone (`staged_upload_key`), which needs the database (`engine`)."""
    if getattr(job, "type", None) == "upload.check":
        if engine is None:
            raise ValueError("Signing an upload check's file needs the database.")
        key, size = staged_upload_key(engine, job)
        client = storage_api._r2_client()
        try:
            url = client.presign_get(storage_api._buckets().staging, key, 900)
        finally:
            client.close()
        return [{"key": key, "name": "staged", "url": url, "size_bytes": size}]
    input_ref = job.input_ref
    keys = input_ref.get("objects", []) if isinstance(input_ref, dict) else []
    if not isinstance(keys, list):
        raise ValueError("A worker job's object inputs must be a list.")
    client = storage_api._r2_client()
    buckets = storage_api._buckets()
    result = []
    try:
        for key in keys:
            bucket = validate_key(key)
            if bucket is Bucket.STAGING or workspace_of(key) != job.workspace_id:
                raise ValueError("A worker input key is outside this workspace.")
            result.append(
                {
                    "key": key,
                    "url": client.presign_get(buckets.name(bucket), key, 900),
                }
            )
    finally:
        client.close()
    return result


def output_prefix(job: Any, attempt_id: str) -> str | None:
    """Build the attempt's output namespace from a server-declared content hash and kind."""
    from selecta.storage.keys import derived_prefix

    output = job.input_ref.get("output") if isinstance(job.input_ref, dict) else None
    if not isinstance(output, dict):
        return None
    kind, input_hash = output.get("kind"), output.get("input_hash")
    try:
        prefix = derived_prefix(job.workspace_id, kind, input_hash)
    except (TypeError, ValueError):
        raise ValueError("A worker job has an invalid declared output namespace.") from None
    return f"{prefix}attempts/{attempt_id}/"


def signed_outputs(store, attempt, names: list[str]) -> list[dict[str, str]]:
    """Give this live attempt short-lived PUT links under only its declared artifact namespace."""
    job = store.job(attempt.job_id)
    ref = job.input_ref if job and isinstance(job.input_ref, dict) else None
    output = ref.get("output") if isinstance(ref, dict) else None
    outputs_map = ref.get("outputs") if isinstance(ref, dict) else None
    if not isinstance(output, dict) and not isinstance(outputs_map, dict):
        raise ValueError("This job has no declared artifact output namespace.")
    if len(set(names)) != len(names):
        raise ValueError("Output file names must be unique.")
    keys = []
    for name in names:
        target = (
            outputs_map.get(name)
            if isinstance(outputs_map, dict) and isinstance(outputs_map.get(name), dict)
            else output
        )
        if not isinstance(target, dict):
            raise ValueError("This job has no declared artifact output namespace.")
        keys.append(
            derived_key(
                job.workspace_id,
                target.get("kind"),
                target.get("input_hash"),
                attempt.id,
                name,
            )
        )
    client = storage_api._r2_client()
    buckets = storage_api._buckets()
    try:
        return [
            {"key": key, "url": client.presign_put(buckets.derived, key, 900)} for key in keys
        ]
    finally:
        client.close()


__all__ = [
    "CloudJobEntitlements",
    "CloudJobFlags",
    "R2OutputVerifier",
    "output_prefix",
    "signed_inputs",
    "staged_upload_key",
    "signed_outputs",
]
