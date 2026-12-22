# Multi-stage, multi-target Dockerfile for the Python side of the uv
# workspace (api/ + worker/). Built from the REPO ROOT as context, since
# worker depends on api as a workspace member (see docs/ARCHITECTURE.md).
#
# mirror.gcr.io is used instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004.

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

WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# Manifests first for better layer caching: dependency install only
# re-runs when a pyproject.toml/uv.lock changes, not on every source edit.
COPY pyproject.toml uv.lock ./
COPY api/pyproject.toml api/pyproject.toml
COPY worker/pyproject.toml worker/pyproject.toml
RUN uv sync --frozen --no-install-project

COPY api/ api/
COPY worker/ worker/
RUN uv sync --frozen

ENV HTTPS_PROXY=

# --- api image ---------------------------------------------------------
FROM base AS api

COPY infra/ infra/
WORKDIR /app/api
EXPOSE 8000
ENTRYPOINT ["/app/api/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# --- worker image -------------------------------------------------------
FROM base AS worker

WORKDIR /app/worker
CMD ["celery", "-A", "worker.celery_app", "worker", "--loglevel=info"]
