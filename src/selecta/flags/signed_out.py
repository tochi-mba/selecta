"""The features a visitor meets before signing in, and whether this build has each one on.

Every other Cloud feature is decided per account (`flags.cloud_gate`): the build, the plan, the
staff rules and the person's own choices. The landing page has no account to ask about, so its
features are decided by the build layer alone: the JSON defaults and `SELECTA_FLAGS`. The Cloud
service says these few answers on `GET /api/status`, which is already open to everyone, and the
landing page (`web/src/cloud/welcome/landingFlags.ts`) reads them from there. Until it has heard,
the page draws none of them, so a feature that is off never shows.

Only the flags named here are said. Most staff targeting rules can't reach a visitor: there is
no account for them to match. The two that name no one do (T-20261129-b463): a kill switch (Off
for everyone) and a schedule with no segment conditions both switch a landing feature off for
visitors too, within seconds. `/api/status` must answer without the database, so it decides from
the process's rules snapshot as it holds it (`RulesCache.held`), and refreshes that snapshot in
the background. Rules only ever switch a feature off here: one the build leaves off stays off.
"""

from __future__ import annotations

import time

from selecta import flags
from selecta.flags.matching import SEGMENT_KEYS, Context, RuleKind, RuleSnapshot

SIGNED_OUT: tuple[str, ...] = (
    "cloud.welcome_jobs",
    "cloud.try_blend",
    "cloud.welcome_prices",
    "cloud.welcome_durability",
    "cloud.welcome_promises",
    "cloud.welcome_stage",
    "cloud.welcome_lucy",
    # the v3 plans and their two extras each need the billing flag that sells them
    "cloud.welcome_plans_dual",
    "cloud.welcome_storage_addons",
    "cloud.welcome_party_pass",
    # Not a part of the page: whether the prices on it are read from Stripe
    # (billing/live_prices.py). Its one route, GET /api/billing/prices, is open to everyone and
    # carries no account data, which is why a visitor's page may ask it.
    "billing.live_prices",
)


# Who a visitor is to a rule: no account, no plan, no workspace.
VISITOR = Context(mode="cloud")


def visitor_rule(flag_id: str, snapshot: RuleSnapshot, now: float) -> bool | None:
    """What the staff rules that name no one say for this flag now: False under an enabled kill
    switch, a schedule's answer when the first one with no segment conditions speaks, else None.
    Rules naming accounts, workspaces, plans or a percentage of accounts are left out: a visitor
    is none of those."""
    rules = [rule for rule in snapshot.for_flag(flag_id) if rule.enabled]
    if any(rule.kind == RuleKind.KILL_SWITCH for rule in rules):
        return False
    flag = flags.registry().get(flag_id)
    if flag is None:
        return None
    for rule in rules:
        if rule.matcher is None or rule.kind != RuleKind.SCHEDULE:
            continue
        if SEGMENT_KEYS & set(rule.params):
            continue
        verdict = rule.matcher(flag, VISITOR, now)
        if verdict is not None:
            return verdict
    return None


def answers(snapshot: RuleSnapshot | None = None, now: float | None = None) -> dict[str, bool]:
    """Each signed-out feature and whether a visitor gets it: on in this build, and not switched
    off by a rule that names no one (`snapshot`, when the process holds one)."""
    now = time.time() if now is None else now
    out: dict[str, bool] = {}
    for flag_id in SIGNED_OUT:
        on = flags.on(flag_id)
        if on and snapshot is not None and visitor_rule(flag_id, snapshot, now) is False:
            on = False
        out[flag_id] = on
    return out


__all__ = ["SIGNED_OUT", "VISITOR", "answers", "visitor_rule"]
