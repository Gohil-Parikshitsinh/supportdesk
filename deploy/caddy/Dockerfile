# Custom Caddy image: non-root (see docs/DECISIONS.md P7-003/the
# prompt's "never run containers as root" guardrail). Caddy's own
# official image runs as root by default so it can bind 80/443;
# instead, this grants the `caddy` binary the Linux file capability
# CAP_NET_BIND_SERVICE (`setcap`), which lets a non-root process bind a
# privileged port without the process itself being root -- the standard
# technique for this (nginx-unprivileged and others use the same trick).
#
# mirror.gcr.io instead of a bare Docker Hub reference -- see
# docs/DECISIONS.md D-004.
FROM mirror.gcr.io/library/caddy:2-alpine

# This build has no reliable network path to query Alpine's package
# index for an exact pinned version to satisfy DL3018 (see
# docs/DECISIONS.md P7-007); `--no-cache` still avoids a stale local index.
# hadolint ignore=DL3018
RUN apk add --no-cache libcap \
    && setcap 'cap_net_bind_service=+ep' /usr/bin/caddy \
    && addgroup -g 10001 caddy \
    && adduser -D -u 10001 -G caddy -h /home/caddy caddy \
    && mkdir -p /home/caddy/.local/share/caddy /home/caddy/.config/caddy \
    && chown -R caddy:caddy /home/caddy

COPY Caddyfile /etc/caddy/Caddyfile

# Caddy's default storage path follows the XDG base dir spec under
# $HOME (set from /etc/passwd when USER switches below) -- these are
# explicit only so docker-compose.prod.yml's volume mount points are
# unambiguous: `caddy_data:/home/caddy/.local/share` (certs/keys) and
# `caddy_config:/home/caddy/.config` (autosaved running config).
ENV XDG_DATA_HOME=/home/caddy/.local/share \
    XDG_CONFIG_HOME=/home/caddy/.config
USER 10001
EXPOSE 80 443
# https, not http: Caddy's automatic HTTPS redirects plain :80 traffic
# to :443 by default, which a bare `wget http://...` doesn't follow.
# --no-check-certificate: local mode's cert is from Caddy's own internal
# CA, which this container has no independent reason to trust separately.
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD ["wget", "--no-check-certificate", "-q", "-O-", "https://localhost/health"]

ARG GIT_SHA=unknown
ARG VERSION=dev
LABEL org.opencontainers.image.title="supportdesk-caddy" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/Gohil-Parikshitsinh/supportdesk"
