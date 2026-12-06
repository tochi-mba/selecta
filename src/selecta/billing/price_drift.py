"""Plan price drift for staff: the overview's line and its alert (T-20261129-91ed).

`live_prices.drift_line` is one plain line when what the site shows is not the built-in
catalogue, or when live prices are on and Stripe could not be read. It used to show only inside
one customer's Stripe section, so nobody saw it unless they opened a customer. Now:

- the console's overview shows it (`overview_line`), from what this process has in memory, so
  the overview never waits for Stripe;
- the maintenance task `price_drift` (every 5 minutes, `maintain_hosted`) raises a
  `billing.price_drift` platform alert once a line has stood for an hour, and at most once a day
  while it stands. The hour is counted in the leader's memory, so a new leader counts from its
  own first reading; the day is counted from the alerts table, so a new leader does not repeat
  an alert raised in the last day.

Both go with `billing.live_prices`: off, `drift_line` has nothing to say, so there is no line on
the overview and no alert.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta.billing import live_prices
from selecta.persistence import db_now, transaction

KIND = "billing.price_drift"
TASK_NAME = "price_drift"
EVERY_S = 300.0
STANDS_S = 3600.0
ALERT_EVERY_S = 86_400.0


def overview_line() -> str | None:
    """The line for the overview: what is in memory now, never a wait for Stripe (with nothing
    read yet the list is pending and there is no line)."""
    return live_prices.drift_line(live_prices.current())


class Watch:
    """The `price_drift` task: when the line first appeared, and the alert once it stood an hour."""

    def __init__(self, engine: Engine, *, clock: Callable[[], float] = time.monotonic,
                 prices: Callable[[], live_prices.PriceList] = live_prices.current) -> None:
        self.engine = engine
        self.clock = clock
        self.prices = prices
        self.since: float | None = None

    def __call__(self, _fence: object = None) -> str | None:
        """Returns the alert kind when it raised one."""
        line = live_prices.drift_line(self.prices())
        now = self.clock()
        if not line:
            self.since = None
            return None
        if self.since is None:
            self.since = now
        if now - self.since < STANDS_S:
            return None
        from selecta.admin import alerts
        from selecta.admin.schema import platform_alerts

        with transaction(self.engine) as conn:
            moment = db_now(conn)
            raised = conn.execute(sa.select(sa.func.count()).select_from(platform_alerts).where(
                platform_alerts.c.kind == KIND,
                platform_alerts.c.created_at >= moment - ALERT_EVERY_S)).scalar_one()
            if raised:
                return None
            minutes = int((now - self.since) // 60)
            alerts.raise_alert(conn, KIND, f"Plan prices, for {minutes} minutes: {line}",
                               metadata={"minutes": minutes})
        return KIND


def task(engine: Engine):
    """The maintenance leader's `price_drift` task."""
    from selecta.work.maintenance import Task

    return Task(TASK_NAME, EVERY_S, Watch(engine))


__all__ = ["ALERT_EVERY_S", "EVERY_S", "KIND", "STANDS_S", "TASK_NAME", "Watch", "overview_line",
           "task"]
