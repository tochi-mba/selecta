"""Whether a hosted seam may split stems (`cloud.hosted_stems`), as the server and worker agree.

A hosted seam's planner places a take before it knows which bars two songs share, so the worker
splits those stretches itself with Spleeter, as the Desktop splits them with Demucs
(`workers.engine_core`, `stems.separate_window`). The server says a seam may by marking its mix
context (`with_stems`): the context is part of the seam's hash, so a seam made with stems never
shares one with a seam made without, and the job carries the same context to the worker
(`stems_marked`). Light on purpose: the API imports this, never the worker's modules.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MODEL = "spleeter.4stems"
"""The separator's row in the licence register (docs/saas/licence-register.md)."""
MARK = "stems"
"""The mix-context key that lets a hosted seam split stems."""
MARK_VERSION = 1
"""Its value; bump when a seam made with stems would sound different for the same inputs."""


def hosted_stems_on() -> bool:
    """Whether hosted seams may split stems now: `cloud.hosted_stems` on (it needs `stems`) and
    the licence register allowing the separator."""
    from selecta import flags
    from selecta.modes.models import allowed_in_cloud

    return flags.on("cloud.hosted_stems") and flags.on("stems") and allowed_in_cloud(MODEL)


def with_stems(mix_context: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A planner-core seam's mix context, marked while hosted stems are on. Unchanged (None stays
    None) when off."""
    if not hosted_stems_on():
        return dict(mix_context) if mix_context else None
    return {**(mix_context or {}), MARK: MARK_VERSION}


def stems_marked(mix_context: Any) -> bool:
    """Whether the server let this seam split stems."""
    return isinstance(mix_context, Mapping) and mix_context.get(MARK) == MARK_VERSION


__all__ = ["MARK", "MARK_VERSION", "MODEL", "hosted_stems_on", "stems_marked", "with_stems"]
