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
# The lock pins torch and torchaudio to PyTorch's CPU builds (pyproject's pytorch-cpu index), which
# PyPI doesn't serve, and an exported requirements file doesn't carry that index. The exported
# hashes still pin every file exactly, so looking at both indexes can't pick anything unlocked.
RUN uv export --frozen --no-dev --extra observability --extra autoscale \
        --no-emit-project -o /tmp/requirements.txt \
    && uv pip install --system --no-cache \
        --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match \
        -r /tmp/requirements.txt \
    && python -c "import pedalboard"
COPY src ./src
# the build backend reads pyproject's readme, so the package can't build without it
COPY README.md ./
# The autoscaler reads its pool sizes from this file. The package is installed into
# site-packages, so the path it works out from its own location does not exist here:
# without the copy and the setting below, maintenance leaves autoscaling out and no
# worker is ever started.
COPY infra/workers/pools.json ./infra/workers/pools.json
RUN uv pip install --system --no-cache --no-deps . \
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
