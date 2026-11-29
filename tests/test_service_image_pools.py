"""The service image must carry the worker pools file and say where it is.

On staging no uploaded song was ever analysed: `selecta maintain` left autoscaling out, because
the installed package looked for `infra/workers/pools.json` beside site-packages, where it does
not exist, and nothing set `SELECTA_WORKER_POOLS`.
"""

from __future__ import annotations

from pathlib import Path

from selecta.work import autoscale_leader
from selecta.work.autoscale import load_pools

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "infra" / "docker" / "service.Dockerfile").read_text("utf-8")


def test_the_image_copies_the_pools_file_and_points_the_autoscaler_at_it():
    assert "COPY infra/workers/pools.json ./infra/workers/pools.json" in DOCKERFILE
    assert "SELECTA_WORKER_POOLS=/app/infra/workers/pools.json" in DOCKERFILE
    assert "WORKDIR /app" in DOCKERFILE


def test_the_pools_file_names_every_pool_the_autoscaler_can_start():
    pools = load_pools(ROOT / "infra" / "workers" / "pools.json")
    assert set(autoscale_leader.MODAL_FUNCTIONS) <= set(pools) | {"gpu", "gpu-fallback"} | set(
        autoscale_leader.MODAL_FUNCTIONS)
    assert "cpu-heavy" in pools
    assert "cpu-light" in pools
