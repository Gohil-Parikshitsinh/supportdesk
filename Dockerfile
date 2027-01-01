# Multi-stage, multi-target Dockerfile for the Python side of the uv
# workspace (api/ + worker/). Built from the REPO ROOT as context, since
# worker depends on api as a workspace member (see docs/ARCHITECTURE.md).
#
# mirror.gcr.io is used instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004.
#
# Phase 7: the `api` and `worker` targets now sync *separate* uv
# workspace members (`uv sync --package ...`) into two distinct venvs
# instead of one shared venv for both. Before this, `uv sync --frozen`
# with no `--package` filter synced the whole workspace (both members),
# so the `api` image silently carried worker-only, multi-GB ML deps
# (torch, sentence-transformers -- see docs/DECISIONS.md P1-002) even
# though api/ code never imports them. See docs/DECISIONS.md P7-001.

FROM mirror.gcr.io/library/python:3.12-slim AS base

# Optional build-time egress proxy / extra CA, for CI or sandboxes that
# require one (see docs/DECISIONS.md D-008). Both no-ops by default: an
# unset ARG_HTTPS_PROXY sets no proxy, and the bracket glob below copies
# nothing when build-proxy-ca.crt isn't present in the build context.
ARG BUILD_HTTPS_PROXY=
ENV HTTPS_PROXY=${BUILD_HTTPS_PROXY}
COPY build-proxy-ca.cr[t] /usr/local/share/ca-certificates/build-proxy-ca.crt
RUN update-ca-certificates
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

RUN pip install --no-cache-dir uv==0.11.32

# Shared non-root user for every Python-side image.
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --no-create-home --shell /usr/sbin/nologin appuser

WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# Manifests first for better layer caching: dependency install only
# re-runs when a pyproject.toml/uv.lock changes, not on every source edit.
COPY pyproject.toml uv.lock ./
COPY api/pyproject.toml api/pyproject.toml
COPY worker/pyproject.toml worker/pyproject.toml
COPY api/ api/
COPY worker/ worker/
# W4D-002: shared by both stages' entrypoints (the documents-ownership
# fixup, see entrypoint-common.sh) -- copied once here, in `base`,
# rather than duplicated into each of the `api`/`worker` stages below.
COPY infra/ infra/

# --- api image ---------------------------------------------------------
# --package supportdesk-api installs only that workspace member's own
# dependency list (api/pyproject.toml) -- worker/pyproject.toml's
# torch/sentence-transformers never enter this venv.
FROM base AS api

RUN uv sync --frozen --package supportdesk-api --no-dev --no-cache
ENV HTTPS_PROXY=

RUN chown -R appuser:appuser /app/api /app/infra /app/.venv
# documents_data is mounted here as a named volume (docker-compose.yml /
# docker-compose.prod.yml). Pre-creating it owned by appuser so Docker
# seeds the empty named volume with this directory's ownership on first
# mount -- a *brand-new* volume this way never needs the entrypoint's
# own ownership fixup below. A volume from before this image
# pre-created the directory (or from any other image generation that
# ran as root) can still be root:root-owned, though -- see
# docs/DECISIONS.md W4D-002 and entrypoint-common.sh for how
# docker-entrypoint.sh handles that case idempotently, on every start.
RUN mkdir -p /data/documents && chown appuser:appuser /data/documents
WORKDIR /app/api
EXPOSE 8000
# No `USER 10001` here (W4D-002): the container starts as root so
# docker-entrypoint.sh can fix up an existing root-owned
# /data/documents volume if needed, then drops to uid/gid 10001 itself
# before the real `uvicorn`/`alembic` process ever runs -- see
# entrypoint-common.sh. docs/DECISIONS.md P7-003 ("every production
# image runs as non-root") still holds for that actual running
# process; only this brief, root-only fixup step (a no-op when there's
# nothing to fix) runs as root.
ENTRYPOINT ["/app/api/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD ["setpriv", "--reuid=10001", "--regid=10001", "--init-groups", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-api" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"

# --- worker image -------------------------------------------------------
# --package supportdesk-worker pulls in supportdesk-api too (a workspace
# dependency of worker/pyproject.toml), plus the heavy ML deps that only
# worker declares -- this is the one image meant to carry them.
FROM base AS worker

# The default (non "+cpu") PyPI `torch` wheel bundles full CUDA/NCCL
# support -- several GB of nvidia-*-cu12 packages -- entirely unused on
# this single-VPS, CPU-only deployment (no GPU, no CUDA_VISIBLE_DEVICES
# anywhere in this codebase; sentence-transformers here only ever runs
# CPU inference). Tried and reverted: deleting `nvidia/*`/the CUDA-named
# .so files post-install (`find ... -delete`) actually breaks the image
# outright -- this torch build's `_load_global_deps()` unconditionally
# `dlopen`s `libcudart.so`/`libcublasLt.so` at import time, CPU-only
# usage or not, so `import torch` itself fails without them (confirmed
# by actually running the stripped image). Switching to the real fix,
# the CPU-only wheel variant, needs a different package index and would
# change worker/uv.lock's resolved hashes -- outside this phase's file
# area (worker/pyproject.toml, see docs/DECISIONS.md P7-001) -- flagged
# in this PR's "Open questions / risks" instead. `--no-cache` is kept:
# unlike the deletion above, it's a real, safe size reduction -- uv's
# own download cache (`/root/.cache/uv`) is a second full copy of every
# wheel that would otherwise bloat this same layer regardless of what
# the installed venv itself looks like.
RUN uv sync --frozen --package supportdesk-worker --no-dev --no-cache
ENV HTTPS_PROXY=

RUN chown -R appuser:appuser /app/worker /app/infra /app/.venv
# Same /data/documents pre-creation as the api stage above -- the worker
# mounts the same named volume and needs to read/write under it too
# (chunking/embedding ingestion). Same W4D-002 caveat for an existing
# root-owned volume applies here too.
RUN mkdir -p /data/documents && chown appuser:appuser /data/documents
WORKDIR /app/worker
# No `USER 10001` here either -- see the `api` stage's own comment
# above (W4D-002). worker/docker-entrypoint.sh does the same
# ownership-fixup-then-drop-privileges dance before `celery` starts.
ENTRYPOINT ["/app/worker/docker-entrypoint.sh"]
CMD ["celery", "-A", "worker.celery_app", "worker", "--loglevel=info"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["setpriv", "--reuid=10001", "--regid=10001", "--init-groups", "sh", "-c", "celery -A worker.celery_app inspect ping -d celery@$HOSTNAME --timeout 5 | grep -q OK"]

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-worker" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
