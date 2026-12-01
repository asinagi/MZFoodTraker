#!/usr/bin/env bash
# VM-DEPLOY-1: prepare a fresh Ubuntu 24.04 VM (x86-64 or aarch64) once, as the login user:
#
#   curl -fsSL https://raw.githubusercontent.com/asinagi/MZFoodTraker/deploy/gcp/deploy/vm/bootstrap.sh -o bootstrap.sh
#   sudo bash bootstrap.sh --site <host name>      # e.g. 34-64-236-178.sslip.io (the VM's public IP with dashes) or a domain
#
# Installs Docker from Ubuntu's own packages, opens only 80/443 besides SSH in the host firewall, keeps SSH key-only,
# limits log sizes, clones the deploy/vm branch to /srv/mzfoodtraker/repo and writes /etc/mzfoodtraker/compose.env
# (generated Oracle SYS password, never printed). It starts nothing: the database, the import and the service are started
# by the next steps in docs/deploy/GCP.md. Safe to run again (it keeps an existing compose.env and checkout).
set -euo pipefail
SITE=""
BRANCH="deploy/gcp"
REPO_URL="https://github.com/asinagi/MZFoodTraker.git"
while [ $# -gt 0 ]; do
  case "$1" in
    --site) SITE="$2"; shift 2;;
    --branch) BRANCH="$2"; shift 2;;
    *) echo "unknown option $1"; exit 2;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 2; }
[ -n "$SITE" ] || { echo "--site <host name> is required"; exit 2; }
OWNER="${SUDO_USER:?run with sudo from the login user}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq docker.io docker-compose-v2 git unattended-upgrades iptables-persistent >/dev/null
systemctl enable --now docker >/dev/null
usermod -aG docker "$OWNER"

# Docker and journald log limits (the compose file also caps each container at 3 x 10 MB).
mkdir -p /etc/docker /etc/systemd/journald.conf.d
[ -f /etc/docker/daemon.json ] || printf '{"log-driver":"json-file","log-opts":{"max-size":"10m","max-file":"3"}}\n' > /etc/docker/daemon.json
printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/90-mz.conf
systemctl restart systemd-journald docker

# Host firewall: allow HTTP/HTTPS (some images reject everything but SSH); 1521 and the app ports stay closed. The cloud
# firewall (docs/deploy/GCP.md) is the outer gate.
for port in 80 443; do
  iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null \
    || iptables -I INPUT 5 -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null     || iptables -I INPUT 1 -p tcp -m state --state NEW --dport "$port" -j ACCEPT
done
netfilter-persistent save >/dev/null

# SSH: keys only, no root login.
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/90-mz.conf
systemctl reload ssh

# Code, settings and backups.
mkdir -p /srv/mzfoodtraker/backup /etc/mzfoodtraker
# Settings: root-owned, readable by the login user's group only (docker compose reads them as that user; the docker group is
# root-equivalent anyway). Nobody else can read them.
chown root:"$(id -gn "$OWNER")" /etc/mzfoodtraker
chmod 750 /etc/mzfoodtraker
# The oracle container's account (54321) writes the Data Pump files; the group (setgid) lets the login user read and scp them.
chown 54321:"$(id -gn "$OWNER")" /srv/mzfoodtraker/backup
chmod 2770 /srv/mzfoodtraker/backup
if [ ! -d /srv/mzfoodtraker/repo/.git ]; then
  git clone -q --branch "$BRANCH" "$REPO_URL" /srv/mzfoodtraker/repo
fi
chown -R "$OWNER":"$OWNER" /srv/mzfoodtraker/repo
if [ ! -f /etc/mzfoodtraker/compose.env ]; then
  umask 077
  {
    echo "ORACLE_PWD=O$(openssl rand -hex 14)"
    echo "MZ_SITE_ADDRESS=$SITE"
    echo "MZ_APP_ENV_FILE=/etc/mzfoodtraker/app.env"
    echo "MZ_BACKUP_DIR=/srv/mzfoodtraker/backup"
  } > /etc/mzfoodtraker/compose.env
fi
chown root:"$(id -gn "$OWNER")" /etc/mzfoodtraker/compose.env
chmod 640 /etc/mzfoodtraker/compose.env
echo "bootstrap: done. Arch $(uname -m). Next: copy app.env to /etc/mzfoodtraker/app.env (docs/deploy/GCP.md)."
echo "bootstrap: log out and back in once so '$OWNER' can use docker without sudo."
