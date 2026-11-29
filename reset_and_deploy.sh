#!/usr/bin/env bash
# ==============================================================================
# Script Name: reset_and_deploy.sh
# Description: Diagnostics, teardown, port/proxy/volume cleanup, and rebuild
#              pipeline for km_lexicon (ports 8108 and 8000).
# ==============================================================================

set -euo pipefail

ENABLE_SYSTEMD=false
RUN_TESTS=true
NO_CACHE=true
PRUNE_VOLUMES=true

for arg in "$@"; do
    case "$arg" in
        --with-systemd) ENABLE_SYSTEMD=true ;;
        --skip-tests) RUN_TESTS=false ;;
        --cached-build) NO_CACHE=false ;;
        --keep-volumes) PRUNE_VOLUMES=false ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

LOG_DIR="logs"
mkdir -p "$LOG_DIR"
LOG_FILE="${LOG_DIR}/deployment_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=================================================="
echo " Reset & Deploy Pipeline for km_lexicon"
echo " Timestamp: $(date)"
echo "=================================================="

dump_diagnostics() {
    local label="$1"
    echo ""
    echo "--- Diagnostics: ${label} ---"
    ps aux | grep -E "8108|8000|docker-proxy|typesense|uvicorn" | grep -v "grep" || true
    echo ""
    docker ps -a --format "table {{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}" || true
    echo ""
    ss -tulpn | grep -E ":(8108|8000)\b" || true
    echo ""
    sudo lsof -i :8108 2>/dev/null || true
    sudo lsof -i :8000 2>/dev/null || true
    echo ""
    sudo iptables -t nat -L -n --line-numbers 2>/dev/null | grep -E "8108|8000" || true
}

port_is_listening() {
    local port="$1"
    ss -tulpn 2>/dev/null | grep -qE "[:.]${port}\b"
}

stop_and_remove_named_containers() {
    local names=(
        "typesense-server"
        "khmer_dict_typesense"
        "khmer_dict_api"
    )
    for cname in "${names[@]}"; do
        if docker ps -a --format '{{.Names}}' | grep -qx "$cname"; then
            echo "  -> Stopping and removing container: ${cname}"
            docker stop "$cname" 2>/dev/null || true
            docker rm -f "$cname" 2>/dev/null || true
        fi
    done

    # Also remove any leftover act CI containers if present
    local act_ids
    act_ids=$(docker ps -aq --filter "name=act-" 2>/dev/null || true)
    if [ -n "$act_ids" ]; then
        echo "  -> Removing leftover act containers: ${act_ids//$'\n'/ }"
        docker rm -f $act_ids 2>/dev/null || true
    fi
}

stop_containers_on_port() {
    local port="$1"
    local cids
    cids=$(docker ps -aq --filter "publish=${port}" 2>/dev/null || true)
    if [ -n "$cids" ]; then
        echo "  -> Force-removing containers publishing port ${port}: ${cids//$'\n'/ }"
        docker rm -f $cids 2>/dev/null || true
    fi
}

kill_host_listeners_on_port() {
    local port="$1"
    local pids
    pids=$(sudo lsof -t -i:"${port}" 2>/dev/null || true)
    if [ -n "$pids" ]; then
        echo "  -> Killing listeners on port ${port}: ${pids//$'\n'/ }"
        for pid in $pids; do
            sudo kill -9 "$pid" 2>/dev/null || true
        done
    fi
    sudo fuser -k "${port}/tcp" 2>/dev/null || true
}

reclaim_port() {
    local port="$1"
    echo "  -> Reclaiming TCP port ${port}..."
    stop_containers_on_port "$port"

    for attempt in 1 2 3; do
        kill_host_listeners_on_port "$port"
        sleep 1
        if ! port_is_listening "$port"; then
            echo "  -> Port ${port} is free (attempt ${attempt})."
            return 0
        fi
    done

    echo "  -> Port ${port} still bound; clearing docker-proxy and restarting Docker daemon..."
    sudo pkill -9 -f "docker-proxy.*${port}" 2>/dev/null || true
    sudo systemctl restart docker
    sleep 2

    stop_containers_on_port "$port"
    kill_host_listeners_on_port "$port"
    sleep 1

    if port_is_listening "$port"; then
        echo "ERROR: Unable to free port ${port} even after restarting Docker." >&2
        dump_diagnostics "failed-to-free-port-${port}"
        exit 1
    fi
    echo "  -> Port ${port} freed after Docker daemon reset."
}

echo -e "\n[1/5] Pre-teardown diagnostics & stopping conflicting systemd services..."
dump_diagnostics "before-teardown"

for svc in km-api.service km-lexicon-api.service km-lexicon-batch.service km-lexicon-typesense.service; do
    systemctl --user stop "$svc" 2>/dev/null || true
    sudo systemctl stop "$svc" 2>/dev/null || true
done

echo -e "\n[2/5] Tearing down compose stack, removing stray containers, and pruning volumes..."
docker compose down -v --remove-orphans 2>/dev/null || true
stop_and_remove_named_containers
sudo pkill -9 -f "uvicorn.*api_service:app\|uvicorn.*main:app\|typesense-server" 2>/dev/null || true

if [ "$PRUNE_VOLUMES" = true ]; then
    echo "  -> Pruning unused Docker volumes..."
    docker volume prune -f || true
fi

echo -e "\n[3/5] Reclaiming ports 8108 and 8000..."
reclaim_port 8108
reclaim_port 8000
dump_diagnostics "after-port-reclaim"

echo -e "\n[4/5] Rebuilding and starting km_lexicon containers..."
if [ "$NO_CACHE" = true ]; then
    docker compose build --no-cache
else
    docker compose build
fi
docker compose up -d
docker compose ps

echo "  -> Verifying host socket bindings on ports 8108 and 8000..."
sleep 3
if ! port_is_listening 8108; then
    echo "ERROR: Port 8108 is not listening! Logs:" >&2
    docker compose logs --tail=50 typesense || true
    exit 1
fi
if ! port_is_listening 8000; then
    echo "ERROR: Port 8000 is not listening! Logs:" >&2
    docker compose logs --tail=50 web || true
    exit 1
fi
echo "  -> Success! Ports 8108 and 8000 are active."

if [ "$RUN_TESTS" = true ]; then
    echo -e "\n  -> Executing test suite inside web container..."
    if docker compose ps --services --filter "status=running" | grep -qx "web"; then
        docker compose exec -T web pytest -n 0 -q -ra --tb=short
    else
        echo "  -> 'web' service not running; running pytest on host..."
        pytest -n 0 -q -ra --tb=short
    fi
fi

echo -e "\n[5/5] Managing systemd service state..."
if [ "$ENABLE_SYSTEMD" = true ]; then
    systemctl --user daemon-reload
    systemctl --user enable km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true
    systemctl --user start km-lexicon-api.service km-lexicon-batch.service 2>/dev/null || true
    echo "  -> Systemd services re-enabled and started."
else
    echo "  -> Systemd services left stopped (--with-systemd not specified)."
fi

echo "=================================================="
echo " Reset & Deploy Complete! Log: $LOG_FILE"
echo "=================================================="
