"""Hosted-mode tasks for `selecta maintain` (kept out of `maintain.py`, which is near its size).

- `derived_gc` (hourly): derived files no row or live job names, and playback files unused for
  30 days (`storage.derived_gc`); dry unless `cloud.derived_gc` is on. Needs the R2 settings.
- `operator_alerts` (every minute): mails the operator address about stuck queues, a gateway
  down, a failing autoscaler and a spend ceiling (`notify.operator_alerts`). Always registered,
  so the console learns whether an address is set.
- `service_health` (every minute): raises the Service health alerts (memory, slow requests,
  restarts, browsers unreachable) and drops old service health rows
  (`admin.service_health_rules`).
- `upload_checks` (every minute): settles uploads a worker was checking whose check job is over
  without its answer applied (`storage.upload_checks.sweep_unfinished`), so a refused file's
  storage is released even with no page open. Needs the R2 settings.
- `harmonic_sweep` (every 20 seconds): the accounts' harmonic sweeps, a bounded run in a thread of
  its own (`engine_store.harmonic_background`, `cloud.harmonic_background`). Needs the R2
  settings, where the songs' measured arrays are kept.
- `name_from_tags` (every 10 minutes): queues a `song.tags` job for each song uploaded before its
  tags were read, at most 200 a run, while `storage.name_from_tags` is on
  (`storage.name_from_tags`). Needs the R2 settings, where the originals are.
- `price_drift` (every 5 minutes): a `billing.price_drift` platform alert once the plan price
  drift line (`billing.live_prices.drift_line`) has stood for an hour, at most once a day
  (`billing.price_drift`). Needs the Stripe key and `SELECTA_STRIPE_PRICES`.
- `lucy_retention` (daily): Lucy conversations unused for 24 months, removed while
  `lucy.conversation_retention` is on and only counted while it is off
  (`lucy.conversation_retention`).
- `catalog_lookups` (every 15 seconds): the `catalog.lookup` jobs, which need the database and
  the server's storage and so are never a fleet worker's (`catalog.server_lookups`), a bounded
  run in a thread of its own. Needs the R2 settings, where the covers are kept.
"""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy.engine import Engine

R2_ENV = ("SELECTA_R2_ACCOUNT_ID", "SELECTA_R2_ACCESS_KEY_ID", "SELECTA_R2_SECRET_ACCESS_KEY")


def _flag_on(flag_id: str) -> bool:
    from selecta import flags

    return flags.on_if_known(flag_id)


def add_tasks(engine: Engine, env: Mapping[str, str], plan) -> None:
    from selecta.admin import service_health_rules
    from selecta.notify import operator_alerts

    plan.tasks.append(operator_alerts.task(engine, env))
    plan.tasks.append(service_health_rules.task(engine))
    from selecta.lucy import conversation_retention

    plan.tasks.append(conversation_retention.task(engine))
    from selecta.billing.stripe_sync import load_price_map

    if env.get("SELECTA_STRIPE_SECRET_KEY", "").strip() and load_price_map():
        from selecta.billing import price_drift

        plan.tasks.append(price_drift.task(engine))
    else:
        plan.disabled["price_drift"] = "set SELECTA_STRIPE_SECRET_KEY and SELECTA_STRIPE_PRICES"
    if not all(env.get(name, "").strip() for name in R2_ENV):
        for name in ("derived_gc", "upload_checks", "harmonic_sweep", "name_from_tags",
                     "catalog_lookups"):
            plan.disabled[name] = "set " + ", ".join(R2_ENV)
        return
    from selecta.engine_store import harmonic_background
    from selecta.storage import api as storage_api
    from selecta.storage import derived_gc, upload_checks
    from selecta.storage.artifacts import R2ArtifactStore
    from selecta.work.maintenance import Task

    collector = derived_gc.Collector(
        engine, storage_api.r2_client, storage_api.buckets().derived,
        dry_run=lambda: not _flag_on(derived_gc.FLAG))
    plan.tasks.append(Task(derived_gc.TASK_NAME, derived_gc.EVERY_S, collector))

    stores: list = []

    def store():
        if not stores:
            from selecta.admin.state import DbWorkControls
            from selecta.business.weight import business_policy
            from selecta.flags.rules import RulesCache
            from selecta.work.cloud_ports import CloudJobEntitlements, CloudJobFlags
            from selecta.work.store import JobStore

            # the flag port also gives each claimed lookup its workspace's flag answers
            stores.append(JobStore(engine, business_policy(),
                                   entitlements=CloudJobEntitlements(engine),
                                   flags=CloudJobFlags(engine, RulesCache(engine, max_age=30.0)),
                                   controls=DbWorkControls()))
        return stores[0]

    def analyse(workspace_id: str, asset_id: str) -> None:
        upload_checks.analyse_accepted(engine, store(), workspace_id, asset_id)

    def settle_checks(_fence) -> object:
        client = storage_api.r2_client()
        try:
            return upload_checks.sweep_unfinished(engine, storage_api.uploads_for(client),
                                                  on_kept=analyse)
        finally:
            getattr(client, "close", lambda: None)()

    plan.tasks.append(Task("upload_checks", 60.0, settle_checks))
    from selecta.storage import name_from_tags

    plan.tasks.append(Task("name_from_tags", name_from_tags.EVERY_S, lambda _fence: (
        name_from_tags.ask(engine, store()) if _flag_on(name_from_tags.FLAG) else 0)))
    plan.tasks.append(harmonic_background.task(
        engine, lambda: R2ArtifactStore(storage_api.r2_client(), storage_api.buckets())))
    from selecta.catalog import server_lookups

    plan.tasks.append(server_lookups.task(engine, store))


__all__ = ["add_tasks"]
