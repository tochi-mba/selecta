"""What one Cloud request has already learnt about its signed-in account, so it is read once.

The account middleware (`api_cloud.account_feature_flags`) resolves the principal and reads the
account's plan, rules and flag choices on every signed-in request. Routes then asked again: the
principal two or three times (users, session revocations, workspaces and staff roles, each in
its own transaction) and the plan and choices once more for a route that gates itself. Both are
kept here for the rest of the request (T-20261130-252a) and reused:

- the principal is reused only for the same verified claims object and the same workspace
  header, and a suspended account is still refused wherever the route asks for that
  (`identity.routes.principal_or_refusal` applies it again);
- the account reading (plan, rules snapshot, flag choices) is reused only by a request that
  only reads (GET or HEAD), so a route that changes a plan or a choice and then decides again
  always reads what it wrote.

Nothing here outlives the request: the middleware sets both inside `kept` and resets them on
the way out. Outside a Cloud request every lookup misses and callers read as before.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

# The HTTP method of the request being handled, set by `RequestMethodMiddleware` below.
REQUEST_METHOD: ContextVar[str | None] = ContextVar("selecta_request_method", default=None)
# Methods that only read. A suspended account may use these and nothing else.
SAFE_METHODS = frozenset({"GET", "HEAD"})

_PRINCIPAL: ContextVar[tuple[Any, str | None, Any] | None] = ContextVar(
    "selecta_request_principal", default=None
)
_ACCOUNT_READ: ContextVar[tuple[tuple[str, str], Any] | None] = ContextVar(
    "selecta_request_account_read", default=None
)


class RequestMethodMiddleware:
    """Record the request's HTTP method for the account check (see `identity.routes`)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = REQUEST_METHOD.set(scope["method"])
        try:
            await self.app(scope, receive, send)
        finally:
            REQUEST_METHOD.reset(token)


def request_method() -> str | None:
    """The method of the request being handled, or None outside a request."""
    return REQUEST_METHOD.get()


def reads_only() -> bool:
    """Whether the request being handled only reads (GET or HEAD)."""
    return request_method() in SAFE_METHODS


@contextmanager
def kept(
    claims: Any = None,
    workspace_id: str | None = None,
    principal: Any = None,
    account_read: Any = None,
) -> Iterator[None]:
    """Keep the middleware's principal (resolved with suspended accounts allowed) and its
    account reading for the rest of the request. None of either keeps nothing."""
    principal_token = _PRINCIPAL.set(
        (claims, workspace_id, principal) if principal is not None else None
    )
    read_token = _ACCOUNT_READ.set(
        ((principal.workspace.id, principal.user.id), account_read)
        if principal is not None and account_read is not None
        else None
    )
    try:
        yield
    finally:
        _ACCOUNT_READ.reset(read_token)
        _PRINCIPAL.reset(principal_token)


def principal_for(claims: Any, workspace_id: str | None) -> Any:
    """The principal already resolved for these exact claims and workspace, or None."""
    held = _PRINCIPAL.get()
    if held is None:
        return None
    held_claims, held_workspace, principal = held
    if held_claims is not claims or held_workspace != workspace_id:
        return None
    return principal


def account_read_for(principal: Any) -> Any:
    """The account reading already made for this principal in a request that only reads, or
    None (another account, a write, or outside a request)."""
    held = _ACCOUNT_READ.get()
    if held is None or not reads_only():
        return None
    key, account_read = held
    if key != (principal.workspace.id, principal.user.id):
        return None
    return account_read


__all__ = [
    "REQUEST_METHOD",
    "SAFE_METHODS",
    "RequestMethodMiddleware",
    "account_read_for",
    "kept",
    "principal_for",
    "reads_only",
    "request_method",
]
