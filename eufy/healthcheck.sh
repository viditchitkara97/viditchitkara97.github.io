#!/usr/bin/env bash
# Cron healthcheck (every 15 min): HA container + HTTP, logger (if token
# configured), Tailscale, disk. Restarts a stopped HA container; only logs
# HTTP failures to avoid restart loops. Log: /var/log/eufy-c28-health.log
set -uo pipefail

BASE="${INSTALL_DIR:-/opt/eufy-c28}"
LOG="/var/log/eufy-c28-health.log"
ts() { date -Is; }

cd "$BASE" 2>/dev/null || { echo "$(ts) FAIL install dir $BASE missing" >>"$LOG"; exit 1; }

if ! docker ps --format '{{.Names}}' | grep -qx homeassistant; then
  echo "$(ts) WARN homeassistant container not running, starting" >>"$LOG"
  docker compose up -d homeassistant >>"$LOG" 2>&1 || true
fi

code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8123/ || echo 000)"
if [[ "$code" != "200" && "$code" != "302" ]]; then
  echo "$(ts) WARN HA HTTP $code on 127.0.0.1:8123" >>"$LOG"
fi

if grep -qs '^HA_TOKEN=.\+' "$BASE/.env"; then
  if ! docker ps --format '{{.Names}}' | grep -qx eufy-c28-logger; then
    echo "$(ts) WARN logger not running, starting" >>"$LOG"
    docker compose --profile logger up -d logger >>"$LOG" 2>&1 || true
  fi
fi

if command -v tailscale >/dev/null && ! tailscale status >/dev/null 2>&1; then
  echo "$(ts) WARN tailscale not connected" >>"$LOG"
fi

use="$(df --output=pcent / | tail -1 | tr -dc '0-9')"
if [[ -n "$use" && "$use" -ge 85 ]]; then
  echo "$(ts) WARN disk ${use}% full" >>"$LOG"
fi
exit 0
