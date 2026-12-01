#!/usr/bin/env bash
# OCI-DEPLOY-1: prepare a fresh Ubuntu 24.04 VM (Ampere A1 aarch64 or x86-64) once. Run as the default "ubuntu" user:
#
#   curl -fsSL https://raw.githubusercontent.com/asinagi/MZFoodTraker/deploy/oci/deploy/oci/bootstrap.sh -o bootstrap.sh
#   sudo bash bootstrap.sh --site <host name>      # e.g. 203-0-113-10.sslip.io (the VM's public IP with dashes) or a domain
#
# Installs Docker from Ubuntu's own packages, opens only 80/443 besides SSH in the host firewall, keeps SSH key-only,
# limits log sizes, clones the deploy/oci branch to /srv/mzfoodtraker/repo and writes /etc/mzfoodtraker/compose.env
# (generated Oracle SYS password, never printed). It starts nothing: the database, the import and the service are started
# by the next steps in docs/deploy/OCI.md. Safe to run again (it keeps an existing compose.env and checkout).
set -euo pipefail
SITE=""
BRANCH="deploy/oci"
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
OWNER="${SUDO_USER:-ubuntu}"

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

# Host firewall: Oracle's Ubuntu images reject everything but SSH; allow HTTP/HTTPS only (1521 and the app ports stay closed).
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
chmod 700 /etc/mzfoodtraker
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
echo "bootstrap: done. Arch $(uname -m). Next: copy app.env to /etc/mzfoodtraker/app.env (docs/deploy/OCI.md step 6)."
echo "bootstrap: log out and back in once so '$OWNER' can use docker without sudo."
