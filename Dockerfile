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

# --- api image ---------------------------------------------------------
# --package supportdesk-api installs only that workspace member's own
# dependency list (api/pyproject.toml) -- worker/pyproject.toml's
# torch/sentence-transformers never enter this venv.
FROM base AS api

RUN uv sync --frozen --package supportdesk-api --no-dev
ENV HTTPS_PROXY=

COPY infra/ infra/
RUN chown -R appuser:appuser /app/api /app/infra /app/.venv
WORKDIR /app/api
EXPOSE 8000
USER appuser
ENTRYPOINT ["/app/api/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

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

RUN uv sync --frozen --package supportdesk-worker --no-dev
ENV HTTPS_PROXY=

RUN chown -R appuser:appuser /app/worker /app/.venv
WORKDIR /app/worker
USER appuser
CMD ["celery", "-A", "worker.celery_app", "worker", "--loglevel=info"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD celery -A worker.celery_app inspect ping -d celery@$HOSTNAME --timeout 5 | grep -q OK || exit 1

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-worker" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
