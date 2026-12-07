# Selecta Cloud API, worker gateway and maintenance service image (ADR-0409).
# Built on `main` by .github/workflows/deploy.yml and pushed to GHCR; Render runs it.
# Installs exactly the locked runtime closure plus the observability and autoscale extras, the
# same set the licence register covers (src/selecta/modes/licence_register.json). The autoscale
# extra is Modal's client: `selecta maintain` starts and stops workers with it, and without it
# no worker is ever started.
FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install --yes --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.12.15
WORKDIR /app
COPY pyproject.toml uv.lock ./
# The services in this image never run the analysis models: the workers do, on Modal, from their
# own images (infra/modal/selecta_workers.py). So torch and every package built on it stay out.
# torch's wheel alone was 210 MB of a 404 MB dependency layer that a fresh Render machine pulls
# before a pre-deploy or a new instance can start (7 to 10 minutes on staging, 2026-12-01,
# T-20261201-dc25). tests/test_cloud_api_import_weight.py checks no service here can load them,
# and tests/test_cloud_infra.py that this list is every package in the lock built on torch.
# With torch and torchaudio out, nothing comes from PyTorch's own index, so PyPI alone serves the
# exported closure, every file pinned by its hash.
RUN uv export --frozen --no-dev --extra observability --extra autoscale \
        --no-emit-project \
        --no-emit-package torch --no-emit-package torchaudio --no-emit-package beat-this \
        --no-emit-package demucs --no-emit-package julius --no-emit-package nnaudio \
        --no-emit-package rotary-embedding-torch --no-emit-package openunmix \
        --no-emit-package dora-search \
        -o /tmp/requirements.txt \
    && uv pip install --system --no-cache -r /tmp/requirements.txt \
    && python -c "import pedalboard"
COPY src ./src
# the build backend reads pyproject's readme, so the package can't build without it
COPY README.md ./
# The autoscaler reads its pool sizes from this file. The package is installed into
# site-packages, so the path it works out from its own location does not exist here:
# without the copy and the setting below, maintenance leaves autoscaling out and no
# worker is ever started.
COPY infra/workers/pools.json ./infra/workers/pools.json
# The console's read-only To-do page (admin.todo_page, admin/todo_list.py) lists these files; it
# finds them from the working directory, /app.
COPY docs/todo/items ./docs/todo/items
# The three services start without torch: a build that can't import them fails here, not on Render.
RUN uv pip install --system --no-cache --no-deps . \
    && SELECTA_MODE=cloud python -c "import selecta.api_cloud, selecta.gateway_cloud, selecta.maintain" \
    && python -c "import importlib.util as u; assert u.find_spec('torch') is None, 'torch is in the image'" \
    && useradd --create-home --uid 10001 selecta
USER selecta
ENV SELECTA_MODE=cloud PYTHONUNBUFFERED=1 SELECTA_WORKER_POOLS=/app/infra/workers/pools.json
# The commit this image was built from, answered as `build` by /api/ready on the API and the
# gateway, so a deploy can tell when a service runs the new release. Last, so it never busts
# the cached layers above.
ARG SELECTA_BUILD=""
ENV SELECTA_BUILD=${SELECTA_BUILD}
# Render sets the command per service: `selecta web --no-open --port 10000`,
# `selecta gateway --port 10000` or `selecta maintain`.
CMD ["selecta", "web", "--no-open", "--port", "10000"]
