#!/usr/bin/env bash
# Checks a running install and says, in plain words, what works and what to fix.
# Run it on the server after "docker compose up -d", and again after any change:
#   bash check.sh
# It only reads things (and makes one short test sentence of speech); it changes nothing.
set -uo pipefail
cd "$(dirname "$0")"

PROBLEMS=0
ok()   { echo "  OK       $1"; }
info() { echo "  NOTE     $1"; }
bad()  { echo "  PROBLEM  $1"; [ -n "${2:-}" ] && echo "           Fix: $2"; PROBLEMS=$((PROBLEMS + 1)); }
val()  { { grep -E "^$1=" .env 2>/dev/null || true; } | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"; }
dc()   { docker compose "$@" 2>/dev/null; }
ast()  { dc exec -T asterisk asterisk -rx "$1"; }
sql()  { dc exec -T db psql -U postgres -d voiceagent -tAc "$1" | tr -d '\r'; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time "${2:-5}" "$1"; }

echo "== Server"
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  ok "Docker and docker compose are installed"
else
  bad "Docker or the compose plugin is missing" "install Docker: https://docs.docker.com/engine/install/"
  echo; echo "Stopped: nothing else can be checked without Docker."; exit 1
fi
if [ -f .env ]; then
  missing=""
  for k in POSTGRES_PASSWORD APP_DB_PASSWORD ARI_PASSWORD; do [ -n "$(val $k)" ] || missing="$missing $k"; done
  [ -z "$missing" ] && ok ".env has its passwords" || bad ".env is missing:$missing" "run: bash setup.sh"
else
  bad "No .env file" "run: bash setup.sh"
fi
for f in asterisk/pjsip_local.conf asterisk/ari_local.conf; do
  [ -f "$f" ] || bad "$f is missing" "run: bash setup.sh"
done
command -v curl >/dev/null || bad "curl is not installed (this check needs it)" "sudo apt install curl"

# Behind NAT? A private address on the network card and no public address in the SIP settings
# gives calls with no sound.
private=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' | head -n 1)
public=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -vE '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.|::1|fe80|$)' | grep -v ':' | head -n 1)
if [ -n "$public" ]; then
  ok "The server has a public IP on its network card ($public)"
elif grep -q '^external_media_address' asterisk/pjsip_local.conf 2>/dev/null; then
  ok "Behind NAT, public IP set: $(grep '^external_media_address' asterisk/pjsip_local.conf | cut -d= -f2 | tr -d ' ')"
elif [ -n "$private" ]; then
  bad "The server only has a private IP ($private) and no public IP is set, so calls may have no sound" \
      "rm asterisk/pjsip_local.conf && bash setup.sh <public-ip>   (new softphone passwords are printed)"
fi
if command -v ss >/dev/null; then
  ss -lun 2>/dev/null | grep -qE '[:.]5060\b' && ok "Listening for calls on UDP 5060" || bad "Nothing listens on UDP 5060 (Asterisk not running?)" "docker compose up -d"
fi
if command -v ufw >/dev/null && sudo -n ufw status 2>/dev/null | grep -q "Status: active"; then
  rules=$(sudo -n ufw status 2>/dev/null)
  echo "$rules" | grep -qE '^5060/udp|^5060 ' && ok "Firewall (ufw) allows UDP 5060" || bad "Firewall (ufw) blocks SIP" "sudo ufw allow 5060/udp"
  echo "$rules" | grep -qE '^10000:10999/udp' && ok "Firewall (ufw) allows call audio" || bad "Firewall (ufw) blocks call audio" "sudo ufw allow 10000:10999/udp"
else
  info "Also open UDP 5060 and UDP 10000-10999 in your cloud provider's firewall (this script cannot see it)"
fi

echo "== Services"
running=$(dc ps --status running --services)
want="asterisk app dashboard tts ollama db"
[ -n "$(val DASHBOARD_DOMAIN)" ] && want="$want caddy"
for s in $want; do
  echo "$running" | grep -qx "$s" && ok "$s is running" || bad "$s is not running" "docker compose up -d   then see: docker compose logs $s"
done

if dc exec -T db pg_isready -U postgres -d voiceagent >/dev/null; then
  ok "Database answers"
  if [ "$(sql "SELECT count(*) FROM information_schema.columns WHERE table_name = 'campaigns' AND column_name = 'kind'")" != "1" ]; then
    bad "Database is older than Week 5" "run the upgrades: README, \"Upgrading an existing install\""
  elif [ "$(sql "SELECT to_regclass('public.flows') IS NOT NULL")" != "t" ]; then
    bad "Database needs upgrade 002" "docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/002-flow-library.sql"
  elif [ "$(sql "SELECT pg_get_constraintdef(oid) LIKE '%manual%' FROM pg_constraint WHERE conname = 'calls_direction_check'")" != "t" ]; then
    bad "Database needs upgrade 003 (the Call button)" "docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/003-manual-calls.sql"
  elif [ "$(sql "SELECT to_regclass('public.do_not_call') IS NOT NULL")" != "t" ]; then
    bad "Database needs upgrade 004 (staff tools)" "docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/004-staff-tools.sql"
  else
    ok "Database is up to date"
  fi
  [ "$(sql "SELECT count(*) FROM users WHERE role = 'admin'")" -gt 0 ] 2>/dev/null \
    && ok "An admin login exists" \
    || bad "No admin login yet" "docker compose exec app python -m voiceagent.cli admin create you@example.com"
  n=$(sql "SELECT count(*) FROM phone_numbers WHERE number LIKE '+%'")
  [ "${n:-0}" -gt 0 ] 2>/dev/null && ok "$n real phone number(s) linked to a business" \
    || info "No real phone number linked yet (fine for softphone tests; see \"Connect your real phone number\")"
  staff=$(sql "SELECT b.name || ': ' || COALESCE(a.transfer_number, 'not set') FROM agents a JOIN businesses b ON b.id = a.business_id ORDER BY b.name")
  if [ -n "$staff" ]; then
    info "Staff numbers (transfers and the Call button ring these):"
    echo "$staff" | sed 's/^/             /'
  fi
else
  bad "Database does not answer" "docker compose logs db"
fi

model=$(val OLLAMA_MODEL); model=${model:-qwen3:4b-instruct}
if dc exec -T ollama ollama list | awk '{print $1}' | grep -qx "$model"; then
  ok "AI model $model is downloaded"
else
  bad "AI model $model is not downloaded" "docker compose exec ollama ollama pull $model"
fi

if [ "$(code http://127.0.0.1:7860/health)" = "200" ]; then
  ok "Call app answers"
  dc logs --tail 2000 app | grep -q "Ready for calls" && ok "Call app is ready for calls" \
    || info "Call app has not said \"Ready for calls\" yet (first start downloads the speech model; wait, then: docker compose logs -f app)"
  dc logs --tail 2000 app | grep -q "ARI_PASSWORD not set" && bad "Call app has no ARI password, outbound calls are off" "bash setup.sh, then docker compose up -d --force-recreate app dashboard"
else
  bad "Call app does not answer on 127.0.0.1:7860" "docker compose logs app"
fi

tts=$(curl -s -o /dev/null -w '%{http_code}' --max-time 30 -X POST -H 'Content-Type: application/json' \
      -d '{"text": "வணக்கம்"}' http://127.0.0.1:55000/synthesize)
[ "$tts" = "200" ] && ok "Tamil voice works (made a test sentence)" || bad "Tamil voice server does not work (HTTP $tts)" "docker compose logs tts"

page=$(curl -s --max-time 5 http://127.0.0.1:8080/login)
if echo "$page" | grep -q "thunaivi"; then
  ok "Dashboard answers on 127.0.0.1:8080"
elif [ -n "$page" ]; then
  bad "Another program answers on port 8080, not the dashboard" "stop that program (sudo ss -ltnp | grep 8080), then: docker compose restart dashboard"
else
  bad "Dashboard does not answer" "docker compose logs dashboard"
fi
domain=$(val DASHBOARD_DOMAIN)
if [ -n "$domain" ]; then
  [ "$(code "https://$domain/login" 15)" = "200" ] && ok "Dashboard works at https://$domain" \
    || bad "https://$domain does not open" "check the DNS A record points here, TCP 80 + 443 are open, and: docker compose logs caddy"
else
  info "No DASHBOARD_DOMAIN: open the dashboard with an SSH tunnel (README, \"Open the dashboard\")"
fi

echo "== Phone system (Asterisk)"
if ast "core show version" | grep -q Asterisk; then
  ok "$(ast 'core show version' | grep -o 'Asterisk [0-9.]*' | head -n 1) is running"
  ast "core show function CURL" | grep -q "Function 'CURL'" && ok "CURL is loaded (transfers and the Call button need it)" \
    || bad "Asterisk's CURL function is missing, so transfers and the Call button will not work" "docker compose logs asterisk | grep -i curl"
  ast "module show like chan_websocket" | grep -q "chan_websocket" && ok "Asterisk can send calls to the AI (chan_websocket)" \
    || bad "chan_websocket is not loaded, so the AI cannot hear calls" "docker compose logs asterisk | grep -i websocket"
  ast "dialplan show click-to-call" | grep -q "'s' =>" && ok "Call plan is loaded (with the Call button)" \
    || bad "Call plan is old or not loaded" "docker compose exec asterisk asterisk -rx \"dialplan reload\""
  ari=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -u "voiceagent:$(val ARI_PASSWORD)" http://127.0.0.1:8088/ari/asterisk/info)
  [ "$ari" = "200" ] && ok "ARI login works (outbound calls and the Call button)" \
    || bad "ARI login failed (HTTP $ari)" "bash setup.sh, then docker compose restart asterisk app dashboard"
  contacts=$(ast "pjsip show contacts")
  for e in 1001 1002; do
    echo "$contacts" | grep -qE "Contact: +$e/" && ok "Softphone $e is logged in" || info "Softphone $e is not logged in (log in with the app to test calls)"
  done
  if [ -n "$(val TRUNK_HOST)" ]; then
    if [ "$(val TRUNK_REGISTER)" = "no" ]; then
      ast "pjsip show endpoint trunk" | grep -qE "Endpoint: +trunk" && ok "Phone company (trunk) is set up (no login needed)" \
        || bad "Phone company (trunk) settings not loaded" "bash trunk.sh"
    else
      ast "pjsip show registrations" | grep -q "Registered" && ok "Phone company (trunk) is connected" \
        || bad "Phone company (trunk) is not connected" "check TRUNK_* in .env, run bash trunk.sh, then bash trunk.sh --status"
    fi
  else
    info "No phone company (trunk) yet: only softphone calls work"
  fi
else
  bad "Asterisk does not answer" "docker compose logs asterisk"
fi

echo
if [ "$PROBLEMS" -eq 0 ]; then
  echo "All good. Next: log in to softphone 1001 and dial 100 (README, \"Make a test call\")."
else
  echo "$PROBLEMS problem(s). Fix them from the top (later ones often go away), then run: bash check.sh"
fi
exit $([ "$PROBLEMS" -eq 0 ] && echo 0 || echo 1)
