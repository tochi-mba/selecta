"""Lucy's Anthropic access through workload identity federation instead of a long-lived key.

Render's managed OIDC (render.com/docs/oidc) gives each service a short-lived identity token
and, once `ANTHROPIC_FEDERATION_RULE_ID` is set on the service, writes its path to
`ANTHROPIC_IDENTITY_TOKEN_FILE` at deploy. The Anthropic SDK trades that token for a short-lived
access token and refreshes it itself (platform.claude.com/docs/en/manage-claude/
workload-identity-federation), so a client built with no key federates.

A set `ANTHROPIC_API_KEY` still wins, as it does inside the SDK. Moving over is: set the
federation ids, redeploy, check Lucy's start-up self-check (`lucy/cloud_health.py`) and the
staff console's System page, then remove the key. The flag `lucy.oidc` switches federation
off without new code.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping

from selecta import flags

FLAG = "lucy.oidc"
KEY_REF = "env:ANTHROPIC_API_KEY"
# Stands in for a key inside Selecta so "no key" checks pass; never sent to Anthropic.
FEDERATED = "federated:anthropic"
NEEDED = ("ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID",
          "ANTHROPIC_SERVICE_ACCOUNT_ID")
TOKEN = ("ANTHROPIC_IDENTITY_TOKEN_FILE", "ANTHROPIC_IDENTITY_TOKEN")


def _set(env: Mapping[str, str], name: str) -> bool:
    return bool(env.get(name, "").strip())


def ready(env: Mapping[str, str] | None = None) -> bool:
    """Whether this process can reach Anthropic through federation: the flag is on, the three
    ids are set and the host has given an identity token."""
    env = os.environ if env is None else env
    if not flags.on_if_known(FLAG, build_only=True):
        return False
    return all(_set(env, name) for name in NEEDED) and any(_set(env, name) for name in TOKEN)


def secret(secret_ref: str | None, lookup: Callable[[str], str | None]) -> str | None:
    """The deployment's key, or `FEDERATED` when the Anthropic key is unset and federation is
    ready; None when neither is there."""
    key = lookup(secret_ref) if secret_ref else None
    if key:
        return key
    if secret_ref == KEY_REF and ready():
        return FEDERATED
    return None


def client_args(key: str, workspace: str) -> dict[str, object]:
    """The Anthropic client's credential arguments. A federated client gets none, so the SDK
    reads the federation settings itself; its token already names the workspace, so the
    workspace header is only sent with a key."""
    if key == FEDERATED:
        return {"default_headers": None}
    return {"api_key": key,
            "default_headers": {"anthropic-workspace-id": workspace} if workspace else None}


def configured(env: Mapping[str, str] | None = None) -> bool:
    """Whether the key or the federation settings are present, for the System page."""
    env = os.environ if env is None else env
    return _set(env, "ANTHROPIC_API_KEY") or ready(env)
