"""The two retention jobs the privacy text promises (T-20261129-ef04): Lucy conversations unused
for 24 months, and the uploads of a Free account a year over its storage limit. Both ship off
and run dry while off; nothing here touches a real account or sends real mail."""

from __future__ import annotations

import time

import pytest
import sqlalchemy as sa

from selecta.authz.schema import audit_events
from selecta.billing import lapsed_originals as lapsed
from selecta.identity import accounts
from selecta.identity.tokens import Claims
from selecta.lucy import cloud_store, conversation_retention
from selecta.lucy.cloud_schema import lucy_cloud_conversations
from selecta.notify.mail import RecordingSender
from selecta.persistence import transaction
from selecta.storage.keys import original_key
from selecta.storage.schema import assets
from selecta.usage.schema import quota_state

DAY = 86_400.0


def person(engine, subject: str, verified: bool = True) -> tuple[str, str]:
    now = time.time()
    claims = Claims(subject=subject, issued_at=now, expires_at=now + 3600,
                    email=f"{subject}@example.com", email_verified=verified)
    with transaction(engine) as conn:
        principal = accounts.provision(conn, claims, age_confirmed=True)
    return principal.workspace.id, principal.user.id


# Lucy conversations -------------------------------------------------------------------------


def test_lucy_conversations_unused_for_24_months_go_only_when_switched_on(cloud_engine):
    workspace, user = person(cloud_engine, "lucy_member")
    now = time.time()
    with transaction(cloud_engine, workspace) as conn:
        old = cloud_store.create_conversation(conn, workspace, user, "Old party", None)["id"]
        fresh = cloud_store.create_conversation(conn, workspace, user, "This week", None)["id"]
        conn.execute(lucy_cloud_conversations.update()
                     .where(lucy_cloud_conversations.c.id == old)
                     .values(updated_at=now - conversation_retention.IDLE_S - DAY))

    def left() -> set[str]:
        with transaction(cloud_engine, workspace) as conn:
            return set(conn.execute(sa.select(lucy_cloud_conversations.c.id)).scalars())

    # off (as it ships): a dry run that only counts
    assert conversation_retention.expire(cloud_engine, now=now) == {
        "found": 1, "removed": 0, "dry_run": True}
    assert left() == {old, fresh}
    assert conversation_retention.expire(cloud_engine, now=now, dry_run=lambda: False) == {
        "found": 1, "removed": 1, "dry_run": False}
    assert left() == {fresh}


# Uploads of a lapsed account ----------------------------------------------------------------


@pytest.fixture
def over(cloud_engine):
    """A Free account a year over its limit with two live uploads and one already deleted."""
    workspace, _user = person(cloud_engine, "lapsed_member")
    since = time.time() - lapsed.KEEP_S
    with transaction(cloud_engine, workspace) as conn:
        for number, deleted in ((1, None), (2, None), (3, since)):
            asset_id = f"asset-{number}"
            conn.execute(assets.insert().values(
                id=asset_id, workspace_id=workspace, original_key=original_key(workspace, asset_id),
                size=100, sha256=str(number) * 64, format="wav", created_at=since - DAY,
                deleted_at=deleted))
        conn.execute(quota_state.delete().where(quota_state.c.workspace_id == workspace))
        conn.execute(quota_state.insert().values(
            workspace_id=workspace, plan_id="free", plan_version=1, limit_bytes=10,
            committed_bytes=200, reserved_bytes=0, state="over_quota_read_only",
            over_since=since, updated_at=since))
    return workspace, since


def live(engine, workspace) -> list[str]:
    with transaction(engine, workspace) as conn:
        return sorted(conn.execute(sa.select(assets.c.id).where(
            assets.c.workspace_id == workspace, assets.c.deleted_at.is_(None))).scalars())


def audited(engine, action) -> list[dict]:
    with transaction(engine) as conn:
        return [row.metadata for row in conn.execute(
            sa.select(audit_events.c.metadata).where(audit_events.c.action == action)
            .order_by(audit_events.c.created_at))]


def test_off_it_sends_and_deletes_nothing_and_counts(cloud_engine, over):
    workspace, _since = over
    sender = RecordingSender()
    run = lapsed.LapsedOriginals(cloud_engine, sender)()  # off, as it ships
    assert run.dry_run and run.would_warn == 1 and run.deleted_songs == 2
    assert sender.sent == [] and live(cloud_engine, workspace) == ["asset-1", "asset-2"]
    assert audited(cloud_engine, lapsed.WARNED) == []


def test_on_it_warns_60_30_and_7_days_ahead_then_deletes(cloud_engine, over, monkeypatch):
    workspace, since = over
    sender = RecordingSender()
    job = lapsed.LapsedOriginals(cloud_engine, sender, dry_run=lambda: False)
    clock = {"now": time.time()}
    monkeypatch.setattr(lapsed, "db_now", lambda conn: clock["now"])
    job()  # reached a year in: the first warning, and the deletion day 60 days from now
    first = clock["now"]
    assert [m.kind for m in sender.sent] == ["storage_deletion_warning"]
    assert "deleted in 60 days" in sender.sent[0].subject
    job()
    assert len(sender.sent) == 1  # each warning once
    # the audit row is the job's memory; its time stands in for when it was sent
    with transaction(cloud_engine) as conn:
        conn.execute(audit_events.update().values(created_at=first))
    clock["now"] = first + 30 * DAY
    job()
    clock["now"] = first + 53 * DAY
    job()
    assert [m.subject.split(" in ")[-1] for m in sender.sent] == ["60 days", "30 days", "7 days"]
    assert live(cloud_engine, workspace) == ["asset-1", "asset-2"]  # nothing before the day
    with transaction(cloud_engine) as conn:
        conn.execute(audit_events.update().where(
            audit_events.c.action == lapsed.WARNED).values(created_at=first + 53 * DAY))
        conn.execute(audit_events.update().where(
            audit_events.c.action == lapsed.WARNED,
            audit_events.c.metadata["days"].as_integer() == 60).values(created_at=first))
    clock["now"] = first + 60 * DAY
    run = job()
    assert run.deleted_songs == 2 and live(cloud_engine, workspace) == []
    (deleted,) = audited(cloud_engine, lapsed.DELETED)
    assert deleted["songs"] == 2 and deleted["over_since"] == int(since)


def test_no_verified_address_means_no_warning_and_no_deletion(cloud_engine):
    workspace, _user = person(cloud_engine, "unverified_member", verified=False)
    since = time.time() - 2 * lapsed.KEEP_S
    with transaction(cloud_engine, workspace) as conn:
        conn.execute(quota_state.delete().where(quota_state.c.workspace_id == workspace))
        conn.execute(quota_state.insert().values(
            workspace_id=workspace, plan_id="free", plan_version=1, limit_bytes=0,
            committed_bytes=0, reserved_bytes=0, state="over_quota_read_only",
            over_since=since, updated_at=since))
    sender = RecordingSender()
    run = lapsed.LapsedOriginals(cloud_engine, sender, dry_run=lambda: False)()
    assert sender.sent == [] and run.deleted_songs == 0 and run.warned == 0
