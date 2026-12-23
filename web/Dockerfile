# mirror.gcr.io is used instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004.

FROM mirror.gcr.io/library/node:22-slim AS build

# Optional build-time egress proxy / extra CA, for CI or sandboxes that
# require one (see docs/DECISIONS.md D-008). Both no-ops by default: an
# unset ARG_HTTPS_PROXY sets no proxy, and the bracket glob below copies
# nothing when build-proxy-ca.crt isn't present in the build context, in
# which case this is an empty, harmless extra-CA file.
ARG BUILD_HTTPS_PROXY=
ENV HTTPS_PROXY=${BUILD_HTTPS_PROXY}
RUN touch /tmp/build-proxy-ca.crt
COPY build-proxy-ca.cr[t] /tmp/build-proxy-ca.crt
ENV NODE_EXTRA_CA_CERTS=/tmp/build-proxy-ca.crt

RUN corepack enable
WORKDIR /app

COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY . .
ARG VITE_API_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    HTTPS_PROXY=
RUN pnpm run build

FROM mirror.gcr.io/library/nginx:alpine AS web

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Phase 7: run as the image's built-in non-root `nginx` user -- its
# cache/log dirs and pid file are root-owned by default, so re-chown
# them and pre-create the pid file as that user first -- see
# docs/DECISIONS.md P7-003.
RUN chown -R nginx:nginx /usr/share/nginx/html /etc/nginx/conf.d /var/cache/nginx /var/log/nginx \
    && touch /var/run/nginx.pid && chown nginx:nginx /var/run/nginx.pid
USER 101
EXPOSE 8080
# FIX-005: target 127.0.0.1, not localhost -- nginx.conf binds IPv4 only
# ("listen 8080;", no "[::]:8080"), and "localhost" can resolve to ::1
# first depending on the host's Docker network driver, making wget stall
# past --timeout on some setups even though the app serves fine. See
# docs/DECISIONS.md FIX-005.
HEALTHCHECK --interval=10s --timeout=3s --retries=5 --start-period=10s \
    CMD wget -q --spider http://127.0.0.1:8080/ || exit 1

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-web" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
