"""Console-wide settings held in the database, with history and roll back (07b, T-20261124-a859).

Each setting is declared here with its default, the permission that changes it, and the
environment variable that also sets it, if any. Every value it has had is a row in
`platform_settings`; the newest row of a key is its value now, and rolling back writes an older
value again as a new row, so nothing is lost. A value of None means "the default": the
environment variable when it is set, else the code's own default.

Which wins: a value staff set here wins over the environment variable, so a change needs no
deploy; clearing it hands back to the variable. The console says which one applies.

Settings, behind `admin.platform_settings` (off: every reader gets the environment variable or
the default, and the rows stay):

- `support.email`: the support address members see (the web app's Help links, account recovery
  words), read through the public `GET /api/support-contact`; `platform.incidents.manage`.
- `allowance.<plan>.<kind>`: a plan's daily or monthly allowance for every account on it (song
  analyses, transition rendering, work done ahead, mix files), read by `usage.allowances` after
  an account's own limit (`admin.account_limits`); `billing.overrides.approve`.

The rest of the title (Lucy allowances, rate limits, room defaults, session length) is to-do
T-20261206-4b65.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.admin import safety
from selecta.admin.settings_schema import platform_settings
from selecta.authz.check import Actor, authorize
from selecta.persistence import db_now, new_id

FLAG = "admin.platform_settings"
SUPPORT_EMAIL = "support.email"
SUPPORT_DEFAULT = "support@selectadj.app"
SUPPORT_ENV = "SELECTA_SUPPORT_EMAIL"
ALLOWANCE_KINDS = {
    "analysis_song": "Song analyses a day",
    "transition_cpu_seconds": "Transition rendering a day, seconds",
    "speculative_cpu_seconds": "Work done ahead a day, seconds",
    "export": "Mix files a month",
}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CACHE_S = 30.0


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    permission: str
    action: str
    env: str | None = None
    kind: str = "text"  # text or number


def _plans() -> tuple[str, ...]:
    from selecta.billing import plans

    return tuple(plans.PLAN_IDS)


def registry() -> dict[str, Setting]:
    out = {SUPPORT_EMAIL: Setting(SUPPORT_EMAIL, "Support address members see",
                                  "platform.incidents.manage", "setting.support", SUPPORT_ENV)}
    for plan in _plans():
        for kind, label in ALLOWANCE_KINDS.items():
            key = f"allowance.{plan}.{kind}"
            out[key] = Setting(key, f"{plan.title()}: {label}", "billing.overrides.approve",
                               "setting.plan_limit", kind="number")
    return out


def enabled() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG)


def _default(key: str) -> Any:
    if key == SUPPORT_EMAIL:
        return SUPPORT_DEFAULT
    _, plan, kind = key.split(".", 2)
    from selecta.billing import plans
    from selecta.usage import allowances

    return allowances.limit_for(plans.plan_for(plan), kind)


def _newest(conn: Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(sa.select(platform_settings).order_by(
        platform_settings.c.created_at.desc(), platform_settings.c.id)).mappings()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        out.setdefault(row["key"], dict(row))
    return out


_cache: dict[str, Any] = {"at": -1e18, "values": {}}


def _values(conn: Connection) -> dict[str, Any]:
    """Every setting staff set now (key to value, None left out), read at most every 30 s."""
    clock = time.monotonic()
    if clock - _cache["at"] > CACHE_S:
        values = {}
        for key, row in _newest(conn).items():
            value = (row["value"] or {}).get("value")
            if value is not None:
                values[key] = value
        _cache.update(at=clock, values=values)
    return _cache["values"]


def forget() -> None:
    _cache.update(at=-1e18, values={})


def support_email(conn: Connection) -> str:
    """The support address now: staff's when set (and the flag on), else the variable, else the
    default."""
    if enabled():
        value = _values(conn).get(SUPPORT_EMAIL)
        if isinstance(value, str) and value:
            return value
    return os.environ.get(SUPPORT_ENV, "").strip() or SUPPORT_DEFAULT


def plan_allowance(conn: Connection, workspace_id: str, kind: str) -> float | None:
    """A plan-wide allowance staff set for this workspace's plan, or None when there is none."""
    if kind not in ALLOWANCE_KINDS or not enabled():
        return None
    values = _values(conn)
    if not any(key.startswith("allowance.") for key in values):
        return None
    from selecta.billing import stripe_sync

    plan_id = stripe_sync.effective_entitlement(conn, workspace_id).plan_id
    value = values.get(f"allowance.{plan_id}.{kind}")
    return None if value is None else float(value)


def _state(conn: Connection, setting: Setting, newest: dict[str, Any] | None,
           history: list[dict[str, Any]]) -> dict[str, Any]:
    stored = (newest["value"] or {}).get("value") if newest else None
    env_value = os.environ.get(setting.env, "").strip() if setting.env else ""
    default = _default(setting.key)
    on = enabled()
    if stored is not None and on:
        applies, source = stored, "set here"
    elif env_value:
        applies, source = env_value, f"the {setting.env} variable"
    else:
        applies, source = default, "the default in the code"
    return {"key": setting.key, "label": setting.label, "kind": setting.kind,
            "permission": setting.permission, "env": setting.env, "env_set": bool(env_value),
            "default": default, "value": stored, "applies": applies, "source": source,
            "version": safety.version_of(setting.key, newest["id"] if newest else None),
            "history": history}


def _json(row) -> dict[str, Any]:
    return {"id": row["id"], "value": (row["value"] or {}).get("value"), "reason": row["reason"],
            "actor": row["actor"], "created_at": float(row["created_at"])}


def settings(conn: Connection, actor: Actor) -> dict[str, Any]:
    """Every setting with its value, default, what applies and why, and its last changes."""
    authorize(conn, actor, "platform.dashboard.read")
    rows = conn.execute(sa.select(platform_settings).order_by(
        platform_settings.c.created_at.desc(), platform_settings.c.id).limit(500)).mappings().all()
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault(row["key"], []).append(_json(row))
    newest = _newest(conn)
    return {"enabled": enabled(),
            "settings": [_state(conn, setting, newest.get(key), by_key.get(key, [])[:20])
                         for key, setting in registry().items()]}


def _check(setting: Setting, value: Any) -> Any:
    if value is None:
        return None
    if setting.key == SUPPORT_EMAIL:
        text = str(value).strip()
        if not EMAIL.match(text) or len(text) > 254:
            raise ValueError("The support address is one email address.")
        return text
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{setting.label} is a number.") from None
    if not 0 <= number <= 1_000_000:
        raise ValueError(f"{setting.label} is between 0 and 1,000,000.")
    return number


def _allowed(conn: Connection, actor: Actor, key: str) -> Setting:
    """The setting, once the actor may change it. A key that doesn't exist is refused against
    every setting's permission first, so only staff who may change settings learn it's missing."""
    known = registry()
    setting = known.get(key)
    if setting is None:
        for permission in sorted({one.permission for one in known.values()}):
            authorize(conn, actor, permission)
        raise LookupError(f"There's no setting {key!r}.")
    authorize(conn, actor, setting.permission)
    return setting


def set_setting(conn: Connection, actor: Actor, key: str, *, value: Any, reason: str,
                intent: safety.Intent, rolled_back_from: str | None = None) -> dict[str, Any]:
    """Write a new value (None hands back to the variable or default), audited."""
    setting = _allowed(conn, actor, key)
    if not reason.strip():
        raise ValueError("Every admin command needs a reason.")
    checked = _check(setting, value)
    newest = _newest(conn).get(key)
    safety.guard(conn, actor, setting.action, intent,
                 current_version=safety.version_of(key, newest["id"] if newest else None))
    before = (newest["value"] or {}).get("value") if newest else None
    conn.execute(platform_settings.insert().values(
        id=new_id(), key=key, value={"value": checked}, reason=reason.strip(),
        actor=actor.user_id, created_at=db_now(conn)))
    forget()
    safety.record(conn, actor, setting.action, resource_type="platform_setting", resource_id=key,
                  workspace_id=None, reason=reason.strip(), before=before, after=checked,
                  rolled_back_from=rolled_back_from)
    return settings(conn, actor)


def roll_back(conn: Connection, actor: Actor, key: str, *, to: str, reason: str,
              intent: safety.Intent) -> dict[str, Any]:
    """Write the value an earlier row had as the newest value."""
    _allowed(conn, actor, key)
    row = conn.execute(sa.select(platform_settings).where(
        platform_settings.c.id == to, platform_settings.c.key == key)).mappings().first()
    if row is None:
        raise LookupError(f"{key} has no earlier value {to!r}.")
    return set_setting(conn, actor, key, value=(row["value"] or {}).get("value"),
                       reason=reason, intent=intent, rolled_back_from=to)


__all__ = ["FLAG", "SUPPORT_EMAIL", "plan_allowance", "registry", "roll_back", "set_setting",
           "settings", "support_email"]
