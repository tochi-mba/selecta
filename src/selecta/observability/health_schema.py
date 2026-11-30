"""The tables behind the staff console's Service health page (`admin.service_health`).

- `service_processes`: one row per Cloud API process, written by the process itself when it
  starts (`started_at`), refreshed by its flush every minute (`last_seen_at`, `gauges`: memory and
  upload checks at that moment) and stamped `stopped_at` when it stops cleanly. A process that
  stopped being seen without `stopped_at` ended without a clean stop: killed for memory, or
  crashed. Platform data: no workspace, no person.
- `service_health_buckets`: what one process measured over one minute (`span` 60) or one hour
  (`span` 3600), as a small JSON document: request counts and latency histograms per route group,
  slow routes, memory, and the upload check queue. Written by the process's flush, never once per
  request (`observability.service_health`). Platform data: route templates only, never a URL with
  ids, never a person.
- `connection_episodes`: what members' browsers reported when SelectaDJ's service stopped
  answering them or they lost their network (`cloud.connection_reports`): the kind, how long it
  lasted, whether the page closed before it ended. Tenant data: the workspace the report came from
  and nothing else, no URL, no device, no person; the migration gives it the forced workspace
  policy, account deletion removes it with every other workspace row, and the leader's watch
  task drops rows older than `KEEP_EPISODES_S`.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from selecta.persistence import Epoch, Id, metadata

JSONColumn = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

EPISODE_KINDS = ("unreachable", "offline")
EPISODE_ENDS = ("back", "open")
SPANS = (60, 3600)
KEEP_BUCKETS_S = 8 * 86_400
KEEP_PROCESSES_S = 30 * 86_400
KEEP_EPISODES_S = 30 * 86_400


def _one_of(column: str, values: tuple) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


service_processes = sa.Table(
    "service_processes",
    metadata,
    sa.Column("process_id", sa.String(64), primary_key=True),
    sa.Column("service", sa.String(16), nullable=False),
    # The instance it ran on (Render's instance id, or the host name): infrastructure, not a person.
    sa.Column("host", sa.String(128), nullable=False),
    sa.Column("started_at", Epoch, nullable=False),
    sa.Column("last_seen_at", Epoch, nullable=False),
    sa.Column("stopped_at", Epoch, nullable=True),
    sa.Column("memory_limit_bytes", sa.BigInteger, nullable=True),
    sa.Column("gauges", JSONColumn, nullable=True),
    sa.Index("ix_service_processes_started_at", "started_at"),
    sa.Index("ix_service_processes_last_seen_at", "last_seen_at"),
)

service_health_buckets = sa.Table(
    "service_health_buckets",
    metadata,
    sa.Column("process_id", sa.String(64), primary_key=True),
    sa.Column("span", sa.Integer, primary_key=True),
    sa.Column("start", Epoch, primary_key=True),
    sa.Column("data", JSONColumn, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("span", SPANS), name="span"),
    sa.Index("ix_service_health_buckets_span_start", "span", "start"),
)

connection_episodes = sa.Table(
    "connection_episodes",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("lasted_ms", sa.BigInteger, nullable=False),
    sa.Column("ended", sa.String(8), nullable=False),
    # When the episode ended (or the page closed), by the server's clock.
    sa.Column("ended_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("kind", EPISODE_KINDS), name="kind"),
    sa.CheckConstraint(_one_of("ended", EPISODE_ENDS), name="ended"),
    sa.CheckConstraint("lasted_ms >= 0", name="lasted_ms"),
    sa.Index("ix_connection_episodes_ended_at", "ended_at"),
    sa.Index("ix_connection_episodes_workspace_id", "workspace_id"),
)

PLATFORM_TABLES = (service_processes, service_health_buckets)
TENANT_TABLES = (connection_episodes,)
ALL_TABLES = PLATFORM_TABLES + TENANT_TABLES

__all__ = [
    "ALL_TABLES",
    "EPISODE_ENDS",
    "EPISODE_KINDS",
    "KEEP_BUCKETS_S",
    "KEEP_EPISODES_S",
    "KEEP_PROCESSES_S",
    "PLATFORM_TABLES",
    "SPANS",
    "TENANT_TABLES",
    "connection_episodes",
    "service_health_buckets",
    "service_processes",
]
