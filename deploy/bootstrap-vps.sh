#!/usr/bin/env bash
# One-time VPS setup: Docker Engine + Compose plugin, a firewall allowing
# only SSH/HTTP/HTTPS, unattended security upgrades, and a non-root
# `deploy` user in the `docker` group. Run once, as root (or via sudo),
# on a fresh Ubuntu 22.04+/24.04 VPS -- see docs/DEPLOY.md "VPS
# prerequisites".
#
#   curl -fsSL https://raw.githubusercontent.com/.../deploy/bootstrap-vps.sh | sudo bash
# or, after cloning the repo on the VPS:
#   sudo bash deploy/bootstrap-vps.sh
#
# Idempotent: safe to re-run (every step either checks first or is a
# no-op on an already-configured system).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root (sudo bash deploy/bootstrap-vps.sh)." >&2
    exit 1
fi

DEPLOY_USER="${DEPLOY_USER:-deploy}"

echo "==> Updating apt and installing prerequisites..."
apt-get update -y
apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg ufw unattended-upgrades apt-listchanges

echo "==> Installing Docker Engine + Compose plugin (official repo)..."
if ! command -v docker >/dev/null 2>&1; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    # shellcheck disable=SC1091
    . /etc/os-release
    echo \
        "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
        >/etc/apt/sources.list.d/docker.list
    apt-get update -y
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
else
    echo "    Docker already installed, skipping."
fi

echo "==> Configuring ufw (22, 80, 443 only)..."
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp   # HTTP/3 (QUIC)
ufw --force enable

echo "==> Enabling unattended security upgrades..."
dpkg-reconfigure -f noninteractive unattended-upgrades
cat >/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

echo "==> Creating non-root deploy user '${DEPLOY_USER}' (docker group, no sudo by default)..."
if ! id "${DEPLOY_USER}" >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "${DEPLOY_USER}"
fi
usermod -aG docker "${DEPLOY_USER}"

echo "==> Done."
echo "Next: log out and back in as '${DEPLOY_USER}' (or 'su - ${DEPLOY_USER}'), clone the"
echo "repo, copy .env.prod.example to .env.prod and fill in real values, then run"
echo "deploy/deploy.sh <tag> -- see docs/DEPLOY.md."
