#!/usr/bin/env bash
# One-time setup: creates .env, the softphone logins and the ARI login, with random passwords.
# Usage: ./setup.sh [PUBLIC_IP]
#   PUBLIC_IP is only needed if the server is behind NAT (its public IP differs
#   from the IP on its network card). Most VPS servers don't need it.
# Safe to run again: existing files are kept.
set -euo pipefail
cd "$(dirname "$0")"

# Reads a fixed amount of randomness so no command in the pipe is cut off early (pipefail-safe).
rand() { head -c 1024 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-"${1:-24}"; }

if [ ! -f .env ]; then
  sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(rand)/" \
      -e "s/^APP_DB_PASSWORD=.*/APP_DB_PASSWORD=$(rand)/" \
      -e "s/^ARI_PASSWORD=.*/ARI_PASSWORD=$(rand)/" .env.example > .env
  chmod 600 .env
  echo "Created .env"
else
  echo ".env already exists, keeping it"
  if ! grep -q '^ARI_PASSWORD=' .env; then
    echo "ARI_PASSWORD=$(rand)" >> .env
    echo "Added ARI_PASSWORD to .env"
  fi
fi

# ARI login for the app (outbound calls), same password as in .env.
ARI_PASSWORD=$(grep '^ARI_PASSWORD=' .env | cut -d= -f2-)
ARI_LOCAL=asterisk/ari_local.conf
{
  echo "[voiceagent]"
  echo "type = user"
  echo "read_only = no"
  echo "password = $ARI_PASSWORD"
} > "$ARI_LOCAL"
chmod 644 "$ARI_LOCAL"   # Asterisk in the container must be able to read it

softphone() {  # softphone <extension> <display name> <password>
  echo
  echo "[$1](softphone)"
  echo "auth = $1-auth"
  echo "aors = $1"
  echo "callerid = $2 <$1>"
  echo
  echo "[$1-auth]"
  echo "type = auth"
  echo "auth_type = userpass"
  echo "username = $1"
  echo "password = $3"
  echo
  echo "[$1]"
  echo "type = aor"
  echo "max_contacts = 1"
}

LOCAL=asterisk/pjsip_local.conf
if [ ! -f "$LOCAL" ]; then
  CUSTOMER_PASSWORD=$(rand 20)
  STAFF_PASSWORD=$(rand 20)
  {
    echo "[transport-udp]"
    echo "type = transport"
    echo "protocol = udp"
    echo "bind = 0.0.0.0:5060"
    if [ -n "${1:-}" ]; then
      echo "external_media_address = $1"
      echo "external_signaling_address = $1"
      echo "local_net = 10.0.0.0/8"
      echo "local_net = 172.16.0.0/12"
      echo "local_net = 192.168.0.0/16"
    fi
    softphone 1001 "Test Customer" "$CUSTOMER_PASSWORD"
    softphone 1002 "Staff" "$STAFF_PASSWORD"
  } > "$LOCAL"
  chmod 644 "$LOCAL"
  echo
  echo "Softphone logins (save these). Server: <this server's public IP>:5060, UDP"
  echo "  Customer test phone:  username 1001  password $CUSTOMER_PASSWORD"
  echo "  Staff phone:          username 1002  password $STAFF_PASSWORD   (receives transfers)"
else
  echo "$LOCAL already exists, keeping it (softphone passwords are inside)"
fi

bash ./trunk.sh --no-reload
