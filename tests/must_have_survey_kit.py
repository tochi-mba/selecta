"""Shared setup for the must-have survey tests. This module holds no tests.

- `listened(engine, workspace_id)`: the workspace has had transitions made on several days, as
  the engine store keeps them (`seam_history`), so its owner has "really used" SelectaDJ.
- `answered(engine, workspace_id, user_id, ...)`: a kept answer, written the way the route does.
- `row_of(engine, user_id)`: that person's survey row, or None.
"""

from __future__ import annotations

import datetime as dt
import hashlib

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta.engine_store.schema import seam_history
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id, transaction
from selecta.survey import must_have
from selecta.survey.schema import must_have_survey

BASE = "/api/account/survey"
TALLY = "/api/admin/survey/must-have"
DAY = 86_400.0


def _song(conn, workspace_id: str, now: float) -> int:
    return int(conn.execute(local_songs.insert().values(
        workspace_id=workspace_id, content_sha256=hashlib.sha256(new_id().encode()).hexdigest(),
        title="Lanterns Over the Water", artist="Night Harbour", created_at=now, updated_at=now,
    )).inserted_primary_key[0])


def listened(engine: Engine, workspace_id: str, *, days: tuple[float, ...] = (20, 12, 3),
             each: int = 4, status: str = "ready") -> None:
    """`each` transitions finished on each of `days` (days ago), every one a different pair."""
    with transaction(engine, workspace_id) as conn:
        now = db_now(conn)
        a, b = _song(conn, workspace_id, now), _song(conn, workspace_id, now)
        for ago in days:
            at = dt.datetime.fromtimestamp(now - ago * DAY, dt.UTC).strftime("%Y-%m-%d %H:%M:%S")
            for _ in range(each):
                key = new_id().replace("-", "")[:20]
                conn.execute(seam_history.insert().values(
                    workspace_id=workspace_id, key=key, song_a=a, song_b=b, status=status,
                    record="{}", record_hash=hashlib.sha256(key.encode()).hexdigest(),
                    recorded_at=at,
                ))


def answered(engine: Engine, workspace_id: str, user_id: str, *,
             feeling: str = "very_disappointed", plan: str = "free", ago: float = 0.0,
             who_benefits: str | None = None, main_benefit: str | None = None,
             improve: str | None = None) -> None:
    """One member's answers, kept `ago` seconds in the past."""
    with transaction(engine, workspace_id) as conn:
        kept = must_have.answer(
            conn, workspace_id=workspace_id, user_id=user_id, plan_id=plan, feeling=feeling,
            who_benefits=who_benefits, main_benefit=main_benefit, improve=improve,
            now=db_now(conn) - ago,
        )
        assert kept, "this person had already answered"


def row_of(engine: Engine, user_id: str) -> dict | None:
    with transaction(engine) as conn:
        found = conn.execute(
            sa.select(must_have_survey).where(must_have_survey.c.user_id == user_id)
        ).mappings().first()
    return dict(found) if found is not None else None
