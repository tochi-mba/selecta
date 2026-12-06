"""The principal a Cloud route acts as, refused when it may not take the route's action.

Routes are given `principal_for(engine, claims, workspace_id)` by the app; this asks it for the
request's `X-Workspace-ID` and answers 403 `not_allowed` when that principal's role lacks the
action, the check every workspace route starts with.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request


def allowed_principal(principal_for: Callable[..., Any], engine: Any, request: Request,
                      claims: Any, action: Any) -> Any:
    principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
    if not principal.can(action):
        raise HTTPException(status_code=403, detail={"code": "not_allowed"})
    return principal
