#!/usr/bin/env bash
# One-command install on a fresh Ubuntu 22.04/24.04 server (tested target: Oracle Cloud
# "Always Free" Ampere A1, which is ARM; also works on normal Intel/AMD servers).
#   Copy this folder to the server, then:  sudo bash install.sh
# It installs Docker, opens the phone ports in the server's own firewall, runs setup.sh with
# the public IP, starts everything and downloads the AI model. Safe to run again.
# The cloud firewall (Oracle: subnet -> Security List) must ALSO allow UDP 5060 and
# UDP 10000-10999; this script cannot change that.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo bash install.sh"; exit 1; }
RUN_AS=${SUDO_USER:-root}

echo "== 1. Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
[ "$RUN_AS" != root ] && usermod -aG docker "$RUN_AS" || true
systemctl enable --now docker >/dev/null

echo "== 2. Server firewall (phone ports)"
# Oracle's Ubuntu images block everything except SSH with iptables. Add our ports before
# the REJECT rule and save them so they survive a reboot.
open_port() {  # open_port <proto> <port or range a:b>
  iptables -C INPUT -p "$1" --dport "$2" -j ACCEPT 2>/dev/null && return
  local n
  n=$(iptables -L INPUT --line-numbers -n | awk '$2 == "REJECT" {print $1; exit}')
  if [ -n "$n" ]; then
    iptables -I INPUT "$n" -p "$1" --dport "$2" -j ACCEPT
  else
    iptables -A INPUT -p "$1" --dport "$2" -j ACCEPT
  fi
}
open_port udp 5060
open_port udp 10000:10999
open_port tcp 80          # only used by Caddy (HTTPS dashboard with a domain)
open_port tcp 443
if command -v netfilter-persistent >/dev/null; then
  netfilter-persistent save >/dev/null 2>&1 || true
elif [ -d /etc/iptables ]; then
  iptables-save > /etc/iptables/rules.v4
fi
command -v ufw >/dev/null && ufw status | grep -q "Status: active" && {
  ufw allow 5060/udp; ufw allow 10000:10999/udp; ufw allow 80/tcp; ufw allow 443/tcp; } >/dev/null || true

echo "== 3. Settings and phone logins"
PUBLIC_IP=${PUBLIC_IP:-$(curl -fsS https://api.ipify.org || true)}
PRIVATE_IP=$(hostname -I | awk '{print $1}')
if [ -n "$PUBLIC_IP" ] && [ "$PUBLIC_IP" != "$PRIVATE_IP" ]; then
  echo "Public IP $PUBLIC_IP (server is behind NAT, as on Oracle)"
  sudo -u "$RUN_AS" bash ./setup.sh "$PUBLIC_IP"
else
  sudo -u "$RUN_AS" bash ./setup.sh
fi

echo "== 4. Start (first time: downloads and builds, 10-20 minutes)"
docker compose up -d --build
MODEL=$(grep '^OLLAMA_MODEL=' .env | cut -d= -f2-)
MODEL=${MODEL:-qwen3:4b-instruct}
for try in 1 2 3; do
  docker compose exec -T ollama ollama pull "$MODEL" && break || sleep 10
done

echo "== 5. Check"
sleep 20
bash ./check.sh || true
echo
echo "Next: create your admin login:"
echo "  docker compose exec app python -m voiceagent.cli admin create you@example.com"
