"""A short memory of each signed-in caller's rollout cohort, for the Cloud API's request metric.

A self-gated route (rooms and playback heartbeats, device polling) is refused or allowed by its
own handler, so the account middleware in `api_cloud` only needs the metrics cohort for it.
Deciding that cohort costs a principal lookup and a transaction, which such routes previously
never paid, so the answer is remembered briefly per credential pair. Gated routes never use this:
`cloud_gate.require` still runs on every request, keeping the 5 s kill-switch contract.
"""

from __future__ import annotations

import hashlib
import time


def cohort_key(authorization: str, workspace_id: str | None) -> tuple[str, str]:
    """Build a cache key without retaining raw bearer tokens in process memory."""
    digest = hashlib.sha256(authorization.encode("utf-8")).hexdigest() if authorization else ""
    return (digest, workspace_id or "")


class CohortCache:
    def __init__(self, ttl: float = 30.0, limit: int = 4096) -> None:
        self.ttl = ttl
        self.limit = limit
        self._kept: dict[tuple[str, str], tuple[str, float]] = {}

    @staticmethod
    def _norm(key: tuple[str, str]) -> tuple[str, str]:
        return cohort_key(key[0], key[1])

    def get(self, key: tuple[str, str]) -> str | None:
        kept = self._kept.get(self._norm(key))
        if kept is None or time.monotonic() - kept[1] >= self.ttl:
            return None
        return kept[0]

    def put(self, key: tuple[str, str], cohort: str) -> None:
        if len(self._kept) > self.limit:
            now = time.monotonic()
            for stale in [k for k, (_, at) in self._kept.items() if now - at >= self.ttl]:
                self._kept.pop(stale, None)
            if len(self._kept) > self.limit:
                self._kept.clear()
        self._kept[self._norm(key)] = (cohort, time.monotonic())


__all__ = ["CohortCache", "cohort_key"]
