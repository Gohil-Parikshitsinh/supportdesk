# Production image for the embeddable widget: builds dist/widget.js
# (widget/vite.config.ts -- single IIFE bundle, 60 KB gzip budget
# enforced by `pnpm run size` in CI) and serves it as a static file via
# nginx, the same pattern as web/Dockerfile. A separate image/container
# from `web` so Caddy can give /widget.js its own long-cache route
# (deploy/caddy/Caddyfile) independent of the dashboard app's caching.
#
# mirror.gcr.io instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004.

FROM mirror.gcr.io/library/node:22-slim AS build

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
ENV HTTPS_PROXY=
RUN pnpm run build

FROM mirror.gcr.io/library/nginx:alpine AS widget

COPY --from=build /app/dist/widget.js /usr/share/nginx/html/widget.js
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Non-root, same approach as web/Dockerfile -- see docs/DECISIONS.md
# P7-003: the default pid file (/var/run/nginx.pid) is root-owned, so
# pre-create it as the nginx user rather than overriding the `pid`
# directive (nginx.conf's base image config already sets one; a second
# `-g 'pid ...'` is a "duplicate directive" startup error, not a merge).
RUN chown -R nginx:nginx /usr/share/nginx/html /etc/nginx/conf.d /var/cache/nginx /var/log/nginx \
    && touch /var/run/nginx.pid && chown nginx:nginx /var/run/nginx.pid
USER 101
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
    CMD ["wget", "-q", "-O-", "http://localhost:8080/widget.js"]

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-widget" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
