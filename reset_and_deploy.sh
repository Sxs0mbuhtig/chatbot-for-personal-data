#!/usr/bin/env bash
# ==============================================================================
# Script Name: reset_and_deploy.sh
# Description: Low-level hammer-jack recovery script for stubborn port 8000
#              bindings, orphaned uvicorn processes, and --no-cache rebuilds.
# ==============================================================================

set -euo pipefail

# Parse optional flags
ENABLE_SYSTEMD=false
RUN_TESTS=true

for arg in "$@"; do
    case $arg in
        --with-systemd) ENABLE_SYSTEMD=true ;;
        --skip-tests) RUN_TESTS=false ;;
    esac
done

# Define log file with timestamp
LOG_FILE="deployment_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=================================================="
echo " Hammer-Jack Reincarnation Pipeline for km_lexicon"
echo " Timestamp: $(date)"
echo "=================================================="

echo "[1/4] Terminating conflicting systemd user/system services..."
systemctl --user stop km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true
sudo systemctl stop km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true

echo -e "\n[2/4] Reclaiming port 8000 and killing stray uvicorn/python listeners..."
CURRENT_PID=$(lsof -t -i:8000 2>/dev/null || true)
if [ -n "$CURRENT_PID" ]; then
    echo "  -> Found active listener on port 8000 (PID: $CURRENT_PID)."
    PPID_VAL=$(ps -o ppid= -p "$CURRENT_PID" | tr -d ' ' || true)
    if [ -n "$PPID_VAL" ] && [ "$PPID_VAL" -ne 1 ]; then
        sudo kill -9 "$PPID_VAL" 2>/dev/null || true
    fi
    sudo kill -9 "$CURRENT_PID" 2>/dev/null || true
fi
sudo pkill -9 -f "uvicorn.*api_service:app\|uvicorn.*main:app" 2>/dev/null || true

# Force release port via fuser if any socket linger exists
for _ in {1..3}; do
    if sudo lsof -i :8000 >/dev/null 2>&1; then
        sudo fuser -k 8000/tcp 2>/dev/null || true
        sleep 1
    else
        break
    fi
done

echo -e "\n[3/4] Executing deep Docker teardown and --no-cache rebuild..."
docker compose down --remove-orphans --volumes 2>/dev/null || true
docker compose build --no-cache
docker compose up -d

# Verify socket binding
echo "  -> Verifying container socket binding on port 8000..."
sleep 3
if ! sudo lsof -i :8000 >/dev/null 2>&1; then
    echo "ERROR: Port 8000 is not bound by Docker! Inspect logs via 'docker compose logs'."
    exit 1
fi
echo "  -> Success! Container is successfully bound to port 8000."

if [ "$RUN_TESTS" = true ]; then
    echo -e "\n  -> Executing regression test suite..."
    docker compose exec -T app pytest tests/ -v
fi

echo -e "\n[4/4] Managing systemd service state..."
if [ "$ENABLE_SYSTEMD" = true ]; then
    systemctl --user daemon-reload
    systemctl --user enable km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true
    systemctl --user start km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true
    echo "  -> Systemd services re-enabled and started."
else
    echo "  -> Systemd services left stopped (--with-systemd not specified)."
fi

echo "=================================================="
echo " Hammer-Jack Deployment Complete! Log: $LOG_FILE"
echo "=================================================="
