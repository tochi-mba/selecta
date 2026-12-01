"""The features a visitor meets before signing in, and whether this build has each one on.

Every other Cloud feature is decided per account (`flags.cloud_gate`): the build, the plan, the
staff rules and the person's own choices. The landing page has no account to ask about, so its
features are decided by the build layer alone: the JSON defaults and `SELECTA_FLAGS`. The Cloud
service says these few answers on `GET /api/status`, which is already open to everyone, and the
landing page (`web/src/cloud/welcome/landingFlags.ts`) reads them from there. Until it has heard,
the page draws none of them, so a feature that is off never shows.

Only the flags named here are said. Staff targeting rules do not reach a visitor: there is no
account for a rule to match, and `/api/status` must answer without the database.
"""

from __future__ import annotations

from selecta import flags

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


def answers() -> dict[str, bool]:
    """Each signed-out feature and whether this build has it on."""
    return {flag_id: flags.on(flag_id) for flag_id in SIGNED_OUT}


__all__ = ["SIGNED_OUT", "answers"]
