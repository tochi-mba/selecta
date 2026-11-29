"""The Overview's waiting-jobs count must survive a queue that has jobs in it.

On staging the maintenance service crashed in `read_models.refresh` with "too many values to
unpack" as soon as a job was queued: the "queued" condition was passed as a third column, so
rows were grouped by pool, lane and a true/false value, and every key had three parts.
"""

from __future__ import annotations

import inspect

import sqlalchemy as sa

from selecta.admin import read_models


def test_a_condition_filters_rows_and_is_never_a_group():
    engine = sa.create_engine("sqlite://")
    meta = sa.MetaData()
    work = sa.Table(
        "work", meta,
        sa.Column("pool", sa.String), sa.Column("lane", sa.String), sa.Column("state", sa.String),
    )
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(work.insert(), [
            {"pool": "cpu-heavy", "lane": "standard", "state": "queued"},
            {"pool": "cpu-heavy", "lane": "standard", "state": "queued"},
            {"pool": "cpu-heavy", "lane": "standard", "state": "done"},
            {"pool": "cpu-light", "lane": "interactive", "state": "queued"},
        ])
        counted = dict(read_models._grouped(
            conn, work.c.pool, work.c.lane, condition=work.c.state == "queued"))
    assert counted == {("cpu-heavy", "standard"): 2, ("cpu-light", "interactive"): 1}


def test_refresh_passes_every_condition_by_keyword():
    source = inspect.getsource(read_models.refresh)
    calls = source.count("_grouped(")
    assert calls >= 2
    assert source.count("condition=") >= calls
