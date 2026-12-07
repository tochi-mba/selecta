"""Floats in JSON, where NaN and the infinities have no spelling: a finite float is written as
itself and any other as `{"$type": "float", "value": "nan"}`. Render scripts
(`render/script_json`) and repair rules (`planner_core/repair`) both write numbers so."""

from __future__ import annotations

import math
from typing import Any

TAG = "$type"


def number(value: float) -> float | dict:
    value = float(value)
    if math.isfinite(value):
        return value
    return {TAG: "float", "value": repr(value)}


def read_number(value: Any) -> float:
    if isinstance(value, dict) and value.get(TAG) == "float":
        return float(value["value"])
    return float(value)
