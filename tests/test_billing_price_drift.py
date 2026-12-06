"""The plan price drift line on the staff overview, and its alert (T-20261129-91ed)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cloud_admin_kit import make_world

from selecta import maintain_hosted
from selecta.admin import alerts
from selecta.billing import live_prices, price_drift
from selecta.billing.live_prices import LivePrices


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_alert_waits_an_hour_then_comes_once_a_day(cloud_engine):
    clock, shown = Clock(), {"list": live_prices.catalogue("stripe_unavailable")}
    watch = price_drift.Watch(cloud_engine, clock=clock, prices=lambda: shown["list"])
    assert watch() is None and watch.since == 1000.0
    clock.now += price_drift.STANDS_S - 1
    assert watch() is None
    clock.now += 2
    assert watch() == price_drift.KIND
    with cloud_engine.connect() as conn:
        (raised,) = alerts.recent(conn, kind=price_drift.KIND)
    assert raised.summary.startswith("Plan prices, for 60 minutes: The site is showing")
    clock.now += price_drift.EVERY_S
    assert watch() is None  # raised in the last day already
    # the line going away starts the hour again
    shown["list"] = live_prices.catalogue("flag_off")
    assert watch() is None and watch.since is None


def test_the_overview_carries_the_line(cloud_engine):
    world = make_world(cloud_engine, staff=("owner",))
    try:
        live_prices.use(LivePrices(enabled=lambda: True, client=lambda: None, background=False))
        body = world.get("/api/admin/overview").json()
        assert body["price_note"].startswith("The site is showing the built-in plan prices")
        live_prices.use(LivePrices(enabled=lambda: False, background=False))
        assert world.get("/api/admin/overview").json()["price_note"] is None
    finally:
        live_prices.use(None)
        world.http.__exit__(None, None, None)


@pytest.mark.parametrize("env, registered", [
    ({}, False), ({"SELECTA_STRIPE_SECRET_KEY": "x"}, True)])
def test_the_task_needs_stripe(cloud_engine, env, registered, monkeypatch):
    monkeypatch.setattr("selecta.billing.stripe_sync.load_price_map", lambda: {"price": "x"})
    plan = SimpleNamespace(tasks=[], disabled={})
    maintain_hosted.add_tasks(cloud_engine, env, plan)
    names = [task.name for task in plan.tasks]
    assert (price_drift.TASK_NAME in names) is registered
    assert ("price_drift" in plan.disabled) is not registered
