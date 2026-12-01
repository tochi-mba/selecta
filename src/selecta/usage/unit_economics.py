"""Marginal cost per account mode, computed from the real meters (ADR-0464, BF-0464-05).

ADR-0464 asks for unit economics as a dashboard, not a sketch: what one default (local-first)
account costs at the margin compared with one hosted (`cloud.hosted_media`) account, from the
meters the server already writes. This module is that computation. It reads:

- **Stored bytes** from `quota_state.committed_bytes` (the same row quota enforcement locks), at
  the R2 Standard rate, plus the Infrequent Access backup copy rate.
- **Upload writes** from `usage_ledger` `storage_bytes` entries with a positive amount in the
  month: each is one accepted original or kept export, so it is a *lower bound* on R2 Class A
  operations (a multipart upload makes several). Class B reads are **not metered** per account
  today; the report says so instead of inventing a number.
- **Egress**: nominal R2 egress pricing does not establish actual object delivery. Signed URLs
  bypass the API, and Render bandwidth is not metered per account; both stay unknown.
- **Worker compute** from `usage_ledger` `compute_seconds`. No researched per-second rate exists
  yet (Modal pools are priced per GPU/CPU class), so it is reported raw and priced only when the
  caller passes a rate.
- **Lucy dollars** from `ai_usage.cost_usd` for the month: the gateway's own reconciled spend.

The mode of an account is the truthful storage state (`usage.meters.storage_mode`): "hosted" when
the workspace holds the `cloud.hosted_media` grant or has bytes stored, "default" otherwise. Before
the cutover rules exist every account is hosted (the flag is on for everyone), and the report says
exactly that.

Rates are inputs, never facts: `Rates` carries the ADR-0464 figures checked 2026-11-17, and the
dashboard is reconciled against one month of provider invoices before anyone relies on it (the
ADR's required verification, a person task). `summarise` is pure; `cost_report` gathers the rows
through a connection and must run in a system transaction (no workspace scope) so it sees every
workspace.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

GB = 1_000_000_000
MODES = ("default", "hosted")


@dataclass(frozen=True)
class Rates:
    """Provider rates in US dollars. Defaults are ADR-0464's research (checked 2026-11-17)."""

    r2_standard_usd_per_gb_month: float = 0.015
    r2_backup_usd_per_gb_month: float = 0.01
    r2_class_a_usd_per_million: float = 4.50
    r2_class_b_usd_per_million: float = 0.36
    r2_egress_usd_per_gb: float = 0.0
    compute_usd_per_second: float | None = None
    source: str = "ADR-0464 research, checked 2026-11-17; reconcile against invoices"


DEFAULT_RATES = Rates()


@dataclass(frozen=True)
class AccountUsage:
    """One workspace's metered month."""

    workspace_id: str
    mode: str
    stored_bytes: int = 0
    upload_writes: int = 0
    compute_seconds: float = 0.0
    lucy_usd: float = 0.0
    lucy_turns: int = 0
    object_read_bytes_observed: int = 0
    object_read_ops_observed: int = 0
    object_read_auth_bytes: int = 0
    object_read_auth_ops: int = 0
    object_write_bytes_observed: int = 0
    object_write_ops_observed: int = 0
    object_write_auth_ops: int = 0
    egress_bytes_observed: int = 0
    render_seconds_observed: float = 0.0


@dataclass(frozen=True)
class AccountCost:
    workspace_id: str
    mode: str
    storage_usd: float
    class_a_usd: float
    compute_usd: float | None
    lucy_usd: float

    @property
    def total_usd(self) -> float:
        """Everything that is priced; unpriced compute counts as nothing (and is a named gap)."""
        return self.storage_usd + self.class_a_usd + (self.compute_usd or 0.0) + self.lucy_usd


def price(usage: AccountUsage, rates: Rates) -> AccountCost:
    """One account's month at `rates`."""
    gigabytes = usage.stored_bytes / GB
    storage = gigabytes * (rates.r2_standard_usd_per_gb_month + rates.r2_backup_usd_per_gb_month)
    class_a = usage.upload_writes * rates.r2_class_a_usd_per_million / 1_000_000
    compute = (
        None
        if rates.compute_usd_per_second is None
        else usage.compute_seconds * rates.compute_usd_per_second
    )
    return AccountCost(usage.workspace_id, usage.mode, storage, class_a, compute, usage.lucy_usd)


def _round(value: float) -> float:
    return round(value, 6)


def _mode_summary(costs: list[AccountCost], usages: list[AccountUsage]) -> dict[str, Any]:
    totals = [cost.total_usd for cost in costs]
    count = len(costs)
    return {
        "accounts": count,
        "total_usd": _round(sum(totals)),
        "mean_usd_per_account": _round(sum(totals) / count) if count else None,
        "median_usd_per_account": _round(statistics.median(totals)) if count else None,
        "max_usd_per_account": _round(max(totals)) if count else None,
        "components_usd": {
            "r2_storage": _round(sum(cost.storage_usd for cost in costs)),
            "r2_class_a_lower_bound": _round(sum(cost.class_a_usd for cost in costs)),
            "r2_class_b": None,
            # An unmetered signal is unknown, even when a provider's nominal rate is zero.
            "r2_egress": None,
            "render_bandwidth": None,
            "object_read": None,
            "object_write": None,
            "render_compute": None,
            "compute": (
                None
                if any(cost.compute_usd is None for cost in costs)
                else _round(sum(cost.compute_usd or 0.0 for cost in costs))
            ),
            "lucy": _round(sum(cost.lucy_usd for cost in costs)),
        },
        "meters": {
            "stored_bytes": sum(usage.stored_bytes for usage in usages),
            "upload_writes": sum(usage.upload_writes for usage in usages),
            "compute_seconds": _round(sum(usage.compute_seconds for usage in usages)),
            "lucy_turns": sum(usage.lucy_turns for usage in usages),
            "object_read_bytes_observed": sum(u.object_read_bytes_observed for u in usages),
            "object_read_ops_observed": sum(u.object_read_ops_observed for u in usages),
            "object_read_authorized_bytes": sum(u.object_read_auth_bytes for u in usages),
            "object_read_authorizations": sum(u.object_read_auth_ops for u in usages),
            "object_write_bytes_observed": sum(u.object_write_bytes_observed for u in usages),
            "object_write_ops_observed": sum(u.object_write_ops_observed for u in usages),
            "object_write_authorizations": sum(u.object_write_auth_ops for u in usages),
            "egress_bytes_observed": sum(u.egress_bytes_observed for u in usages),
            "render_seconds_observed": _round(sum(u.render_seconds_observed for u in usages)),
        },
        "signal_status": {
            "object_reads": "partial: server-side reads and signed URL authorizations only;"
            " client fetches are not observable",
            "object_writes": "partial: server-side writes and signed URL authorizations only;"
            " multipart client transfers are not observable",
            "egress": "partial: application-observed bytes exclude direct object-store delivery",
            "render_compute": "partial: only explicitly instrumented worker durations are counted",
            "priced_total": (
                "partial: excludes unknown object operations, egress and render compute"
            ),
        },
    }


def gaps(rates: Rates) -> list[str]:
    """What the dashboard cannot measure yet, said plainly so nobody reads a zero as a fact."""
    found = [
        "R2 Class B (read) operations are not metered per account: playback and export reads"
        " are uncounted",
        "R2 Class A operations are a lower bound: one write per accepted upload or kept export;"
        " multipart parts are not counted",
        "Render bandwidth (API and SSE egress) is not metered per account",
        "Object-store direct client transfer bytes and completed operations cannot be confirmed"
        " from signed URLs; authorization counts are not completed transfers",
        "Render/API/SSE egress and render CPU duration are not fully metered per account",
    ]
    if rates.compute_usd_per_second is None:
        found.append(
            "worker compute seconds are reported but not priced: no researched per-second rate"
        )
    return found


def summarise(usages: Iterable[AccountUsage], rates: Rates = DEFAULT_RATES) -> dict[str, Any]:
    """The dashboard body for a set of metered accounts: per mode, totals and per-account cost."""
    usages = list(usages)
    by_mode: dict[str, tuple[list[AccountCost], list[AccountUsage]]] = {
        mode: ([], []) for mode in MODES
    }
    for usage in usages:
        if usage.mode not in by_mode:
            raise ValueError(f"unknown account mode {usage.mode!r}; modes are {MODES}")
        by_mode[usage.mode][0].append(price(usage, rates))
        by_mode[usage.mode][1].append(usage)
    modes = {mode: _mode_summary(costs, rows) for mode, (costs, rows) in by_mode.items()}
    default_mean = modes["default"]["mean_usd_per_account"]
    hosted_mean = modes["hosted"]["mean_usd_per_account"]
    return {
        "rates": asdict(rates),
        "modes": modes,
        "hosted_minus_default_usd_per_account": (
            _round(hosted_mean - default_mean)
            if default_mean is not None and hosted_mean is not None
            else None
        ),
        "gaps": gaps(rates),
        "live": is_live(modes),
    }


def is_live(modes: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether the dashboard shows real data for both modes: at least one account in each, and
    some metered use somewhere. An empty or one-mode dashboard is not evidence for step 4."""
    if any(modes[mode]["accounts"] == 0 for mode in MODES):
        return False
    metered = [modes[mode]["meters"] for mode in MODES]
    return any(
        meter["stored_bytes"] or meter["upload_writes"] or meter["lucy_turns"]
        or meter["compute_seconds"] or meter["object_read_ops_observed"]
        or meter["object_read_authorizations"] or meter["object_write_ops_observed"]
        or meter["object_write_authorizations"]
        for meter in metered
    )


def month_bounds(month: str) -> tuple[float, float]:
    """UTC epoch bounds of "YYYY-MM" (end excluded)."""
    start = dt.datetime.strptime(month, "%Y-%m").replace(tzinfo=dt.UTC)
    end = (start + dt.timedelta(days=32)).replace(day=1)
    return start.timestamp(), end.timestamp()


@dataclass
class _Row:
    stored_bytes: int = 0
    upload_writes: int = 0
    compute_seconds: float = 0.0
    lucy_usd: float = 0.0
    lucy_turns: int = 0
    object_read_bytes_observed: int = 0
    object_read_ops_observed: int = 0
    object_read_auth_bytes: int = 0
    object_read_auth_ops: int = 0
    object_write_bytes_observed: int = 0
    object_write_ops_observed: int = 0
    object_write_auth_ops: int = 0
    egress_bytes_observed: int = 0
    render_seconds_observed: float = 0.0


def gather(conn: Connection, month: str, *, rules: Any = None) -> list[AccountUsage]:
    """Every live workspace's metered month, with its mode decided by the real grant."""
    from selecta.ai.schema import ai_usage
    from selecta.hosted_coexistence.grant import hosted_media_granted
    from selecta.identity.schema import users, workspaces
    from selecta.usage.meters import storage_mode
    from selecta.usage.schema import quota_state, usage_ledger

    since, until = month_bounds(month)
    live = conn.execute(
        sa.select(workspaces.c.id)
        .select_from(workspaces.join(users, workspaces.c.owner_user_id == users.c.id))
        .where(users.c.deleted_at.is_(None))
        .order_by(workspaces.c.id)
    ).scalars().all()
    rows = {workspace_id: _Row() for workspace_id in live}

    for workspace_id, committed in conn.execute(
        sa.select(quota_state.c.workspace_id, quota_state.c.committed_bytes)
    ):
        if workspace_id in rows:
            rows[workspace_id].stored_bytes = int(committed or 0)

    in_month = sa.and_(usage_ledger.c.occurred_at >= since, usage_ledger.c.occurred_at < until)
    # Keep per-event dimensions explicit. Signed URL issuance is not counted as a completed
    # transfer; detail.source separates those authorizations from server-side object I/O.
    for event in conn.execute(
        sa.select(
            usage_ledger.c.workspace_id, usage_ledger.c.kind,
            usage_ledger.c.amount, usage_ledger.c.detail,
        ).where(in_month)
    ):
        workspace_id, kind, amount, detail = event
        row = rows.get(workspace_id)
        if row is None:
            continue
        amount = int(amount or 0) if float(amount or 0).is_integer() else float(amount or 0)
        if kind == "storage_bytes" and amount > 0:
            row.upload_writes += 1
        elif kind == "compute_seconds":
            row.compute_seconds += float(amount)
        elif kind == "object_read_bytes":
            row.object_read_bytes_observed += int(amount)
        elif kind == "object_read_ops":
            row.object_read_ops_observed += int(amount)
        elif kind == "object_read_auth_bytes":
            row.object_read_auth_bytes += int(amount)
        elif kind == "object_read_auth_ops":
            row.object_read_auth_ops += int(amount)
        elif kind == "object_write_bytes":
            row.object_write_bytes_observed += int(amount)
        elif kind == "object_write_ops":
            row.object_write_ops_observed += int(amount)
        elif kind == "object_write_auth_ops":
            row.object_write_auth_ops += int(amount)
        elif kind == "egress_bytes":
            row.egress_bytes_observed += int(amount)
        elif kind == "render_seconds":
            row.render_seconds_observed += float(amount)
    lucy = conn.execute(
        sa.select(
            ai_usage.c.workspace_id, sa.func.sum(ai_usage.c.cost_usd), sa.func.sum(ai_usage.c.turns)
        )
        .where(ai_usage.c.month == month)
        .group_by(ai_usage.c.workspace_id)
    )
    for workspace_id, dollars, turns in lucy:
        if workspace_id in rows:
            rows[workspace_id].lucy_usd = float(dollars or 0.0)
            rows[workspace_id].lucy_turns = int(turns or 0)

    out = []
    for workspace_id, row in rows.items():
        granted = hosted_media_granted(conn, workspace_id, rules=rules)
        mode = "hosted" if storage_mode(granted, row.stored_bytes) == "hosted" else "default"
        out.append(
            AccountUsage(
                workspace_id,
                mode,
                stored_bytes=row.stored_bytes,
                upload_writes=row.upload_writes,
                compute_seconds=row.compute_seconds,
                lucy_usd=row.lucy_usd,
                lucy_turns=row.lucy_turns,
                object_read_bytes_observed=row.object_read_bytes_observed,
                object_read_ops_observed=row.object_read_ops_observed,
                object_read_auth_bytes=row.object_read_auth_bytes,
                object_read_auth_ops=row.object_read_auth_ops,
                object_write_bytes_observed=row.object_write_bytes_observed,
                object_write_ops_observed=row.object_write_ops_observed,
                object_write_auth_ops=row.object_write_auth_ops,
                egress_bytes_observed=row.egress_bytes_observed,
                render_seconds_observed=row.render_seconds_observed,
            )
        )
    return out


def cost_report(
    conn: Connection, month: str, *, rates: Rates = DEFAULT_RATES, rules: Any = None
) -> dict[str, Any]:
    """The per-mode cost dashboard for one month, from the database the connection reads."""
    return {"month": month, **summarise(gather(conn, month, rules=rules), rates)}


# --- What each offering earns: live rates and margins (PR #210 Phase 6) ------------------------
#
# The plan's margin table was written by hand. `offer_margins` recomputes it from the code: the
# v3 prices in `billing.live_prices` and `billing.offers`, Lucy's allowance table sized for the
# hybrid routing map (`plans.LUCY_USAGE_2`), the model prices in `ai.registry.MODEL_PRICES` and
# the rates below. Margin is profit over the price without VAT: price less VAT, less Stripe's
# fees, less what the offering costs to run. Worst case spends every unit of Lucy and fills every
# byte of storage; typical uses the shares below, which are assumptions until beta measures
# them (the 40% rule, `usage.lucy_ceiling`).


@dataclass(frozen=True)
class LiveRates:
    """Rates in force when this was written (2026-11-30), with their source."""

    stripe_percent: float = 0.015  # Stripe, UK standard cards
    stripe_fixed_gbp: float = 0.20  # per payment, so once per invoice however many items it has
    billing_percent: float = 0.007  # Stripe Billing, on recurring payments only
    tax_percent: float = 0.005  # Stripe Tax, per transaction
    vat_rate: float = 0.20  # UK prices to consumers include VAT (T-20261124-8c73)
    usd_per_gbp: float = 1.27  # the rate `usage.lucy_ceiling` sized the existing ceilings with
    r2_usd_per_gb_month: float = 0.015  # Cloudflare R2 Standard
    r2_backup_usd_per_gb_month: float = 0.01  # the Infrequent Access backup copy (`Rates`)
    r2_egress_usd_per_gb: float = 0.0  # R2 has no egress fee
    typical_lucy_share: float = 0.35  # of a plan's weekly Lucy allowance, used in a typical week
    typical_storage_share: float = 0.5  # of an add-on's bytes, filled in a typical month
    typical_pack_share: float = 0.7  # of a Lucy pack's units, spent before it expires
    source: str = (
        "Stripe UK pricing (1.5% + 20p, Billing 0.7%, Tax 0.5%) and Cloudflare R2 ($0.015 per"
        " GB-month, $0 egress), checked 2026-11-30; model prices from ai.registry; shares are"
        " assumptions until beta measures them"
    )


LIVE_RATES = LiveRates()

# Tokens one Lucy turn takes, by model class, sized so the registry's prices give the cost per
# case ADR-0490 measured on 2026-11-29 ($0.0005 Haiku, $0.010 Sonnet, about $0.024 Opus).
TURN_TOKENS: Mapping[str, tuple[int, int]] = {
    "haiku": (2_500, 500),
    "sonnet": (2_500, 500),
    "opus": (2_500, 700),
}
MODEL_OF_CLASS: Mapping[str, str] = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
}
# How a typical month's turns split across the hybrid routing map's model classes.
HYBRID_TURN_MIX: Mapping[str, Mapping[str, float]] = {
    "free": {"haiku": 1.0},
    "standard": {"haiku": 0.4, "sonnet": 0.6},
    "premium": {"haiku": 0.35, "sonnet": 0.55, "opus": 0.10},
}


def turn_usd(model_class: str) -> float:
    """What one typical turn costs on a model class, at the registry's list prices."""
    from selecta.ai.registry import MODEL_PRICES

    tokens_in, tokens_out = TURN_TOKENS[model_class]
    price_in, price_out = MODEL_PRICES[MODEL_OF_CLASS[model_class]]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def blended_turn_usd(plan_id: str) -> float:
    """A typical turn on a plan under the hybrid routing map."""
    return sum(share * turn_usd(model) for model, share in HYBRID_TURN_MIX[plan_id].items())


def lucy_month_usd(plan_id: str, usage: Any = None) -> float:
    """A plan's Lucy allowance spent in full for a month, in dollars (`plans.LUCY_USAGE_2`)."""
    from selecta.billing import plans

    usage = plans.LUCY_USAGE_2 if usage is None else usage
    return plans.lucy_weekly_limit(usage, plan_id) * 52 / 12 / 1_000_000


def net_of_fees_gbp(
    pence: int, rates: LiveRates = LIVE_RATES, *, recurring: bool, second_item: bool = False
) -> tuple[float, float]:
    """A price as (revenue without VAT, Stripe's fees), in pounds. An add-on rides on the plan's
    own invoice, so it pays no second fixed fee."""
    gross = pence / 100
    ex_vat = gross / (1 + rates.vat_rate)
    fees = gross * (rates.stripe_percent + rates.tax_percent)
    if recurring:
        fees += gross * rates.billing_percent
    if not second_item:
        fees += rates.stripe_fixed_gbp
    return ex_vat, fees


@dataclass(frozen=True)
class Offering:
    id: str
    label: str
    pence: int
    per: str  # "month", "year" or "purchase"
    recurring: bool
    second_item: bool
    typical_cost_usd: float  # over the period `per` names
    worst_cost_usd: float
    note: str = ""


def offerings(rates: LiveRates = LIVE_RATES) -> list[Offering]:
    """Everything v3 sells, each with what it costs to run in a typical and a worst period."""
    from selecta.billing import offers, plans
    from selecta.billing.live_prices import CATALOGUE_V3

    per_gb = rates.r2_usd_per_gb_month + rates.r2_backup_usd_per_gb_month
    locker_usd = plans.TRIAL_LOCKER_BYTES / GB * per_gb
    found: list[Offering] = []
    free_lucy = lucy_month_usd("free")
    found.append(Offering(
        "free", "Free", 0, "month", False, False,
        free_lucy * rates.typical_lucy_share, free_lucy + locker_usd,
        "no revenue: the cost of one Free account, Lucy plus a full trial locker",
    ))
    for plan_id, label in (("standard", "Plus"), ("premium", "Pro")):
        lucy = lucy_month_usd(plan_id)
        turns = lucy / blended_turn_usd(plan_id)
        for interval, months in (("month", 1), ("year", 12)):
            found.append(Offering(
                f"{plan_id}_{interval}", f"{label} {interval}ly",
                CATALOGUE_V3[plan_id][interval], interval, True, False,
                lucy * rates.typical_lucy_share * months, (lucy + locker_usd) * months,
                f"Lucy {lucy:.2f} USD a month in full, about {turns:.0f} turns on the hybrid"
                " map; room hosting is not metered",
            ))
    for addon in offers.STORAGE_ADDONS:
        full = addon.storage_bytes / GB * per_gb
        for interval, months in (("month", 1), ("year", 12)):
            found.append(Offering(
                f"{addon.id}_{interval}", f"{addon.label} add-on {interval}ly",
                addon.pence(interval), interval, True, True,
                full * rates.typical_storage_share * months, full * months,
                "R2 plus its backup copy; Class A and B operations not included",
            ))
    found.append(Offering(
        offers.PARTY_PASS.id, offers.PARTY_PASS.label, offers.PARTY_PASS.pence, "purchase",
        False, False, 0.0, 0.0,
        "Lucy in the room spends the host's own allowance; room hosting is not metered",
    ))
    for pack in offers.LUCY_PACK_OFFERS:
        spent = pack.units / 1_000_000
        turns = spent / blended_turn_usd("standard")
        found.append(Offering(
            f"lucy_{pack.id}", f"Lucy {pack.label}", pack.pence, "purchase", False, False,
            spent * rates.typical_pack_share, spent,
            f"{pack.units:,} units, about {turns:.0f} Plus turns",
        ))
    return found


def _margin(revenue: float, fees: float, cost: float) -> float | None:
    return None if revenue <= 0 else round((revenue - fees - cost) / revenue, 4)


def offer_margins(rates: LiveRates = LIVE_RATES) -> list[dict[str, Any]]:
    """Each offering's typical and worst-case margin, recomputed from the rates and the code."""
    rows: list[dict[str, Any]] = []
    for offer in offerings(rates):
        revenue, fees = (
            net_of_fees_gbp(offer.pence, rates, recurring=offer.recurring,
                            second_item=offer.second_item)
            if offer.pence else (0.0, 0.0)
        )
        typical = offer.typical_cost_usd / rates.usd_per_gbp
        worst = offer.worst_cost_usd / rates.usd_per_gbp
        rows.append({
            "id": offer.id,
            "label": offer.label,
            "price_gbp": round(offer.pence / 100, 2),
            "per": offer.per,
            "revenue_ex_vat_gbp": round(revenue, 4),
            "fees_gbp": round(fees, 4),
            "typical_cost_gbp": round(typical, 4),
            "worst_cost_gbp": round(worst, 4),
            "typical_margin": _margin(revenue, fees, typical),
            "worst_margin": _margin(revenue, fees, worst),
            "note": offer.note,
        })
    return rows


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def margin_table(rows: Iterable[Mapping[str, Any]] | None = None) -> str:
    """The margins as a plain text table, for a test to print and a person to read."""
    rows = offer_margins() if rows is None else list(rows)
    head = f"{'offering':<26}{'price':>9} {'per':<9}{'ex VAT':>8}{'fees':>7}"
    head += f"{'typ cost':>9}{'worst':>8}{'typ margin':>11}{'worst margin':>13}"
    lines = [head]
    for row in rows:
        lines.append(
            f"{row['label']:<26}{row['price_gbp']:>9.2f} {row['per']:<9}"
            f"{row['revenue_ex_vat_gbp']:>8.2f}{row['fees_gbp']:>7.2f}"
            f"{row['typical_cost_gbp']:>9.2f}{row['worst_cost_gbp']:>8.2f}"
            f"{_pct(row['typical_margin']):>11}{_pct(row['worst_margin']):>13}"
        )
    return "\n".join(lines)


__all__ = [
    "MODES",
    "AccountCost",
    "AccountUsage",
    "LIVE_RATES",
    "LiveRates",
    "Offering",
    "Rates",
    "cost_report",
    "gather",
    "gaps",
    "is_live",
    "margin_table",
    "offer_margins",
    "offerings",
    "month_bounds",
    "price",
    "summarise",
]
