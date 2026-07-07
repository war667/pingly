#!/bin/bash
# Pingly watchdog — ensures Docker Desktop and containers stay running.
COMPOSE_FILE="/Users/warr/claude_code/pingly/docker-compose.yml"
DOCKER="/usr/local/bin/docker"
LOG_TAG="pingly-watchdog"

# If Docker socket is unreachable, restart Docker Desktop.
if ! "$DOCKER" info &>/dev/null; then
    echo "$(date): Docker not running — launching Docker Desktop" | tee -a /tmp/pingly-watchdog.log
    open -a "Docker Desktop" 2>/dev/null || open -a "Docker" 2>/dev/null
    # Wait up to 60s for Docker to become ready.
    for i in $(seq 1 60); do
        sleep 1
        "$DOCKER" info &>/dev/null && break
    done
fi

# Bring containers up (no-op if already running).
if "$DOCKER" info &>/dev/null; then
    "$DOCKER" compose -f "$COMPOSE_FILE" up -d 2>&1 | tee -a /tmp/pingly-watchdog.log
else
    echo "$(date): Docker still not available after wait" | tee -a /tmp/pingly-watchdog.log
fi
