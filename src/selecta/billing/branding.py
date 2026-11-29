"""How Stripe's pages read and look for SelectaDJ (docs/engineering/branded-surfaces.md).

Stripe's own Branding settings (icon, logo, colours, font, shape) are a dashboard setting and
apply to Checkout, the customer portal, invoices, receipts and emails; the checklist in the doc
says what to set. What is code lives here:

- `checkout_extras`: words in our voice on Checkout (`custom_text`), the page in the person's own
  language (`locale=auto`), and, only once the owner has published Terms
  (`SELECTA_TERMS_URL` and `SELECTA_STRIPE_TERMS_CONSENT=1`), Stripe's own terms checkbox with a
  line linking to them. Stripe refuses that checkbox until the terms address is also saved in its
  Public details, which is why it waits behind a setting.
- `portal_configuration`: the customer portal as SelectaDJ wants it (headline, what a customer may
  change, the return address), created or updated by `selecta billing-portal-setup` and named in
  `SELECTA_STRIPE_PORTAL_CONFIGURATION`, which `/api/billing/portal` then passes to Stripe. It
  cancels at the period end, starts a downgrade at the period end, and (flag `billing.pause`)
  lets a customer pause for a few months instead of cancelling
  (`SELECTA_STRIPE_PORTAL_PAUSE_MONTHS`, docs/saas/08-billing.md section 8.8).
- `hosted_hosts`: the hosts a Stripe page may be on, including a custom domain the owner adds
  (`SELECTA_STRIPE_CUSTOM_DOMAIN`, for example `pay.selectadj.app`), so the server still checks
  where it sends people.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from selecta.billing.stripe_sync import StripeRefused

TERMS_URL_ENV = "SELECTA_TERMS_URL"
PRIVACY_URL_ENV = "SELECTA_PRIVACY_URL"
TERMS_CONSENT_ENV = "SELECTA_STRIPE_TERMS_CONSENT"
PORTAL_CONFIGURATION_ENV = "SELECTA_STRIPE_PORTAL_CONFIGURATION"
CUSTOM_DOMAIN_ENV = "SELECTA_STRIPE_CUSTOM_DOMAIN"
SITE_URL_ENV = "SELECTA_EMAIL_SITE_URL"
PORTAL_MARK = "selectadj-portal-v1"
PAUSE_MONTHS_ENV = "SELECTA_STRIPE_PORTAL_PAUSE_MONTHS"
PAUSE_FLAG = "billing.pause"
# How long a pause may be chosen for, in months, unless the setting says otherwise. Parties come
# in seasons, so a month or a few covers "back for December" without being a quiet cancel.
DEFAULT_PAUSE_MONTHS = (1, 2, 3)
# Stripe's own limits: up to five lengths to choose from, each up to three years.
MAX_PAUSE_OPTIONS = 5
MAX_PAUSE_MONTHS = 36
_PAUSE = "features[subscription_pause]"
_DOWNGRADE = "features[subscription_update][schedule_at_period_end]"
# Portal settings newer than some API versions, newest first. Stripe refuses a whole configuration
# over one setting it does not know, so set-up leaves these out one at a time and says which.
NEWER_SETTINGS = ((_PAUSE, "pause"), (_DOWNGRADE, "downgrades at the period end"))

SUBMIT_WORDS = (
    "Your plan starts as soon as the payment goes through. You can change or cancel it at any "
    "time from Plan & billing in SelectaDJ."
)
AFTER_SUBMIT_WORDS = (
    "SelectaDJ is a REX Technologies product. Stripe takes the payment; SelectaDJ never sees "
    "your card."
)
PORTAL_HEADLINE = "SelectaDJ: your plan, card and invoices"


def _env(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def checkout_extras(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Extra Checkout Session fields, as Stripe's form-encoded keys."""
    env = _env(environ)
    extras = {
        "locale": "auto",
        "custom_text[submit][message]": SUBMIT_WORDS,
        "custom_text[after_submit][message]": AFTER_SUBMIT_WORDS,
    }
    terms = env.get(TERMS_URL_ENV, "").strip()
    if terms.startswith("https://") and env.get(TERMS_CONSENT_ENV, "").strip() == "1":
        extras["consent_collection[terms_of_service]"] = "required"
        extras["custom_text[terms_of_service_acceptance][message]"] = (
            f"I agree to the [SelectaDJ subscription terms]({terms})."
        )
    return extras


def portal_configuration_id(environ: Mapping[str, str] | None = None) -> str | None:
    value = _env(environ).get(PORTAL_CONFIGURATION_ENV, "").strip()
    return value if value.startswith("bpc_") else None


def hosted_hosts(default: str, environ: Mapping[str, str] | None = None) -> set[str]:
    """Stripe's own host for this page, and the owner's custom domain when one is set."""
    hosts = {default}
    custom = _env(environ).get(CUSTOM_DOMAIN_ENV, "").strip().lower()
    if custom and "/" not in custom and "." in custom:
        hosts.add(custom)
    return hosts


def _pause_flag_on() -> bool:
    from selecta import flags

    try:
        return flags.on(PAUSE_FLAG)
    except KeyError:
        return False


def pause_months(environ: Mapping[str, str] | None = None) -> tuple[int, ...]:
    """The lengths of pause the portal offers, in months, shortest first; empty when pausing is
    not offered: the `billing.pause` flag is off in this build, or the setting says `off`.

    `SELECTA_STRIPE_PORTAL_PAUSE_MONTHS` is whole months separated by commas (`1,2,3`). A value
    Stripe would refuse is refused here first, in words the operator can act on."""
    if not _pause_flag_on():
        return ()
    raw = _env(environ).get(PAUSE_MONTHS_ENV, "").strip().lower()
    if not raw:
        return DEFAULT_PAUSE_MONTHS
    if raw in ("off", "none", "no", "0"):
        return ()
    months: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part.isdigit() or not 1 <= int(part) <= MAX_PAUSE_MONTHS:
            raise ValueError(
                f"{PAUSE_MONTHS_ENV} takes whole months from 1 to {MAX_PAUSE_MONTHS}, separated "
                "by commas (for example 1,2,3), or off."
            )
        months.add(int(part))
    if len(months) > MAX_PAUSE_OPTIONS:
        raise ValueError(f"{PAUSE_MONTHS_ENV} takes at most {MAX_PAUSE_OPTIONS} lengths.")
    return tuple(sorted(months))


def portal_configuration(
    product_prices: Mapping[str, list[str]], environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The portal configuration as Stripe's form-encoded keys. `product_prices` maps each
    SelectaDJ product to the prices a customer may switch between (monthly and yearly)."""
    env = _env(environ)
    data = {
        "business_profile[headline]": PORTAL_HEADLINE,
        "features[customer_update][enabled]": "true",
        "features[customer_update][allowed_updates][0]": "email",
        "features[customer_update][allowed_updates][1]": "address",
        "features[customer_update][allowed_updates][2]": "name",
        "features[customer_update][allowed_updates][3]": "tax_id",
        "features[invoice_history][enabled]": "true",
        "features[payment_method_update][enabled]": "true",
        # cancelling keeps the plan to the end of what was paid for (docs/saas/08-billing.md)
        "features[subscription_cancel][enabled]": "true",
        "features[subscription_cancel][mode]": "at_period_end",
        "features[subscription_cancel][cancellation_reason][enabled]": "true",
        "metadata[selectadj]": PORTAL_MARK,
    }
    for index, reason in enumerate(
        ("too_expensive", "missing_features", "switched_service", "unused", "other")
    ):
        data[f"features[subscription_cancel][cancellation_reason][options][{index}]"] = reason
    if product_prices:
        data["features[subscription_update][enabled]"] = "true"
        data["features[subscription_update][default_allowed_updates][0]"] = "price"
        data["features[subscription_update][proration_behavior]"] = "create_prorations"
        # An upgrade starts at once and is prorated. A cheaper plan, or yearly to monthly, starts
        # when the paid period ends, which is what Plan & billing tells the customer (8.3).
        for index, condition in enumerate(("decreasing_item_amount", "shortening_interval")):
            data[f"{_DOWNGRADE}[conditions][{index}][type]"] = condition
        for index, (product, prices) in enumerate(sorted(product_prices.items())):
            data[f"features[subscription_update][products][{index}][product]"] = product
            for number, price in enumerate(sorted(prices)):
                data[f"features[subscription_update][products][{index}][prices][{number}]"] = price
    # Pausing instead of cancelling (flag `billing.pause`): the pause starts when the paid period
    # ends and the plan starts again by itself after the length chosen. Said as off when it is
    # off, so running set-up again takes it away from a portal that offered it.
    months = pause_months(env)
    data[f"{_PAUSE}[enabled]"] = "true" if months else "false"
    if months:
        data[f"{_PAUSE}[duration][type]"] = "interval_options"
        for index, count in enumerate(months):
            data[f"{_PAUSE}[duration][interval_options][{index}][interval]"] = "month"
            data[f"{_PAUSE}[duration][interval_options][{index}][interval_count]"] = str(count)
    site = env.get(SITE_URL_ENV, "").strip().rstrip("/")
    if site.startswith("https://"):
        data["default_return_url"] = f"{site}/account/billing"
    for env_name, key in ((TERMS_URL_ENV, "terms_of_service_url"),
                          (PRIVACY_URL_ENV, "privacy_policy_url")):
        url = env.get(env_name, "").strip()
        if url.startswith("https://"):
            data[f"business_profile[{key}]"] = url
    return data


@dataclass(frozen=True)
class PortalSetup:
    """What `set_up_portal_report` did, for the operator to read."""

    id: str
    created: bool
    pause_months: tuple[int, ...]
    """The lengths of pause the portal now offers; empty when it offers none."""
    left_out: tuple[str, ...]
    """Settings Stripe refused, in plain words, so the portal was set up without them."""


def _digest(data: Mapping[str, str]) -> str:
    return hashlib.sha256(repr(sorted(data.items())).encode()).hexdigest()[:24]


def _send(
    client: Any, path: str, data: Mapping[str, str], mark: str
) -> tuple[dict[str, Any], dict[str, str], tuple[str, ...]]:
    """Post the configuration. When Stripe refuses it with a 400 (an account whose API version
    is older than a setting, or a portal that cannot pause yet), try again without the newest
    settings, one at a time. Returns Stripe's answer, what was sent and what was left out; a
    refusal that is about something else is raised as it came."""
    sending = dict(data)
    left_out: list[str] = []
    refusal: StripeRefused | None = None
    for prefix, name in ((None, None), *NEWER_SETTINGS):
        if prefix is not None:
            trimmed = {key: value for key, value in sending.items() if not key.startswith(prefix)}
            if len(trimmed) == len(sending):
                continue
            sending = trimmed
            left_out.append(str(name))
        try:
            answer = client._post(path, sending, f"{mark}-{_digest(sending)}")
        except StripeRefused as problem:
            if problem.status != 400:
                raise
            refusal = problem
        else:
            return answer, sending, tuple(left_out)
    assert refusal is not None
    raise refusal


def set_up_portal_report(
    client: Any, price_ids: list[str], environ: Mapping[str, str] | None = None
) -> PortalSetup:
    """Create SelectaDJ's portal configuration, or update the one already made (found by its
    metadata), so running it twice changes nothing twice."""
    products: dict[str, list[str]] = {}
    for price_id in price_ids:
        price = client._get(f"/v1/prices/{price_id}", []) or {}
        product = price.get("product")
        product = product.get("id") if isinstance(product, Mapping) else product
        if product:
            products.setdefault(str(product), []).append(price_id)
    data = portal_configuration(products, environ)
    listed = client._get("/v1/billing_portal/configurations", [("limit", "100")]) or {}
    config_id, created = None, True
    for existing in listed.get("data") or []:
        if (existing.get("metadata") or {}).get("selectadj") == PORTAL_MARK:
            config_id, created = str(existing["id"]), False
            break
    if config_id is None:
        made, sent, left_out = _send(
            client, "/v1/billing_portal/configurations", data, "selectadj-portal-create"
        )
        config_id = str(made["id"])
    else:
        _, sent, left_out = _send(
            client, f"/v1/billing_portal/configurations/{config_id}", data,
            f"selectadj-portal-update-{config_id}",
        )
    offered = pause_months(environ) if sent.get(f"{_PAUSE}[enabled]") == "true" else ()
    return PortalSetup(config_id, created, offered, left_out)


def set_up_portal(client: Any, price_ids: list[str],
                  environ: Mapping[str, str] | None = None) -> tuple[str, bool]:
    """`set_up_portal_report`, as (id, created)."""
    done = set_up_portal_report(client, price_ids, environ)
    return done.id, done.created


def setup_words(done: PortalSetup) -> list[str]:
    """What the operator is told after set-up, one line each."""
    lines = [f"{'Created' if done.created else 'Updated'} {done.id}. "
             f"Set {PORTAL_CONFIGURATION_ENV}={done.id} on the API."]
    if done.pause_months:
        lengths = ", ".join(str(count) for count in done.pause_months)
        lines.append(f"Customers can pause a plan for {lengths} month(s) instead of cancelling.")
    elif "pause" not in done.left_out:
        lines.append("Pausing a plan is not offered (billing.pause is off, or "
                     f"{PAUSE_MONTHS_ENV} says off).")
    for name in done.left_out:
        lines.append(f"Stripe refused the setting for {name}, so the portal was set up without "
                     "it. docs/saas/08-billing.md section 8.8 says what Stripe needs.")
    return lines


__all__ = [
    "PAUSE_MONTHS_ENV", "PORTAL_CONFIGURATION_ENV", "PortalSetup", "checkout_extras",
    "hosted_hosts", "pause_months", "portal_configuration", "portal_configuration_id",
    "set_up_portal", "set_up_portal_report", "setup_words",
]
