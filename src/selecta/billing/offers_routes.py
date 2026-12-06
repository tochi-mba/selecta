"""Cloud routes for storage add-ons and the Party Night Pass (PR #210 Phase 6).

Storage add-ons (flag `billing.storage_addons`, which needs the hosted grant):

- `GET /api/billing/storage-addon`: the add-ons, their prices, whether one can be chosen now and
  why not, and the one the subscription holds.
- `PUT /api/billing/storage-addon`: add or change the add-on, as a second item on the plan's own
  subscription with Stripe's proration. Stripe answers with the subscription, which is stored at
  once, so the new limit applies without waiting for the webhook.
- `DELETE /api/billing/storage-addon`: take it off, prorated. Nothing in the library is deleted:
  a library over the trial locker stays playable and uploads pause.

The Party Night Pass (flag `billing.party_pass`):

- `GET /api/billing/party-pass`: its price and length, whether it can be bought now, and the
  workspace's pass.
- `POST /api/billing/party-pass/checkout`: Stripe Checkout in payment mode, with the same three
  consents as a plan (immediate access to digital content ends the 14-day right once used).
  The webhook credits the pass (`party_pass.credit_from_refs`), never this route.

No route here creates or changes a price. Prices come from `SELECTA_STRIPE_OFFER_PRICES`.
"""

from __future__ import annotations

import hmac
import os
import re
from collections.abc import Callable
from typing import Any

import sqlalchemy as sa
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine

from selecta.authz.roles import WorkspaceAction
from selecta.billing import live_prices, offers, party_pass, plans, stripe_sync
from selecta.billing.api import _misconfigured, _stripe_idempotency
from selecta.billing.lucy_packs_routes import PackStripeClient
from selecta.billing.schema import insert_ignore, stripe_customers, subscriptions
from selecta.billing.stripe_sync import StripeRefused, StripeUnavailable, load_price_map
from selecta.flags import cloud_gate
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, transaction

SUB_ID = re.compile(r"^sub_[A-Za-z0-9]{1,250}$")


class AddonRequest(BaseModel):
    addon: str = Field(pattern="^storage_(100|250|500)$")
    interval: str = Field(default="month", pattern="^(month|year)$")


class PassCheckoutRequest(BaseModel):
    consent_version: str = Field(min_length=1, max_length=64)
    accepted_terms: bool
    requested_immediate_access: bool = False
    acknowledged_cancellation_right: bool = False


class OfferStripeClient(PackStripeClient):
    """The Stripe client plus the two calls offers add."""

    def update_subscription_items(
        self, subscription_id: str, items: dict[str, str], idempotency_key: str
    ) -> dict[str, Any]:
        """Change a subscription's items with Stripe's proration; answers the subscription."""
        if not SUB_ID.match(subscription_id):
            raise ValueError("A valid Stripe subscription id is required.")
        data = {**items, "proration_behavior": "create_prorations",
                "expand[]": "latest_invoice"}
        payload = self._post(f"/v1/subscriptions/{subscription_id}", data, idempotency_key)
        self._require_response_string(payload, "id", "sub_")
        return payload

    def create_pass_session(
        self,
        *,
        workspace_id: str,
        customer_id: str,
        price_id: str,
        consent_version: str,
        success_url: str,
        cancel_url: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """A Checkout Session in payment mode for one pass, as a pack's is, marked as a pass so
        the webhook credits a pass and never a pack."""
        data = {
            "mode": "payment",
            "customer": customer_id,
            # Cards settle at once, so a completed session is a paid one.
            "payment_method_types[0]": "card",
            "billing_address_collection": "required",
            "automatic_tax[enabled]": "true",
            "tax_id_collection[enabled]": "true",
            "customer_update[address]": "auto",
            "customer_update[name]": "auto",
            "client_reference_id": workspace_id,
            "line_items[0][price]": price_id,
            "line_items[0][quantity]": "1",
            "metadata[workspace_id]": workspace_id,
            "metadata[kind]": party_pass.KIND,
            "metadata[price_id]": price_id,
            "metadata[consent_version]": consent_version,
            "payment_intent_data[metadata][workspace_id]": workspace_id,
            "payment_intent_data[metadata][kind]": party_pass.KIND,
            "locale": "auto",
            "success_url": success_url,
            "cancel_url": cancel_url,
        }
        payload = self._post("/v1/checkout/sessions", data, idempotency_key)
        self._require_response_string(payload, "id", "cs_")
        self._require_stripe_host(self._require_session_url(payload), "checkout.stripe.com")
        return payload


def _refuse(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _stripe_key() -> str:
    return os.environ.get("SELECTA_STRIPE_SECRET_KEY", "").strip()


def _client() -> OfferStripeClient:
    version = os.environ.get("SELECTA_STRIPE_API_VERSION")
    return OfferStripeClient(_stripe_key(), api_version=version)


def _live_subscription(conn: Any, workspace_id: str) -> str | None:
    """The workspace's subscription that grants its plan now, newest first."""
    return conn.execute(
        sa.select(subscriptions.c.stripe_subscription_id)
        .where(subscriptions.c.workspace_id == workspace_id,
               subscriptions.c.status.in_(("active", "trialing")))
        .order_by(subscriptions.c.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    allowed_origins: tuple[str, ...],
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
) -> None:
    """Install the add-on and pass routes on the Cloud app."""

    def member(claims: Claims, request: Request) -> Any:
        return principal_for(engine, claims, request.headers.get("x-workspace-id"))

    def manager(claims: Claims, request: Request) -> Any:
        principal = member(claims, request)
        if not principal.can(WorkspaceAction.BILLING_MANAGE):
            raise _refuse(403, "billing_not_permitted", "Only the workspace owner can buy this.")
        return principal

    def plan_now(conn: Any, workspace_id: str, now: float) -> plans.Plan:
        entitlement = stripe_sync.effective_entitlement(conn, workspace_id, now)
        return plans.plan_for(entitlement.plan_id, entitlement.plan_version)

    # Storage add-ons --------------------------------------------------------------------------

    def addon_why_not(conn: Any, workspace_id: str, plan: plans.Plan) -> str | None:
        if not (offers.offer_prices() and _stripe_key()):
            return "addons_not_configured"
        if not plan.storage_from_addon:
            return "storage_comes_with_plan"  # v1 and v2 plans bundle their storage
        if plan.id == "free" or _live_subscription(conn, workspace_id) is None:
            return "paid_plan_required"
        return None

    @app.get("/api/billing/storage-addon")
    def storage_addon(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        principal = member(claims, request)
        workspace_id = principal.workspace.id
        with transaction(engine, workspace_id) as conn:
            cloud_gate.require(conn, principal, offers.ADDON_FLAG, request.app.state.flag_rules)
            now = db_now(conn)
            plan = plan_now(conn, workspace_id, now)
            prices = offers.offer_prices()
            held = offers.held_addon(conn, workspace_id, prices)
            reason = addon_why_not(conn, workspace_id, plan)
            catalogue = offers.public_catalogue()["storage_addons"]
            for entry in catalogue:
                # Stripe's amounts once read (billing.live_prices), else the built-in ones
                for interval in offers.INTERVALS:
                    entry[interval] = live_prices.extra_now(f"{entry['id']}.{interval}")
                entry["yearly_saving"] = offers.yearly_saving_pence(entry["month"], entry["year"])
                entry["on_sale"] = {
                    interval: offers.price_id_for(entry["id"], interval, prices) is not None
                    for interval in offers.INTERVALS
                }
            return {
                "available": reason is None,
                "reason": reason,
                "trial_locker_bytes": plans.TRIAL_LOCKER_BYTES,
                "trial_locker_exports": plans.TRIAL_LOCKER_EXPORTS,
                "addons": catalogue,
                "current": None if held is None else {
                    "id": held.addon.id, "label": held.addon.label, "interval": held.interval,
                    "storage_bytes": held.addon.storage_bytes,
                },
            }

    def change_items(
        request: Request, claims: Claims, idempotency_key: str, choose: Callable[..., Any]
    ) -> dict[str, Any]:
        principal = manager(claims, request)
        workspace_id = principal.workspace.id
        with transaction(engine, workspace_id) as conn:
            cloud_gate.require(conn, principal, offers.ADDON_FLAG, request.app.state.flag_rules)
            now = db_now(conn)
            plan = plan_now(conn, workspace_id, now)
            reason = addon_why_not(conn, workspace_id, plan)
            if reason is not None:
                raise _refuse(409, reason, "Storage add-ons aren't available on this plan now.")
            sub_id = _live_subscription(conn, workspace_id)
            prices = offers.offer_prices()
            held = offers.held_addon(conn, workspace_id, prices)
            items = choose(held, prices)
        if items is None:
            return {"changed": False}
        try:
            sub = _client().update_subscription_items(
                str(sub_id), items, _stripe_idempotency("addon", workspace_id, idempotency_key)
            )
        except StripeRefused as error:
            raise _misconfigured(error) from error
        except StripeUnavailable as error:
            raise HTTPException(
                status_code=503, detail={"code": "billing_temporarily_unavailable"}
            ) from error
        price_map = load_price_map()
        with transaction(engine, workspace_id) as conn:
            now = db_now(conn)
            stripe_sync.upsert_subscription(conn, workspace_id, sub, now, price_map=price_map)
            stripe_sync.recompute_snapshot(conn, workspace_id, price_map, now)
            offers.apply_storage_limit(conn, workspace_id)
            held = offers.held_addon(conn, workspace_id)
        return {"changed": True, "current": None if held is None else held.addon.id}

    @app.put("/api/billing/storage-addon")
    def choose_addon(
        body: AddonRequest,
        request: Request,
        idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        def choose(held: offers.HeldAddon | None, prices: dict) -> dict[str, str] | None:
            price_id = offers.price_id_for(body.addon, body.interval, prices)
            if price_id is None:
                raise _refuse(404, "addon_not_on_sale", "That storage add-on is not on sale.")
            if held is not None and held.price_id == price_id:
                return None
            if held is not None and held.item_id:
                return {"items[0][id]": held.item_id, "items[0][price]": price_id}
            return {"items[0][price]": price_id, "items[0][quantity]": "1"}

        return change_items(request, claims, idempotency_key, choose)

    @app.delete("/api/billing/storage-addon")
    def remove_addon(
        request: Request,
        idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        def choose(held: offers.HeldAddon | None, prices: dict) -> dict[str, str] | None:
            if held is None or not held.item_id:
                return None
            return {"items[0][id]": held.item_id, "items[0][deleted]": "true"}

        return change_items(request, claims, idempotency_key, choose)

    # What was bought, for the page after Checkout (flag `billing.purchase_celebration`) -------

    @app.get("/api/billing/receipt")
    def receipt(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        """The plan the workspace has now, how it is billed, when it renews, and its add-on:
        the receipt summary shown once a payment has settled. Names no card and no amount
        Stripe did not charge."""
        principal = member(claims, request)
        workspace_id = principal.workspace.id
        flag = "billing.purchase_celebration"
        with transaction(engine, workspace_id) as conn:
            cloud_gate.require(conn, principal, flag, request.app.state.flag_rules)
            now = db_now(conn)
            plan = plan_now(conn, workspace_id, now)
            row = conn.execute(
                sa.select(subscriptions.c.price_id, subscriptions.c.current_period_end,
                          subscriptions.c.cancel_at_period_end)
                .where(subscriptions.c.workspace_id == workspace_id,
                       subscriptions.c.status.in_(("active", "trialing", "past_due")))
                .order_by(subscriptions.c.updated_at.desc())
                .limit(1)
            ).first()
            held = offers.held_addon(conn, workspace_id)
            pass_state = party_pass.look(conn, workspace_id, now)
        price = load_price_map().get(row.price_id or "") if row is not None else None
        return {
            "plan": plan.id,
            "plan_label": plan.label,
            "interval": None if price is None else price.interval,
            "renews_at": None if row is None or row.cancel_at_period_end
            else row.current_period_end,
            "ends_at": row.current_period_end if row is not None and row.cancel_at_period_end
            else None,
            "addon": None if held is None else {"id": held.addon.id, "label": held.addon.label,
                                                "interval": held.interval},
            "party_pass": party_pass.public(pass_state),
        }

    # The Party Night Pass -------------------------------------------------------------------

    def pass_why_not(conn: Any, workspace_id: str, plan: plans.Plan, now: float) -> str | None:
        consent = os.environ.get("SELECTA_CHECKOUT_CONSENT_VERSION", "").strip()
        if not (offers.price_id_for(offers.PARTY_PASS.id) and consent and _stripe_key()):
            return "pass_not_configured"
        if plan.id not in offers.PARTY_PASS.for_plans:
            return "pass_not_needed"  # Pro rooms have no monthly limit
        held = party_pass.look(conn, workspace_id, now)
        if held is not None and held.state in (party_pass.READY, party_pass.IN_USE):
            return "pass_in_hand"
        return None

    @app.get("/api/billing/party-pass")
    def pass_view(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        principal = member(claims, request)
        workspace_id = principal.workspace.id
        with transaction(engine, workspace_id) as conn:
            cloud_gate.require(conn, principal, offers.PASS_FLAG, request.app.state.flag_rules)
            now = db_now(conn)
            plan = plan_now(conn, workspace_id, now)
            reason = pass_why_not(conn, workspace_id, plan, now)
            return {
                "available": reason is None,
                "reason": reason,
                "consent_version": os.environ.get("SELECTA_CHECKOUT_CONSENT_VERSION", "").strip(),
                "price": live_prices.extra_now(offers.PARTY_PASS.id),
                "hours": offers.PARTY_PASS.hours,
                "room": {
                    "max_guests": plans.plan_for(offers.PARTY_PASS.room_plan).rooms.max_guests,
                    "max_hours": plans.plan_for(offers.PARTY_PASS.room_plan).rooms.max_hours,
                },
                "pass": party_pass.public(party_pass.look(conn, workspace_id, now)),
            }

    @app.post("/api/billing/party-pass/checkout")
    def pass_checkout(
        body: PassCheckoutRequest,
        request: Request,
        idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=255),
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        if not (body.accepted_terms and body.requested_immediate_access
                and body.acknowledged_cancellation_right):
            raise _refuse(400, "consent_required", "Tick each box to agree first.")
        origin = next(
            (item for item in allowed_origins if request.headers.get("origin") == item), None
        )
        if origin is None:
            raise _refuse(400, "untrusted_origin", "This page may not start a payment.")
        principal = manager(claims, request)
        workspace_id = principal.workspace.id
        customer_of = sa.select(stripe_customers.c.stripe_customer_id).where(
            stripe_customers.c.workspace_id == workspace_id
        )
        with transaction(engine, workspace_id) as conn:
            cloud_gate.require(conn, principal, offers.PASS_FLAG, request.app.state.flag_rules)
            now = db_now(conn)
            reason = pass_why_not(conn, workspace_id, plan_now(conn, workspace_id, now), now)
            wording = os.environ.get("SELECTA_CHECKOUT_CONSENT_VERSION", "").strip()
            if reason == "pass_not_configured":
                raise _refuse(503, reason, "The Party Night Pass isn't on sale on this site.")
            if not hmac.compare_digest(body.consent_version, wording):
                raise _refuse(409, "consent_version_changed",
                              "The terms have changed. Read them again.")
            if reason == "pass_not_needed":
                raise _refuse(409, reason, "Pro rooms have no monthly limit, so no pass is needed.")
            if reason == "pass_in_hand":
                raise _refuse(409, reason, "You already have a Party Night Pass to use.")
            customer_id = conn.execute(customer_of).scalar_one_or_none()
        price_id = str(offers.price_id_for(offers.PARTY_PASS.id))
        client = _client()
        # As in the plan checkout, no transaction is held open across a call to Stripe.
        try:
            if customer_id is None:
                customer = client.create_customer(
                    workspace_id=workspace_id,
                    idempotency_key=f"selecta-customer-{workspace_id}",
                    email=principal.user.email,
                )
                with transaction(engine, workspace_id) as conn:
                    insert_ignore(
                        conn, stripe_customers,
                        {"workspace_id": workspace_id, "stripe_customer_id": customer["id"],
                         "created_at": db_now(conn)},
                        ["workspace_id"],
                    )
                    customer_id = conn.execute(customer_of).scalar_one()
            session = client.create_pass_session(
                workspace_id=workspace_id,
                customer_id=customer_id,
                price_id=price_id,
                consent_version=wording,
                success_url=origin
                + "/account/billing?pass=success&session_id={CHECKOUT_SESSION_ID}",
                cancel_url=origin + "/account/billing?pass=cancelled",
                idempotency_key=_stripe_idempotency("party-pass", workspace_id, idempotency_key),
            )
        except StripeRefused as error:
            raise _misconfigured(error) from error
        except StripeUnavailable as error:
            raise HTTPException(
                status_code=503, detail={"code": "billing_temporarily_unavailable"}
            ) from error
        return {"url": session["url"], "session_id": session["id"]}


__all__ = ["AddonRequest", "OfferStripeClient", "PassCheckoutRequest", "install_routes"]
