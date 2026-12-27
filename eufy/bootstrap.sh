#!/bin/bash
# eufy-vps bootstrap — run as root via EC2 user data or Instance Connect.
# No secrets in this script. Installs Docker, Tailscale, HA + eufy-clean,
# logger files, and sshd on 443 (so Muse can SSH through its egress proxy).
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive
BASE="https://viditchitkara97.github.io/eufy"
mkdir -p /opt/eufy-c28/app/data /opt/eufy-c28/ha-config/custom_components
cd /opt/eufy-c28

# sshd on 443 in addition to 22
grep -q '^Port 443' /etc/ssh/sshd_config || echo 'Port 443' >> /etc/ssh/sshd_config
systemctl restart ssh || systemctl restart sshd || true

apt-get update -y
apt-get install -y ca-certificates curl gnupg ufw fail2ban unattended-upgrades python3 rsync
# Docker
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" > /etc/apt/sources.list.d/docker.list
apt-get update -y
apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
systemctl enable --now docker
# Tailscale
curl -fsSL https://tailscale.com/install.sh | sh
systemctl enable --now tailscaled || true

# App files
for f in logger.py analysis.py schema.sql config.json install-eufy-clean.sh backup.sh healthcheck.sh; do
  curl -fsSL "$BASE/$f" -o "/opt/eufy-c28/app/$f"
done
curl -fsSL "$BASE/docker-compose.vps.yml" -o /opt/eufy-c28/docker-compose.yml
chmod +x /opt/eufy-c28/app/*.sh
# config.json points at localhost HA — inside logger container use service name
sed -i 's|http://localhost:8123|http://homeassistant:8123|' /opt/eufy-c28/app/config.json || true
printf 'APP_UID=1000\nAPP_GID=1000\nHA_TOKEN=\n' > /opt/eufy-c28/.env
chmod 600 /opt/eufy-c28/.env
chown -R ubuntu:ubuntu /opt/eufy-c28

# eufy-clean integration into HA config
bash /opt/eufy-c28/app/install-eufy-clean.sh /opt/eufy-c28/ha-config || true

# Firewall: SSH 22+443, tailscale UDP; HA never public
ufw allow 22/tcp; ufw allow 443/tcp; ufw allow 41641/udp
ufw --force enable

cd /opt/eufy-c28
docker compose up -d homeassistant
echo "BOOTSTRAP_DONE $(date -u +%FT%TZ)" > /opt/eufy-c28/bootstrap.done
