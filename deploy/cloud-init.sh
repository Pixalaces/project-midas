#!/bin/bash
# First-boot installer for Ubuntu 24.04. Fill in the two values, then use as DigitalOcean user data.
set -euo pipefail
REPO="__REPO_URL__"
SETUP_CODE="__SETUP_CODE__"
exec > /var/log/midas-install.log 2>&1
export DEBIAN_FRONTEND=noninteractive
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab
apt-get -o DPkg::Lock::Timeout=300 update -q && apt-get -o DPkg::Lock::Timeout=300 install -yq docker.io docker-compose-v2 docker-buildx git ufw unattended-upgrades
ufw limit 22 && ufw allow 80 && ufw allow 443 && ufw --force enable
IP=$(curl -s http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address)
git clone --depth 20 "$REPO" /opt/midas
cd /opt/midas
umask 077
printf 'MIDAS_SETUP_CODE=%s\nMIDAS_DOMAIN=midas.%s.sslip.io\n' "$SETUP_CODE" "${IP//./-}" > .env
cat > /usr/local/bin/midas-update <<'U'
#!/bin/bash
# Pull new code. The image build runs the tests, so a failing commit leaves the running version alone.
cd /opt/midas && git fetch -q origin main || exit 0
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && docker compose --profile server ps -q midas | grep -q . && exit 0
OLD=$(git rev-parse HEAD); git reset -q --hard origin/main
docker compose --profile server build -q && docker compose --profile server up -d && docker image prune -f || git reset -q --hard "$OLD"
U
chmod 755 /usr/local/bin/midas-update
printf '[Service]\nType=oneshot\nEnvironment=HOME=/root\nTimeoutStartSec=30min\nExecStart=/usr/local/bin/midas-update\n' > /etc/systemd/system/midas-update.service
printf '[Timer]\nOnBootSec=2min\nOnUnitInactiveSec=5min\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/midas-update.timer
systemctl daemon-reload && systemctl enable --now docker
# The timer retries every five minutes if this first build fails for any reason.
systemctl enable --now midas-update.timer
systemctl start midas-update.service
