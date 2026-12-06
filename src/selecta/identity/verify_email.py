"""Sending the verification email again (flag `cloud.verify_email_resend`, T-20261125-5557).

A person signed in with an email that isn't verified yet meets the verify-email gate
(web/src/cloud/Gate.tsx `VerifyEmail`). It offers Resend email, which asks WorkOS to send the
message again (`POST /user_management/users/{id}/email_verification/send`).

Each address may be sent one email a minute and five an hour. The limit is kept in the database
(`rate_buckets`, as `usage/rate_limit.py` keeps outside services' limits), so every API process
agrees and a restart forgets nothing; per-process buckets (`ratelimit.py`) would let a caller
send as many emails as there are processes. Two buckets per person: `verify_gap` (one token,
refilled after 60 s) and `verify_hour` (five, refilled over the hour). A send takes one from
each, and only when both have one; the answer is the real seconds until both have one again,
which the gate shows as a ring emptying over exactly that wait.

The rows are named by a hash of the WorkOS user id, never the id itself, and a row untouched for
an hour is full again, so it is deleted the next time anyone sends: nothing about a person stays
here longer than that.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta.persistence import db_now, transaction
from selecta.usage.schema import insert_ignore, rate_buckets

FLAG = "cloud.verify_email_resend"
GAP_S = 60.0
PER_HOUR = 5
FORGET_AFTER_S = 3600.0
PREFIX = "verify_"


@dataclass(frozen=True)
class _Bucket:
    kind: str
    rate_per_s: float
    burst: float


BUCKETS = (_Bucket("gap", 1.0 / GAP_S, 1.0), _Bucket("hour", PER_HOUR / 3600.0, float(PER_HOUR)))


def _name(bucket: _Bucket, subject: str) -> str:
    return f"{PREFIX}{bucket.kind}:{hashlib.sha256(subject.encode()).hexdigest()[:32]}"


def _wait(tokens: float, bucket: _Bucket) -> float:
    return 0.0 if tokens >= 1.0 else (1.0 - tokens) / bucket.rate_per_s


def whole_seconds(wait: float) -> int:
    """A wait as the whole seconds a person is told, never 0 for a real wait."""
    return max(1, math.ceil(wait - 1e-9)) if wait > 0 else 0


def take(engine: Engine, subject: str) -> tuple[bool, float]:
    """Take a send for `subject`. Returns (allowed, seconds): when allowed, the seconds until the
    next send would be; when not, the seconds until this one would have been. Nothing is taken
    from either bucket unless both have a token."""
    with transaction(engine) as conn:
        now = db_now(conn)
        conn.execute(
            rate_buckets.delete().where(
                rate_buckets.c.name.like(f"{PREFIX}%"),
                rate_buckets.c.updated_at < now - FORGET_AFTER_S,
            )
        )
        levels: list[tuple[_Bucket, str, float]] = []
        for bucket in BUCKETS:
            name = _name(bucket, subject)
            insert_ignore(
                conn, rate_buckets, {"name": name, "tokens": bucket.burst, "updated_at": now},
                ("name",),
            )
            row = conn.execute(
                sa.select(rate_buckets).where(rate_buckets.c.name == name).with_for_update()
            ).one()
            elapsed = max(0.0, now - float(row.updated_at))
            tokens = min(bucket.burst, float(row.tokens) + elapsed * bucket.rate_per_s)
            levels.append((bucket, name, tokens))
        waiting = max(_wait(tokens, bucket) for bucket, _, tokens in levels)
        if waiting > 0:
            return False, waiting
        for _bucket, name, tokens in levels:
            conn.execute(
                rate_buckets.update().where(rate_buckets.c.name == name)
                .values(tokens=tokens - 1.0, updated_at=now)
            )
        return True, max(_wait(tokens - 1.0, bucket) for bucket, _, tokens in levels)


def give_back(engine: Engine, subject: str) -> None:
    """Return the send taken for an email that could not be sent, so the person may try again."""
    with transaction(engine) as conn:
        for bucket in BUCKETS:
            name = _name(bucket, subject)
            row = conn.execute(
                sa.select(rate_buckets).where(rate_buckets.c.name == name).with_for_update()
            ).first()
            if row is not None:
                conn.execute(
                    rate_buckets.update().where(rate_buckets.c.name == name)
                    .values(tokens=min(bucket.burst, float(row.tokens) + 1.0))
                )


__all__ = ["FLAG", "GAP_S", "PER_HOUR", "give_back", "take", "whole_seconds"]
