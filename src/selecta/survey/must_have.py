"""The must-have survey: who is asked, when, and what is kept (flag `account.must_have_survey`).

The method is Sean Ellis's question as Superhuman used it (docs/research/worth-paying-for.md,
section 4.6): "How would you feel if you could no longer use SelectaDJ?", with 40% or more
answering "Very disappointed" as the bar, then three questions in the member's own words.

**Who is asked.** Only a member who has really used SelectaDJ, measured from what the account
already keeps: the transitions made for their listening (`seam_history`, one row each time a
device or the cloud studio finished a transition for this workspace). They qualify once at least
`MIN_BLENDS` different transitions were made, on at least `MIN_DAYS` different days, the first and
the last at least a week apart. A transition that was replayed from a device's own cache is not
counted again, so the measure can only undercount. The usage is a workspace's, so only the owner
of a personal workspace is asked: there the usage is theirs.

**When.** Never while the account's music is playing on any device, and never while a room is
open (`busy`). The page adds what only it can know: the tab is visible, nobody is typing, no
dialog is open and the page is a quiet one.

**How often.** Once. "Not now" asks again after `REASK_AFTER_S`, and a second "Not now" ends it:
`MAX_DISMISSALS`. Two presses within one asking (two tabs, a retry) count once.

**Keeping.** Answers stay with the account until it is deleted, or for `RETENTION_S` after they
were given, whichever comes first (`expire`, run daily by `selecta maintain`). Deleting the
account removes them with the workspace's rows; `forget_member` removes a person's rows in any
workspace they do not own. They are in the data export (`export_row`). The tally never counts an
account that is being deleted.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.engine_store.schema import seam_history
from selecta.identity.schema import users
from selecta.playback.schema import playback_sessions
from selecta.rooms.schema import LIVE_ROOM_STATUSES, rooms
from selecta.survey.schema import FEELINGS, MAX_TEXT, must_have_survey

FLAG = "account.must_have_survey"
SURVEY = "must_have"
DAY_S = 86_400.0
# Superhuman's bar: 40% or more "Very disappointed" among the members still using it.
BAR = 0.40
# Under this many answers the share is a direction, not a result (the method's rule of thumb).
MIN_SAMPLE = 40
MIN_BLENDS = 8
MIN_DAYS = 3
MIN_SPAN_S = 7 * DAY_S
MAX_DISMISSALS = 2
REASK_AFTER_S = 14 * DAY_S
RETENTION_S = 730 * DAY_S
# The feelings that mean the member still uses SelectaDJ: the share is measured among them.
STILL_USING = FEELINGS[:3]
VERY = FEELINGS[0]
TEXT_FIELDS = ("who_benefits", "main_benefit", "improve")
PAGE_CAP = 50

# Where a member stands, as `standing` answers.
DUE = "due"
ANSWERED = "answered"
CLOSED = "closed"
LATER = "later"
NOT_YET = "not_yet"
BUSY = "busy"


@dataclass(frozen=True)
class Usage:
    """What the workspace's transitions say about use: how many, on how many days, how far
    apart the first and the last were made."""

    blends: int
    days: int
    span_s: float

    @property
    def enough(self) -> bool:
        return self.blends >= MIN_BLENDS and self.days >= MIN_DAYS and self.span_s >= MIN_SPAN_S


def _epoch(text: Any) -> float | None:
    """`seam_history.recorded_at` ("2026-11-29 10:15:00", UTC) as epoch seconds."""
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.timestamp()


def usage(conn: Connection, workspace_id: str) -> Usage:
    """The transitions finished for this workspace, from the engine store's own history."""
    made = seam_history.c
    day = sa.func.substr(made.recorded_at, 1, 10)
    row = conn.execute(
        sa.select(
            sa.func.count(sa.distinct(made.key)),
            sa.func.count(sa.distinct(day)),
            sa.func.min(made.recorded_at),
            sa.func.max(made.recorded_at),
        ).where(made.workspace_id == workspace_id, made.status == "ready")
    ).one()
    first, last = _epoch(row[2]), _epoch(row[3])
    span = max(0.0, last - first) if first is not None and last is not None else 0.0
    return Usage(blends=int(row[0] or 0), days=int(row[1] or 0), span_s=span)


def used_enough(conn: Connection, principal) -> bool:
    """Whether this member has really used SelectaDJ (see the module notes)."""
    workspace = principal.workspace
    if workspace.kind != "personal" or workspace.owner_user_id != principal.user.id:
        return False
    return usage(conn, workspace.id).enough


def busy(conn: Connection, workspace_id: str, now: float) -> bool:
    """Music is playing on one of the account's devices, or a room is open."""
    live_room = conn.execute(
        sa.select(rooms.c.id)
        .where(rooms.c.workspace_id == workspace_id, rooms.c.status.in_(LIVE_ROOM_STATUSES))
        .limit(1)
    ).first()
    if live_room is not None:
        return True
    session = playback_sessions.c
    playing = conn.execute(
        sa.select(session.id)
        .where(
            session.workspace_id == workspace_id,
            session.state == "playing",
            # a speaker that went away without stopping leaves "playing" behind its lapsed lease
            session.lease_expires_at.is_not(None),
            session.lease_expires_at > now,
        )
        .limit(1)
    ).first()
    return playing is not None


def _row(conn: Connection, workspace_id: str, user_id: str) -> dict[str, Any] | None:
    found = conn.execute(
        sa.select(must_have_survey).where(
            must_have_survey.c.workspace_id == workspace_id,
            must_have_survey.c.user_id == user_id,
        )
    ).mappings().first()
    return dict(found) if found is not None else None


def standing(conn: Connection, principal, now: float) -> dict[str, Any]:
    """Whether to ask this member now, and why not when not. Only `due` asks."""
    row = _row(conn, principal.workspace.id, principal.user.id)
    if row is not None and row["status"] != "dismissed":
        state = ANSWERED
    elif row is not None and row["dismissals"] >= MAX_DISMISSALS:
        state = CLOSED
    elif row is not None and now - float(row["last_dismissed_at"] or 0.0) < REASK_AFTER_S:
        state = LATER
    elif not used_enough(conn, principal):
        state = NOT_YET
    elif busy(conn, principal.workspace.id, now):
        state = BUSY
    else:
        state = DUE
    return {"survey": SURVEY, "ask": state == DUE, "state": state}


def clean(text: str | None) -> str | None:
    """One answer in the member's own words: trimmed, without control characters, at most
    `MAX_TEXT` long. Nothing written is None, never an empty string."""
    kept = "".join(char for char in (text or "") if char in "\n\t" or char.isprintable())
    kept = kept.strip()[:MAX_TEXT].strip()
    return kept or None


def answer(
    conn: Connection,
    *,
    workspace_id: str,
    user_id: str,
    plan_id: str,
    feeling: str,
    who_benefits: str | None,
    main_benefit: str | None,
    improve: str | None,
    now: float,
) -> bool:
    """Keep the member's answers. False when they had answered before: the first answers stay."""
    if feeling not in FEELINGS:
        raise ValueError("Choose one of the four answers to the first question.")
    values = {
        "status": "answered",
        "feeling": feeling,
        "who_benefits": clean(who_benefits),
        "main_benefit": clean(main_benefit),
        "improve": clean(improve),
        "plan_id": plan_id[:32],
        "answered_at": now,
        "updated_at": now,
    }
    table = must_have_survey
    mine = (table.c.workspace_id == workspace_id, table.c.user_id == user_id)
    row = _row(conn, workspace_id, user_id)
    if row is None:
        try:
            with conn.begin_nested():
                conn.execute(
                    table.insert().values(
                        workspace_id=workspace_id, user_id=user_id, dismissals=0,
                        created_at=now, **values,
                    )
                )
            return True
        except sa.exc.IntegrityError:
            # another tab of theirs got there first: answer as if we had read its row
            row = _row(conn, workspace_id, user_id)
            if row is None:
                raise
    if row["status"] != "dismissed":
        return False
    changed = conn.execute(
        table.update().where(*mine, table.c.status == "dismissed").values(**values)
    ).rowcount
    return bool(changed)


def dismiss(conn: Connection, *, workspace_id: str, user_id: str, now: float) -> int:
    """Count one "Not now" and return how many there have been. Presses within one asking
    (before the survey could have been offered again) count once."""
    table = must_have_survey
    row = _row(conn, workspace_id, user_id)
    if row is None:
        try:
            with conn.begin_nested():
                conn.execute(
                    table.insert().values(
                        workspace_id=workspace_id, user_id=user_id, status="dismissed",
                        dismissals=1, last_dismissed_at=now, created_at=now, updated_at=now,
                    )
                )
            return 1
        except sa.exc.IntegrityError:
            row = _row(conn, workspace_id, user_id)
            if row is None:
                raise
    count = int(row["dismissals"])
    if row["status"] != "dismissed" or count >= MAX_DISMISSALS:
        return count
    if count and now - float(row["last_dismissed_at"] or 0.0) < REASK_AFTER_S:
        return count
    conn.execute(
        table.update()
        .where(
            table.c.workspace_id == workspace_id,
            table.c.user_id == user_id,
            table.c.status == "dismissed",
        )
        .values(dismissals=count + 1, last_dismissed_at=now, updated_at=now)
    )
    return count + 1


def export_row(conn: Connection, workspace_id: str, user_id: str) -> dict[str, Any] | None:
    """What the account's data export says about this survey: the member's own row, or None
    when they were never asked or have not answered or declined."""
    row = _row(conn, workspace_id, user_id)
    if row is None:
        return None
    return {
        "survey": SURVEY,
        "status": row["status"],
        "answered_at": row["answered_at"],
        "plan_when_answered": row["plan_id"],
        "how_would_you_feel_without_selectadj": row["feeling"],
        "who_would_benefit_most": row["who_benefits"],
        "main_benefit": row["main_benefit"],
        "how_to_improve": row["improve"],
        "not_now_count": row["dismissals"],
        "last_not_now_at": row["last_dismissed_at"],
    }


def forget_member(conn: Connection, user_id: str) -> int:
    """Remove every row this person has, in any workspace (account erasure)."""
    return int(
        conn.execute(
            must_have_survey.delete().where(must_have_survey.c.user_id == user_id)
        ).rowcount
        or 0
    )


def expire(conn: Connection, now: float | None = None) -> int:
    """Remove answers kept longer than `RETENTION_S`. The row stays, marked `expired`, so the
    member is not asked again. Returns how many were removed. A system transaction: it reads
    every workspace."""
    from selecta.persistence import db_now

    moment = db_now(conn) if now is None else float(now)
    table = must_have_survey
    return int(
        conn.execute(
            table.update()
            .where(table.c.status == "answered", table.c.answered_at < moment - RETENTION_S)
            .values(
                status="expired", feeling=None, who_benefits=None, main_benefit=None,
                improve=None, plan_id=None, updated_at=moment,
            )
        ).rowcount
        or 0
    )


def _summary(counts: dict[str, int]) -> dict[str, Any]:
    answered = sum(counts.values())
    still_using = sum(counts[name] for name in STILL_USING)
    very = counts[VERY]
    share = very / still_using if still_using else None
    return {
        "answered": answered,
        "still_using": still_using,
        "counts": counts,
        # the method's number: "Very disappointed" among members who still use SelectaDJ
        "share_very": share,
        # the same count over everyone who answered, "I no longer use it" included
        "share_very_of_all": very / answered if answered else None,
        "meets_bar": share is not None and share >= BAR,
        "enough_answers": answered >= MIN_SAMPLE,
    }


def _not_deleting() -> sa.ColumnElement[bool]:
    """Only accounts that are not being deleted: a deleted account is hidden at once."""
    return must_have_survey.c.user_id.in_(sa.select(users.c.id).where(users.c.deleted_at.is_(None)))


def tally(conn: Connection, now: float) -> dict[str, Any]:
    """Counts per answer, for everyone and by the plan each member was on when they answered,
    with the share against the bar. Counts only: no account, no words."""
    table = must_have_survey
    rows = conn.execute(
        sa.select(table.c.plan_id, table.c.feeling, sa.func.count())
        .where(table.c.status == "answered", _not_deleting())
        .group_by(table.c.plan_id, table.c.feeling)
    ).all()
    everyone = dict.fromkeys(FEELINGS, 0)
    by_plan: dict[str, dict[str, int]] = {}
    for plan_id, feeling, count in rows:
        if feeling not in everyone:
            continue
        everyone[feeling] += int(count)
        plan = by_plan.setdefault(str(plan_id or "unknown"), dict.fromkeys(FEELINGS, 0))
        plan[feeling] += int(count)
    declined = conn.execute(
        sa.select(table.c.dismissals, sa.func.count())
        .where(table.c.status == "dismissed", _not_deleting())
        .group_by(table.c.dismissals)
    ).all()
    not_now = {int(times): int(count) for times, count in declined}
    return {
        "survey": SURVEY,
        "as_of": now,
        "bar": BAR,
        "min_sample": MIN_SAMPLE,
        "feelings": list(FEELINGS),
        "all": _summary(everyone),
        "plans": {plan: _summary(counts) for plan, counts in sorted(by_plan.items())},
        # may be asked once more / will not be asked again
        "not_now": {
            "once": sum(count for times, count in not_now.items() if times < MAX_DISMISSALS),
            "closed": sum(count for times, count in not_now.items() if times >= MAX_DISMISSALS),
        },
        "asked_after": {"blends": MIN_BLENDS, "days": MIN_DAYS, "span_days": MIN_SPAN_S / DAY_S},
        "kept_days": RETENTION_S / DAY_S,
    }


def answers(
    conn: Connection, *, feeling: str, plan: str | None = None, limit: int = 25, offset: int = 0
) -> dict[str, Any]:
    """What members wrote for questions 2 to 4, newest first, for one answer to question 1.
    No account is named: each row is the plan, the day and the words."""
    if feeling not in FEELINGS:
        raise ValueError("That is not one of the survey's answers.")
    limit = max(1, min(int(limit), PAGE_CAP))
    offset = max(0, int(offset))
    table = must_have_survey
    wrote = sa.or_(*(table.c[name].is_not(None) for name in TEXT_FIELDS))
    where = [table.c.status == "answered", table.c.feeling == feeling, wrote, _not_deleting()]
    if plan:
        where.append(table.c.plan_id == plan)
    total = int(
        conn.execute(sa.select(sa.func.count()).select_from(table).where(*where)).scalar_one()
    )
    rows = conn.execute(
        sa.select(
            table.c.answered_at, table.c.plan_id, table.c.who_benefits, table.c.main_benefit,
            table.c.improve,
        )
        .where(*where)
        .order_by(table.c.answered_at.desc(), table.c.user_id)
        .limit(limit)
        .offset(offset)
    ).mappings()
    found = [
        {
            "answered_at": row["answered_at"],
            "plan": row["plan_id"] or "unknown",
            "who_benefits": row["who_benefits"],
            "main_benefit": row["main_benefit"],
            "improve": row["improve"],
        }
        for row in rows
    ]
    shown = offset + len(found)
    return {
        "feeling": feeling,
        "plan": plan or None,
        "total": total,
        "answers": found,
        "next_offset": shown if shown < total else None,
    }


__all__ = [
    "BAR",
    "FLAG",
    "MAX_DISMISSALS",
    "MIN_BLENDS",
    "MIN_DAYS",
    "MIN_SAMPLE",
    "MIN_SPAN_S",
    "REASK_AFTER_S",
    "RETENTION_S",
    "Usage",
    "answer",
    "answers",
    "busy",
    "clean",
    "dismiss",
    "expire",
    "export_row",
    "forget_member",
    "standing",
    "tally",
    "usage",
    "used_enough",
]
