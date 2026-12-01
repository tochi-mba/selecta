"""Selecta Cloud workers on Modal, EU region (ADR-0409).

Deployed by step 3 of `infra/deploy/release.sh`. `.github/workflows/deploy.yml` runs that script
only once the repository variable `SELECTA_CREDENTIAL_BROKER_URL` is set; until then its
`staging_hooks` job deploys this app to staging after the API and the gateway run the new build,
and production is deployed by hand (the command is below). Deploy it after the API and the
gateway, from the same commit: the gateway turns away a worker whose engine build differs from
its own (`work.engine_build`).

Workers never run on Render (its egress would make every upload to R2 expensive) and audio
never passes through the API or gateway: a worker downloads and uploads through signed R2 URLs
the gateway hands it.

Each function body is one worker: it runs `selecta.workers.cloud.main`, which registers with the
gateway using the bootstrap token and claims jobs. Modal runs a function's body only for a call,
so a worker exists only while a call runs: the maintenance leader starts one call per worker it
wants (`selecta.work.modal_launcher`, `Function.spawn`). `min_containers` stays 0 everywhere: a
warm container would only import this file and wait, billed, with no worker in it. Nothing
stops a worker from outside. It ends by itself after `IDLE_EXIT_S` with nothing to claim, stops
claiming before `TIMEOUT_S` is up (early enough for its longest job), and ends after the job in
hand when the gateway tells it to stop. One call is one container (no input concurrency).

The image installs exactly the runtime closure of `uv.lock` plus the `observability` extra, so
`src/selecta/modes/licence_register.json` has a row for everything in it
(`tests/test_cloud_licence_register.py`). System tools installed here need a row there too.

Deploy: `modal deploy infra/modal/selecta_workers.py --env <staging|production>`. Secrets live
in Modal (`selecta-<env>-workers`): SELECTA_WORKER_GATEWAY_URL, SELECTA_WORKER_BOOTSTRAP_TOKEN,
SELECTA_WORKER_STORAGE_HOSTS, OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS.
This file is not imported by the test suite; `tests/test_cloud_infra.py` parses it.
"""

from __future__ import annotations

import os

import modal  # Only installed where Modal deploys run, never a Selecta dependency.

ENVIRONMENT = os.environ.get("SELECTA_ENVIRONMENT", "staging")
if ENVIRONMENT not in {"staging", "production"}:
    raise SystemExit("SELECTA_ENVIRONMENT must be staging or production.")
REGION = "eu"
"""Modal's EU region group; data stays in Europe (ADR-0409)."""
MODEL_ROOT = "/opt/models"
MODEL_LOCK = f"{MODEL_ROOT}/models.lock.json"
"""Weights baked into the image, pinned in services/worker/models.lock.json (ADR-0396)."""

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libsndfile1", "libatomic1")
    .pip_install("uv==0.12.15")
    .add_local_file("pyproject.toml", "/src/pyproject.toml", copy=True)
    .add_local_file("uv.lock", "/src/uv.lock", copy=True)
    .add_local_file("README.md", "/src/README.md", copy=True)  # the package build reads it
    .add_local_dir("src", "/src/src", copy=True)
    .add_local_file("services/worker/models.lock.json", MODEL_LOCK, copy=True)
    .run_commands(
        "cd /src && uv export --frozen --no-dev --extra observability --no-emit-project"
        " -o /tmp/requirements.txt",
        # The lock pins torch to PyTorch's CPU builds, which live on PyTorch's own index
        # (pyproject's pytorch-cpu), as infra/docker/service.Dockerfile does.
        "uv pip install --system --extra-index-url https://download.pytorch.org/whl/cpu"
        " --index-strategy unsafe-best-match -r /tmp/requirements.txt",
        "uv pip install --system --no-deps /src",
        # The beat model is baked in at build time, checked against its SHA-256 in the lock,
        # where torch looks for it (TORCH_HOME below), so no container downloads it from the
        # model's university server on its first analysis (services/worker/Dockerfile does
        # the same). A changed or unreachable file fails the build, never an analysis.
        f"python -m selecta.workers.model_lock fetch {MODEL_LOCK} {MODEL_ROOT}",
    )
    .env({"SELECTA_MODE": "cloud", "SELECTA_ENVIRONMENT": ENVIRONMENT,
          "TORCH_HOME": f"{MODEL_ROOT}/torch"})
)

# Dedicated CUDA image for T4 GPU stems so torch actually accelerates on the provisioned GPU
# instead of silently running CPU-only PyTorch wheels on a billed T4.
gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libsndfile1", "libatomic1")
    .pip_install("uv==0.12.15")
    .add_local_file("pyproject.toml", "/src/pyproject.toml", copy=True)
    .add_local_file("uv.lock", "/src/uv.lock", copy=True)
    .add_local_file("README.md", "/src/README.md", copy=True)
    .add_local_dir("src", "/src/src", copy=True)
    .add_local_file("services/worker/models.lock.json", MODEL_LOCK, copy=True)
    .run_commands(
        "cd /src && uv export --frozen --no-dev --extra observability --no-emit-project"
        " | sed -E 's/\\+cpu//' > /tmp/requirements-gpu.txt",
        "uv pip install --system --extra-index-url https://download.pytorch.org/whl/cu124"
        " --index-strategy unsafe-best-match -r /tmp/requirements-gpu.txt",
        "uv pip install --system --no-deps /src",
        f"python -m selecta.workers.model_lock fetch {MODEL_LOCK} {MODEL_ROOT}",
    )
    .env({"SELECTA_MODE": "cloud", "SELECTA_ENVIRONMENT": ENVIRONMENT,
          "TORCH_HOME": f"{MODEL_ROOT}/torch"})
)

app = modal.App(f"selecta-workers-{ENVIRONMENT}", image=image)
secrets = [modal.Secret.from_name(f"selecta-{ENVIRONMENT}-workers")]


def _stems_allowed() -> bool:
    """Whether this build may run stem separation in Cloud: the licence register's own answer
    for the separator the gpu pool's jobs load (`spleeter.4stems`, the same id
    `selecta.work.modal_launcher.POOL_MODELS` names), the gate the autoscaler uses to leave the
    gpu pool alone. A register that cannot be read means no."""
    try:
        from selecta.modes import models

        return models.allowed_in_cloud("spleeter.4stems")
    except Exception:  # noqa: BLE001 - any doubt deploys nothing for the gpu pool
        return False


STEMS_ALLOWED = _stems_allowed()
CUDA_STEMS = False
"""Whether the T4 function deploys. Off: Spleeter runs well on CPU (a 46 s window in about 13 s
on 4 threads), and the CUDA image fails its build (the lock's hashes are for the CPU wheels,
T-20261201-de83), which on 2026-11-29 took the whole deploy, CPU workers included, down
with it. The autoscaler starts the CPU fallback instead: its first T4 start fails, which it
reads as no capacity."""


def gpu_function(**options):
    """`app.function` for the gpu pool's CPU fallback. While stems are not allowed the function
    is left as plain Python, so the app deploys no gpu function and starts no stems worker."""
    if STEMS_ALLOWED:
        return app.function(**options)
    return lambda function: function


def cuda_function(**options):
    """`app.function` for the T4: deployed only with stems allowed and `CUDA_STEMS` on, so the
    CUDA image is never built while it cannot build."""
    if STEMS_ALLOWED and CUDA_STEMS:
        return app.function(**options)
    return lambda function: function

TIMEOUT_S = 3600
"""Modal ends a call after this long. The worker is told (SELECTA_WORKER_MAX_LIFE_S) and stops
claiming before it; a job cut off anyway is put back by its lease running out."""
IDLE_EXIT_S = 300
"""A worker with nothing to claim for this long ends, so an idle pool costs nothing."""

# Beta sizing from docs/saas/13-hosting-and-cost.md; scale to zero when idle.
CPU_LIGHT = {"cpu": 1.0, "memory": 2048, "max_containers": 4 if ENVIRONMENT == "staging" else 20}
CPU_HEAVY = {"cpu": 4.0, "memory": 8192, "max_containers": 2 if ENVIRONMENT == "staging" else 10}
GPU_FALLBACK = {"cpu": 8.0, "memory": 16384, "max_containers": 1 if ENVIRONMENT == "staging" else 4}
EXPORT = {"cpu": 4.0, "memory": 8192, "max_containers": 2 if ENVIRONMENT == "staging" else 8}
# Function names are the ones `selecta.work.autoscale_leader.MODAL_FUNCTIONS` scales
# (pool -> function, fallback function); tests/test_cloud_infra.py checks the two agree.


def _serve(pool: str) -> None:
    os.environ["SELECTA_WORKER_POOL"] = pool
    # The Modal secret may set either; these are the defaults for a worker started per demand.
    os.environ.setdefault("SELECTA_WORKER_IDLE_EXIT_S", str(IDLE_EXIT_S))
    os.environ.setdefault("SELECTA_WORKER_MAX_LIFE_S", str(TIMEOUT_S))
    from pathlib import Path

    from selecta.workers import model_lock
    from selecta.workers.cloud import main

    # every baked file checked again before the worker takes a job, as the Dockerfile's entry
    # point does (`verify-then-run`)
    model_lock.verify(model_lock.load_lock(Path(MODEL_LOCK)), Path(MODEL_ROOT))
    try:
        main()
    except SystemExit as stopped:
        # A worker the gateway turns away (an older engine build) exits. Report it as this
        # call's error, so the leader that started it can say why no worker came up.
        if stopped.code not in (None, 0):
            raise RuntimeError(str(stopped.code)) from None


@app.function(region=REGION, secrets=secrets, timeout=TIMEOUT_S, min_containers=0, **CPU_LIGHT)
def cpu_light() -> None:
    """Playback proxies and other short CPU jobs."""
    _serve("cpu-light")


@app.function(region=REGION, secrets=secrets, timeout=TIMEOUT_S, min_containers=0, **CPU_HEAVY)
def cpu_heavy() -> None:
    """Analysis and renders."""
    _serve("cpu-heavy")


@cuda_function(
    image=gpu_image, region=REGION, secrets=secrets, timeout=TIMEOUT_S, min_containers=0, gpu="T4",
    max_containers=1 if ENVIRONMENT == "staging" else 4,
)
def gpu_stems() -> None:
    """Stem separation on a T4; off while `CUDA_STEMS` is (Spleeter runs on the CPU fallback)."""
    _serve("gpu")


@gpu_function(region=REGION, secrets=secrets, timeout=TIMEOUT_S, min_containers=0, **GPU_FALLBACK)
def gpu_stems_fallback() -> None:
    """The gpu pool's CPU workers: stems.window with Spleeter (workers.stems_window), deployed
    with stems allowed in Cloud; also the T4's fallback when Modal has no GPU capacity."""
    _serve("gpu")


@app.function(region=REGION, secrets=secrets, timeout=TIMEOUT_S, min_containers=0, **EXPORT)
def export() -> None:
    """Full-mix export renders."""
    _serve("export")
