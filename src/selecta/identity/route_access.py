"""Who is calling a Cloud route, and the refusals every workspace route starts with.

Routes are given `principal_for(engine, claims, workspace_id)` by the app. These helpers ask it
for the request's workspace (`X-Workspace-ID`, unless the route names one) so no route reads the
header itself:

- `principal_of`: the caller, with no permission check;
- `allowed_principal`: the caller, refused with 403 (`not_allowed` unless the route names its
  own code) when their role lacks the action;
- `business_principal`: the caller in a business workspace, refused with 404 `not_found`
  otherwise, so a personal workspace cannot tell a business route exists.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request

NOT_FOUND = {"code": "not_found"}


def principal_of(principal_for: Callable[..., Any], engine: Any, request: Request, claims: Any,
                 workspace_id: str | None = None) -> Any:
    """The caller in `workspace_id`, else in the request's `X-Workspace-ID` workspace."""
    return principal_for(engine, claims, workspace_id or request.headers.get("x-workspace-id"))


def allowed_principal(principal_for: Callable[..., Any], engine: Any, request: Request,
                      claims: Any, action: Any, *, refusal: str = "not_allowed",
                      message: str | None = None) -> Any:
    """The caller, refused with 403 `refusal` (and `message` when given) unless their role may
    take `action`."""
    principal = principal_of(principal_for, engine, request, claims)
    if not principal.can(action):
        detail = {"code": refusal} if message is None else {"code": refusal, "message": message}
        raise HTTPException(status_code=403, detail=detail)
    return principal


def business_principal(principal_for: Callable[..., Any], engine: Any, request: Request,
                       claims: Any, workspace_id: str | None = None) -> Any:
    """The caller in a business workspace, else 404 `not_found`."""
    found = principal_of(principal_for, engine, request, claims, workspace_id)
    if found.workspace.kind != "business":
        raise HTTPException(status_code=404, detail=dict(NOT_FOUND))
    return found


def role_name(principal: Any) -> str:
    """The caller's workspace role as its plain name ("owner", "admin", ...)."""
    role = principal.workspace_role
    return str(getattr(role, "value", role))
