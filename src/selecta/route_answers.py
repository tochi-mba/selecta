"""Answers the Desktop's routes and their Cloud mirrors (`cloud_brain`) give word for word.

The Cloud brain answers the Desktop's own mix and request routes for an account, so a page
reads one shape from both. Where the two answer the same thing, the answer lives here once.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from selecta import mix


def mix_changed(_request: Request, _problem: Exception) -> JSONResponse:
    """409 `mix_changed`: the mix moved on while a route worked, so it did nothing."""
    return JSONResponse(
        {"detail": "This mix has just changed, so nothing was done.", "code": "mix_changed"},
        status_code=409,
    )


def request_snapshot(mixes: Any, body: Any) -> tuple[list[tuple], int]:
    """The mix's items and the first position a request may change, as the device last saw them
    (`body`: its order, position, phase and seconds left), or 409 when the mix moved on, isn't
    playing, or the next handover is too close to change."""
    items = mix._items(mixes)
    order = [item[0] for item in items]
    if order != body.order or not 0 <= body.position < len(order):
        raise HTTPException(409, "The mix changed. Reconsidering requests.")
    if body.phase not in {"playing", "paused"}:
        raise HTTPException(409, "Requests wait until a mix is playing or paused.")
    if not np.isfinite(body.seconds_left) or body.seconds_left < 8:
        raise HTTPException(409, "The next handover is too close. Waiting for a safe place.")
    return items, min(body.position + 1, len(order) - 1)
