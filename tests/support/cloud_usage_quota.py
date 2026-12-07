"""Helpers that test_cloud_usage_quota.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from selecta.billing.plans import plan_for
from selecta.persistence import transaction
from selecta.usage import quota

FREE = plan_for("free")


WS = "ws-quota"


def run(engine, action, *args, workspace=WS, **kwargs):
    with transaction(engine, workspace) as conn:
        return action(conn, *args, **kwargs)


def reserve(engine, size, session="upload-1", workspace=WS, **kwargs) -> quota.Reservation:
    return run(engine, quota.reserve, workspace, size, session, workspace=workspace, **kwargs)


def usage(engine, workspace=WS) -> quota.Usage:
    return run(engine, quota.usage, workspace, workspace=workspace)


def set_plan(engine, plan, workspace=WS, **kwargs) -> quota.Usage:
    return run(engine, quota.set_limit, workspace, plan, workspace=workspace, **kwargs)


def commit(engine, reservation, workspace=WS) -> quota.Reservation:
    return run(engine, quota.commit, reservation.id, workspace=workspace)
