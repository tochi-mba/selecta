"""Helpers that test_cloud_autoscale_leader.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from selecta.work.autoscale import Launch, PoolConfig

CPU = Launch("modal", cpu=4, memory_mb=8192, cost_per_hour_usd=1.0)


T4 = Launch("modal", cpu=4, memory_mb=16384, cost_per_hour_usd=2.0, gpu="T4")


SLOW_CPU = Launch("modal", cpu=8, memory_mb=16384, cost_per_hour_usd=1.0, speed_factor=0.5)


def _pool(name: str, **values) -> PoolConfig:
    base = dict(
        min_workers=0,
        max_workers=4,
        slots_per_worker=1,
        target_drain_s=10.0,
        p95_wait_target_s=600.0,
        daily_spend_ceiling_usd=1_000.0,
        primary=CPU,
    )
    return PoolConfig(name=name, **{**base, **values})


POOLS = {
    "cpu-heavy": _pool("cpu-heavy", warm_while_listening=True),
    "gpu": _pool("gpu", primary=T4, fallback=SLOW_CPU),
}


class FakeLauncher:
    def __init__(self, gpus: bool = True):
        self.gpus = gpus
        self.scaled: list[tuple[str, int, bool]] = []
        self.live: dict[str, int] = {}

    def has_capacity(self, pool, launch):
        return self.gpus or not launch.gpu

    def scale(self, pool, workers, launch, *, fallback, live=0):
        self.scaled.append((pool, workers, fallback))
        self.live[pool] = live
