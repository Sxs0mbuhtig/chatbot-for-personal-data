#!/usr/bin/env bash
# ==============================================================================
# Script Name: reset_and_deploy.sh
# Description: Low-level hammer-jack recovery script for stubborn port 8000/8108
#              bindings, stray containers/processes, stale proxies, and rebuilds.
# ==============================================================================

set -euo pipefail

ENABLE_SYSTEMD=false
RUN_TESTS=true

for arg in "$@"; do
    case "$arg" in
        --with-systemd) ENABLE_SYSTEMD=true ;;
        --skip-tests) RUN_TESTS=false ;;
    esac
done

LOG_DIR="logs"
mkdir -p "$LOG_DIR"
LOG_FILE="${LOG_DIR}/deployment_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=================================================="
echo " Hammer-Jack Reincarnation Pipeline for km_lexicon"
echo " Timestamp: $(date)"
echo "=================================================="

echo "[1/4] Stopping conflicting systemd services..."
for svc in km-api.service km-lexicon-api.service km-lexicon-batch.service km-lexicon-typesense.service; do
    systemctl --user stop "$svc" 2>/dev/null || true
    sudo systemctl stop "$svc" 2>/dev/null || true
done

stop_containers_on_port() {
    local port="$1"
    local cids
    cids=$(docker ps -aq --filter "publish=${port}" 2>/dev/null || true)
    if [ -n "$cids" ]; then
        echo "  -> Removing containers publishing port ${port}: ${cids//$'
'/ }"
        docker rm -f $cids 2>/dev/null || true
    fi
}

reclaim_port() {
    local port="$1"
    echo "  -> Reclaiming TCP port ${port}..."
    stop_containers_on_port "$port"
    for _ in {1..4}; do
        local pids
        pids=$(sudo lsof -t -i:"${port}" 2>/dev/null || true)
        if [ -n "$pids" ]; then
            for pid in $pids; do
                local ppid
                ppid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ' || true)
                if [ -n "$ppid" ] && [ "$ppid" -gt 1 ]; then
                    sudo kill -9 "$ppid" 2>/dev/null || true
                fi
                sudo kill -9 "$pid" 2>/dev/null || true
            done
        fi
        sudo fuser -k "${port}/tcp" 2>/dev/null || true
        if ! sudo ss -tulpn "sport = :${port}" 2>/dev/null | grep -q ":${port}\b"; then
            return 0
        fi
        sleep 1
    done

    echo "  -> Port ${port} still bound after process/container cleanup; resetting docker-proxy/daemon..."
    sudo pkill -9 -f "docker-proxy.*${port}" 2>/dev/null || true
    sudo systemctl restart docker
    sleep 2
}

echo -e "\n[2/4] Teardown existing compose stack & reclaiming ports 8108 and 8000..."
docker compose down --remove-orphans --volumes 2>/dev/null || true
docker rm -f khmer_dict_typesense khmer_dict_api typesense-server 2>/dev/null || true
sudo pkill -9 -f "uvicorn.*api_service:app\|uvicorn.*main:app\|typesense-server" 2>/dev/null || true
reclaim_port 8108
reclaim_port 8000

echo -e "\n[3/4] Executing --no-cache build and startup..."
docker compose build --no-cache
docker compose up -d

echo "  -> Verifying container socket bindings on ports 8108 and 8000..."
sleep 3
if ! sudo ss -tulpn "sport = :8108" 2>/dev/null | grep -q ":8108\b"; then
    echo "ERROR: Port 8108 is not bound! Inspect logs via 'docker compose logs typesense'."
    exit 1
fi
if ! sudo ss -tulpn "sport = :8000" 2>/dev/null | grep -q ":8000\b"; then
    echo "ERROR: Port 8000 is not bound! Inspect logs via 'docker compose logs'."
    exit 1
fi
echo "  -> Success! Ports 8108 and 8000 are active."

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
