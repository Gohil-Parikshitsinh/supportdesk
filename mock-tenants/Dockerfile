# One shared Dockerfile for all three mock tenant APIs -- which tenant's
# code gets copied in is a build arg, so docker-compose.yml builds this
# same file three times (kapda-co, carefirst-clinic, quicklend) with a
# different TENANT_DIR and a different host port each.
#
# mirror.gcr.io instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004 (P2 decision: same rationale, re-used base image
# already pulled for api/Dockerfile, so no new image reference at all).
FROM mirror.gcr.io/library/python:3.12-slim

ARG BUILD_HTTPS_PROXY=
ENV HTTPS_PROXY=${BUILD_HTTPS_PROXY}
COPY build-proxy-ca.cr[t] /usr/local/share/ca-certificates/build-proxy-ca.crt
RUN update-ca-certificates
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --no-create-home --shell /usr/sbin/nologin appuser

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV HTTPS_PROXY=

ARG TENANT_DIR
COPY ${TENANT_DIR}/ .
RUN chown -R appuser:appuser /app

ENV PYTHONUNBUFFERED=1
EXPOSE 8000
USER appuser
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-mock-tenant-${TENANT_DIR}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
