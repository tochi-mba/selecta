"""Whether one signed-in account may use one cloud feature right now, for routes to check.

The flag guard (`flags.guard`) refuses a route whose feature is off in the build. That says
nothing about the account: Rooms are on in the build but only Premium includes them, and a
staff rule may pause a feature for some accounts. `require` asks the same targeting decision the
site's feature list comes from, so a route and the screen that shows its button always agree.

A feature the account's plan doesn't include is refused as 403 `plan_required`, naming the plan
that unlocks it; any other "no" (a build setting, rule, or opt-out) is 403 `flag_off`, matching
the stable flag error contract used by local mode and the site.

What the plan includes has one addition: a workspace whose plan has no Rooms is entitled to the
Rooms flags while its one free room is available, open, or just ended (`rooms.first_free`,
`_with_first_room`). It is added to `entitled` here, before any layer decides, so the build,
the rules and a person's own opt-out still switch those features off exactly as they do for a
plan that has them; nothing is granted past them.
"""

from __future__ import annotations

import os
from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy.engine import Connection

from selecta import flags
from selecta.billing import plans, stripe_sync
from selecta.flags import targeting
from selecta.flags.matching import Context
from selecta.flags.rules import RulesCache, user_preferences
from selecta.identity import request_scope
from selecta.identity.route_access import principal_of
from selecta.persistence import db_now
from selecta.rooms import first_free


def decide(conn: Connection, principal, flag_id: str, rules: RulesCache) -> targeting.Decision:
    """The targeting decision for this person in this workspace, inside the caller's
    transaction."""
    # the free room only ever adds Rooms flags, so no other decision reads its ledger
    context, inputs = _inputs(conn, principal, rules, first_room=first_free.concerns(flag_id))
    return targeting.decide(flag_id, context, **inputs)


def decide_many(
    conn: Connection, principal, flag_ids: Iterable[str], rules: RulesCache
) -> dict[str, bool]:
    """Several flags for one person, from one read of their plan, the rules and their choices.
    The same answers `decide` gives one at a time, without reading those again for each."""
    wanted = tuple(flag_ids)
    first_room = any(first_free.concerns(flag_id) for flag_id in wanted)
    context, inputs = _inputs(conn, principal, rules, first_room=first_room)
    return {flag_id: targeting.decide(flag_id, context, **inputs).on for flag_id in wanted}


def answers(conn: Connection, principal, rules: RulesCache) -> dict[str, bool]:
    """Every flag as this person in this workspace gets it, from the same layers as `decide`,
    for `flags.bound` to hold for the length of their request."""
    context, inputs = _inputs(conn, principal, rules)
    return targeting.decide_all(context, **inputs).snapshot()


class Reading:
    """One read of an account (its plan, the rules, its own choices) for several decisions in
    the same transaction. Each answer is the one `decide`, `answers` or `require` gives by
    itself; they read the account again for every call, three to five queries each, and the
    account middleware (`api_cloud.account_feature_flags`) asks two or three questions on
    every signed-in request. The free room's ledger is still read only for a question that
    concerns Rooms, and then once."""

    def __init__(self, conn: Connection, principal, rules: RulesCache) -> None:
        self._conn = conn
        self._context, self._own, self._plan = _read(conn, principal, rules)
        self._with_room: dict | None = None

    @property
    def kept(self) -> tuple[Context, dict, plans.Plan]:
        """This reading as `_read` returns it, for `request_scope.kept` to hold for the rest
        of a request that only reads."""
        return self._context, dict(self._own), self._plan

    def _room_inputs(self) -> dict:
        if self._with_room is None:
            entitled = _with_first_room(self._conn, self._context, self._plan, self._own)[0]
            self._with_room = {**self._own, "entitled": entitled}
        return self._with_room

    def decide(self, flag_id: str) -> targeting.Decision:
        """What `decide` answers for `flag_id`."""
        inputs = self._room_inputs() if first_free.concerns(flag_id) else self._own
        return targeting.decide(flag_id, self._context, **inputs)

    def answers(self) -> dict[str, bool]:
        """What `answers` returns."""
        return targeting.decide_all(self._context, **self._room_inputs()).snapshot()

    def require(self, flag_id: str) -> None:
        """What `require` does: refuse unless this account may use `flag_id` now."""
        _refuse_unless_on(self.decide(flag_id), flag_id)


def _context(principal, plan: plans.Plan, now: float) -> Context:
    return Context(
        environment=os.environ.get("SELECTA_ENV", "production"),
        mode="cloud",
        workspace_id=principal.workspace.id,
        user_id=principal.user.id,
        plan=plan.id,
        plan_version=plan.version,
        staff_roles=frozenset(role.value for role in principal.staff_roles),
        account_age_days=max(0.0, (now - principal.user.created_at) / 86_400),
    )


def _read(conn: Connection, principal, rules: RulesCache) -> tuple[Context, dict, plans.Plan]:
    """The account as the layers need it, with the plan's own flags as what it is entitled to."""
    # The account middleware read this account moments ago in a request that only reads:
    # nothing since can have changed its plan or choices, so reuse it (T-20261130-252a).
    held = request_scope.account_read_for(principal)
    if held is not None:
        context, inputs, plan = held
        return context, dict(inputs), plan
    # Reuse the request transaction. Opening a second connection here deadlocks a cold cache on
    # SQLite once the request has written, and needlessly spends another pooled connection on
    # PostgreSQL.
    rules.refresh_if_stale(conn)
    snapshot = rules.snapshot_for(conn)
    workspace_id = principal.workspace.id
    # One reading of the database's clock for the plan and the rules alike: on PostgreSQL each
    # reading is a round trip, and this runs on every signed-in request.
    now = db_now(conn)
    entitlement = stripe_sync.effective_entitlement(conn, workspace_id, now)
    plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    context = _context(principal, plan, now)
    inputs = {
        "build_states": flags.effective(),
        "rules": snapshot,
        "entitled": plan.flags,
        "plan_gated": plans.plan_gated_flags(),
        "user_prefs": user_preferences(conn, principal.user.id),
        "now": now,
    }
    return context, inputs, plan


def _inputs(
    conn: Connection, principal, rules: RulesCache, *, first_room: bool = True
) -> tuple[Context, dict]:
    context, inputs, plan = _read(conn, principal, rules)
    if first_room:
        inputs["entitled"] = _with_first_room(conn, context, plan, inputs)[0]
    return context, inputs


def _with_first_room(
    conn: Connection, context: Context, plan: plans.Plan, inputs: dict
) -> tuple[frozenset[str], first_free.FirstRoom | None]:
    """What the plan includes, plus the Rooms flags of a free room that is still this
    workspace's (`rooms.first_free`), and where that room stands. `inputs` are the plan's own,
    so the feature's own flag is decided for this account by every layer, rules included."""
    extra, found = first_free.extra_flags(
        conn,
        context.workspace_id,
        plan,
        lambda: targeting.decide(first_free.FLAG, context, **inputs).on,
        inputs["now"],
    )
    return plan.flags | extra, found


def entitled_with_first_room(
    conn: Connection, context: Context, plan: plans.Plan, inputs: dict
) -> tuple[frozenset[str], first_free.FirstRoom | None]:
    """`_with_first_room` for readers outside this module (the staff console's "why")."""
    return _with_first_room(conn, context, plan, inputs)


def _offered(context: Context, plan: plans.Plan, inputs: dict) -> bool:
    """Whether Rooms would be on for this account if its plan had them: the build, the rules
    and the person's own choice all allow it. When they don't, nothing is said of a free room
    the account could not open or be offered."""
    granted = {**inputs, "entitled": plan.flags | first_free.room_flags()}
    return targeting.decide("rooms", context, **granted).on


def first_room(conn: Connection, principal, rules: RulesCache) -> first_free.FirstRoom | None:
    """Where this account's free room stands, for the room page, decided as `/api/account`
    decides it. None when the plan has Rooms, when `rooms.first_free` is off for this account
    (the build, or a staff rule), or when Rooms themselves are switched off for it."""
    context, inputs, plan = _read(conn, principal, rules)
    found = _with_first_room(conn, context, plan, inputs)[1]
    return found if found is not None and _offered(context, plan, inputs) else None


def rooms_standing(
    conn: Connection, context: Context, plan: plans.Plan, inputs: dict
) -> tuple[bool, first_free.FirstRoom | None]:
    """The same two answers as `first_room`, for a context built without a signed-in principal
    (Lucy's facts, `lucy.cloud_facts`): whether Rooms would be on for the account if its plan
    had them, and where its free room stands (None when the plan has Rooms, the free room is
    off for it, or Rooms themselves are). `inputs` are the plan's own, as `_read` builds them."""
    offered = _offered(context, plan, inputs)
    found = _with_first_room(conn, context, plan, inputs)[1] if offered else None
    return offered, found


def account_decisions(
    conn: Connection, principal, plan: plans.Plan, snapshot, user_prefs, now: float
) -> tuple[targeting.Decisions, dict[str, str | None]]:
    """Every flag for `/api/account`, from the same layers and the same free room as `decide`,
    with the teasers, and what the account's pages are told about Rooms: `first_free` is where
    the free room stands (`available`, `in_use` or `used`) and `plan` the plan that has Rooms.
    `first_free` is None when the plan has Rooms, the feature is off for the account, or Rooms
    themselves are switched off for it (so nothing is said about a room it could not open or
    be offered)."""
    context = _context(principal, plan, now)
    inputs = {
        "build_states": flags.effective(),
        "rules": snapshot,
        "entitled": plan.flags,
        "plan_gated": plans.plan_gated_flags(),
        "user_prefs": user_prefs,
        "now": now,
    }
    entitled, found = _with_first_room(conn, context, plan, inputs)
    decisions = targeting.decide_all(
        context, lock_plans=plans.unlocking_plans(), **{**inputs, "entitled": entitled}
    )
    if found is None or not _offered(context, plan, inputs):
        return decisions, {"first_free": None}
    with_rooms = first_free.rooms_plan()
    return decisions, {
        "first_free": found.state,
        "plan": None if with_rooms is None else with_rooms.id,
    }


def gated_workspace(engine, principal_for, rules: RulesCache, request, claims,
                    gate: str | None = None) -> str:
    """The request's workspace (`X-Workspace-ID`) for `claims`, refused unless `gate` is on for
    the account when a gate is named. The Rooms host and social routes both start here."""
    found = principal_of(principal_for, engine, request, claims)
    if gate is not None:
        from selecta.persistence import transaction

        with transaction(engine, found.workspace.id) as conn:
            require(conn, found, gate, rules)
    return found.workspace.id


def require(conn: Connection, principal, flag_id: str, rules: RulesCache) -> None:
    """Refuse unless this account may use `flag_id` now."""
    _refuse_unless_on(decide(conn, principal, flag_id, rules), flag_id)


def _refuse_unless_on(decision: targeting.Decision, flag_id: str) -> None:
    if decision.on:
        return
    label = flags.registry()[flag_id].label
    if decision.layer == targeting.Layer.PLAN:
        unlocking = plans.unlocking_plan(flag_id)
        plan_label = plans.plan_for(unlocking).label if unlocking else "a paid plan"
        raise HTTPException(
            status_code=403,
            detail={
                "code": "plan_required",
                "message": f"{label} is part of {plan_label}.",
                "flag": flag_id,
                "plan": unlocking,
            },
        )
    raise HTTPException(
        status_code=403,
        detail={
            "code": "flag_off",
            "message": f"{label} isn't available on this account right now.",
            "flag": flag_id,
        },
    )


__all__ = [
    "Reading",
    "account_decisions",
    "answers",
    "decide",
    "decide_many",
    "first_room",
    "require",
]
