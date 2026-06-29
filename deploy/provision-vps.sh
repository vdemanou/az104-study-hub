#!/usr/bin/env bash
set -Eeuo pipefail
umask 027

[[ ${EUID} -eq 0 ]] || { printf 'Run this script as root.\n' >&2; exit 1; }

readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
: "${DOMAIN:=az.thefountainlaw.com}"
: "${ACME_EMAIL:?Set ACME_EMAIL to a valid address for ACME notices}"
: "${ADMIN_USERNAME:=elthinker}"
: "${ADMIN_PASSWORD:?Set ADMIN_PASSWORD to a unique password of at least 20 characters}"
: "${DEPLOY_PUBLIC_KEY:?Set DEPLOY_PUBLIC_KEY to the Jenkins SSH public key}"
: "${REPO_URL:?Set REPO_URL, for example git@github.com:OWNER/az104-study-hub.git}"
: "${REGISTRY_IMAGE:?Set REGISTRY_IMAGE, for example ghcr.io/OWNER/az104-study-hub}"
: "${SSH_PORT:=22}"
: "${GIT_REF:=main}"

if ((${#ADMIN_PASSWORD} < 20)); then
  printf 'ADMIN_PASSWORD must contain at least 20 characters.\n' >&2
  exit 1
fi
if [[ ! "$SSH_PORT" =~ ^[0-9]{1,5}$ ]] || ((SSH_PORT < 1 || SSH_PORT > 65535)); then
  printf 'Invalid SSH_PORT.\n' >&2
  exit 1
fi

. /etc/os-release
if [[ "${ID:-}" != "debian" || ! "${VERSION_ID:-}" =~ ^(12|13)$ ]]; then
  printf 'This installer supports Debian 12 and Debian 13 only.\n' >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg git openssh-client jq sqlite3 ufw fail2ban sudo openssl \
  unattended-upgrades apt-listchanges

if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  cat >/etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: ${VERSION_CODENAME}
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
  apt-get update
  apt-get install -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

install -d -m 0755 /etc/docker
if [[ ! -e /etc/docker/daemon.json ]]; then
  cat >/etc/docker/daemon.json <<'JSON'
{
  "live-restore": true,
  "userland-proxy": false,
  "log-driver": "local",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
JSON
fi
systemctl enable --now docker
systemctl restart docker

if ! id deploy >/dev/null 2>&1; then
  useradd --create-home --home-dir /home/deploy --shell /bin/bash deploy
fi
passwd -l deploy >/dev/null
install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
printf 'command="/usr/local/bin/az104-deploy-ssh-wrapper",restrict %s\n' "$DEPLOY_PUBLIC_KEY" \
  >/home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 0600 /home/deploy/.ssh/authorized_keys

install -d -m 0750 /etc/az104 /opt/az104 /opt/az104/backups
install -m 0755 "$SCRIPT_DIR/az104-deploy-ssh-wrapper" /usr/local/bin/az104-deploy-ssh-wrapper
install -m 0750 "$SCRIPT_DIR/az104-deploy" /usr/local/sbin/az104-deploy
install -m 0750 "$SCRIPT_DIR/backup.sh" /usr/local/sbin/az104-backup
install -m 0750 "$SCRIPT_DIR/restore.sh" /usr/local/sbin/az104-restore
install -m 0440 "$SCRIPT_DIR/sudoers.az104" /etc/sudoers.d/az104
visudo -cf /etc/sudoers.d/az104

cat >/etc/az104/deploy.conf <<EOF
REPO_URL=${REPO_URL}
GIT_REF=${GIT_REF}
REGISTRY_IMAGE=${REGISTRY_IMAGE}
REPO_DEPLOY_KEY=/root/.ssh/az104_repo_key
COSIGN_VERIFY=false
COSIGN_PUBLIC_KEY=/etc/az104/cosign.pub
EOF
chmod 0600 /etc/az104/deploy.conf

session_secret="$(openssl rand -hex 32)"
printf '%s\n' "$session_secret" >/etc/az104/session_secret
printf '%s\n' "$ADMIN_PASSWORD" >/etc/az104/admin_password
chmod 0444 /etc/az104/session_secret /etc/az104/admin_password
cat >/etc/az104/app.env <<EOF
APP_NAME=AZ-104 Study Hub
ENVIRONMENT=production
DOMAIN=${DOMAIN}
ACME_EMAIL=${ACME_EMAIL}
DATABASE_PATH=/data/az104.db
SEED_DIRECTORY=/app/data
QUESTION_IMAGE_DIRECTORY=/data/question-images
SESSION_SECRET_FILE=/run/secrets/session_secret
SESSION_SECRET_FILE_HOST=/etc/az104/session_secret
ADMIN_USERNAME=${ADMIN_USERNAME}
ADMIN_PASSWORD_FILE=/run/secrets/admin_password
ADMIN_PASSWORD_FILE_HOST=/etc/az104/admin_password
EXAM_DATE=2026-07-15
SECURE_COOKIES=true
SESSION_MAX_AGE_SECONDS=43200
LOGIN_MAX_ATTEMPTS=5
LOGIN_WINDOW_SECONDS=900
TRUSTED_HOSTS=${DOMAIN},app,localhost,127.0.0.1
ENABLE_IMPORTED_CANDIDATES=true
ENABLE_UNREVIEWED_VISUAL_QUESTIONS=false
EOF
chmod 0600 /etc/az104/app.env

install -d -m 0700 /root/.ssh
if [[ ! -f /root/.ssh/known_hosts ]]; then
  touch /root/.ssh/known_hosts
  chmod 0600 /root/.ssh/known_hosts
fi
if ! ssh-keygen -F github.com -f /root/.ssh/known_hosts >/dev/null 2>&1; then
  ssh-keyscan -H github.com >>/root/.ssh/known_hosts
fi

install -m 0644 "$SCRIPT_DIR/az104.service" /etc/systemd/system/az104.service
install -m 0644 "$SCRIPT_DIR/az104-backup.service" /etc/systemd/system/az104-backup.service
install -m 0644 "$SCRIPT_DIR/az104-backup.timer" /etc/systemd/system/az104-backup.timer
systemctl daemon-reload
systemctl enable az104.service az104-backup.timer
systemctl start az104-backup.timer

cat >/etc/fail2ban/jail.d/sshd.local <<EOF
[sshd]
enabled = true
port = ${SSH_PORT}
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban

cat >/etc/apt/apt.conf.d/52az104-unattended-upgrades <<'EOF'
Unattended-Upgrade::Origins-Pattern {
  "origin=Debian,codename=${distro_codename},label=Debian-Security";
};
Unattended-Upgrade::Automatic-Reboot "false";
EOF
cat >/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

ufw default deny incoming
ufw default allow outgoing
ufw allow "${SSH_PORT}/tcp"
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

if [[ -n "${GHCR_USER:-}" && -n "${GHCR_TOKEN:-}" ]]; then
  set +x
  printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
  set -x
fi

printf '\nProvisioning complete.\n'
printf '1. Install the repository read-only deploy key at /root/.ssh/az104_repo_key (mode 0600).\n'
printf '2. Confirm the DNS A/AAAA record for %s points to this VPS.\n' "$DOMAIN"
printf '3. Run: /usr/local/sbin/az104-deploy az104\n'
printf '4. Verify: docker compose -p az104-study-hub -f /opt/az104/repo/compose.yaml ps\n'
