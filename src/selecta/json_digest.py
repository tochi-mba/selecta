"""The input hash a worker publishes its output under, and every lookup that finds it.

SHA-256 of `json.dumps(payload, sort_keys=True)`: the analysis, seam, studio and proxy hashes
the engine workers write and the Cloud reads back. The bytes must never change, or every stored
hash stops matching. Standard library only, so workers and the upload child can import it.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def json_digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
