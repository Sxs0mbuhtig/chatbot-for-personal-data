#!/usr/bin/env bash
# ==============================================================================
# Script Name: stop_all_containers.sh
# Description: Stops km-* auto-restart units and docker.service first to break
#              unless-stopped restart loops, purges orphaned containerd (moby)
#              tasks/shims/proxies/port-8108 listeners, and optionally
#              restarts Docker cleanly to remove any remaining containers.
# ==============================================================================

set -Eeuo pipefail

DRY_RUN=false
START_DOCKER_AFTER=true

for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=true ;;
        --leave-stopped) START_DOCKER_AFTER=false ;;
        --start-docker) START_DOCKER_AFTER=true ;;
        *)
            echo "Unknown option: $arg" >&2
            echo "Usage: $0 [--dry-run] [--leave-stopped | --start-docker]" >&2
            exit 1
            ;;
    esac
done

run_cmd() {
    if [ "$DRY_RUN" = true ]; then
        echo "[DRY-RUN] $*"
    else
        "$@"
    fi
}

docker_socket_path() {
    if [ -S /run/docker.sock ]; then
        echo "/run/docker.sock"
    elif [ -S /var/run/docker.sock ]; then
        echo "/var/run/docker.sock"
    else
        echo ""
    fi
}

docker_api_ready() {
    local sock
    sock=$(docker_socket_path)
    [ -n "$sock" ] && sudo docker info >/dev/null 2>&1
}

wait_for_docker_api() {
    local attempts="${1:-10}"
    local i
    for ((i = 1; i <= attempts; i++)); do
        if docker_api_ready; then
            return 0
        fi
        sleep 1
    done
    return 1
}

purge_moby_tasks_and_shims() {
    local moby_out task_ids tid

    if ! command -v ctr >/dev/null 2>&1; then
        return 0
    fi

    moby_out=$(sudo ctr -n moby tasks ls 2>/dev/null || true)
    task_ids=$(printf '%s\n' "$moby_out" | awk 'NR>1 && $1 != "" {print $1}' || true)

    for tid in $task_ids; do
        echo "Killing containerd (moby) task: ${tid}"
        run_cmd sudo ctr -n moby tasks kill --signal SIGKILL "$tid" || true
        if [ "$DRY_RUN" = false ]; then
            sleep 1
        fi
        run_cmd sudo ctr -n moby tasks rm -f "$tid" || true
        if sudo ctr -n moby containers info "$tid" >/dev/null 2>&1; then
            run_cmd sudo ctr -n moby containers rm "$tid" || true
        fi
        if systemctl list-units --all --no-pager --plain 2>/dev/null | awk '{print $1}' | grep -qx "docker-${tid}.scope"; then
            run_cmd sudo systemctl stop "docker-${tid}.scope" || true
        fi
        run_cmd sudo pkill -9 -f "[c]ontainerd-shim-runc-v2.*${tid}" || true
    done

    # Kill any standalone typesense-server or docker-proxy processes holding port 8108
    local stray_pids pid comm_name
    stray_pids=$(ps -ef | awk '/[o]pt\/typesense-server|[t]ypesense-server|[u]sr\/bin\/docker-proxy.*-host-port 8108/ {print $2}' | sort -u || true)
    for pid in $stray_pids; do
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            comm_name=$(ps -p "$pid" -o comm= 2>/dev/null || echo "unknown")
            echo "Killing stray process PID=${pid} (${comm_name})"
            run_cmd sudo kill -9 "$pid" || true
        fi
    done
}

stop_all_docker_containers() {
    local all_cids running_cids cid

    if ! docker_api_ready; then
        echo "[WARN] Docker API socket not ready; skipping docker CLI container removal."
        return 0
    fi

    all_cids=$(sudo docker ps -aq 2>/dev/null || true)
    if [ -z "$all_cids" ]; then
        echo "No Docker containers present."
        return 0
    fi

    for cid in $all_cids; do
        run_cmd sudo docker update --restart=no "$cid" || true
    done

    running_cids=$(sudo docker ps -q 2>/dev/null || true)
    if [ -n "$running_cids" ]; then
        echo "Stopping running Docker containers: ${running_cids//$'\n'/ }"
        # shellcheck disable=SC2086
        run_cmd sudo docker stop -t 5 $running_cids || true
    fi

    echo "Force-removing all Docker containers: ${all_cids//$'\n'/ }"
    # shellcheck disable=SC2086
    run_cmd sudo docker rm -f $all_cids || true
}

echo "=== 1. Scanning Containers, ctr Tasks, and Systemd Units ==="
if docker_api_ready; then
    echo "--- sudo docker ps -a --no-trunc ---"
    sudo docker ps -a --no-trunc || true
    for cid in $(sudo docker ps -aq 2>/dev/null || true); do
        sudo docker inspect -f '{{.Id}} {{.Name}} state={{.State.Status}} restart={{.HostConfig.RestartPolicy.Name}} ports={{json .HostConfig.PortBindings}} nets={{range $k,$v := .NetworkSettings.Networks}}{{$k}}={{$v.IPAddress}} {{end}}' "$cid" || true
    done
else
    echo "[WARN] Docker API socket (/run/docker.sock or /var/run/docker.sock) is unavailable right now."
fi

echo "--- Active containerd (moby) tasks ---"
sudo ctr -n moby tasks ls 2>/dev/null || true

echo "--- Running / activating km-*, docker, containerd, typesense units ---"
systemctl list-units --state=running,activating --no-pager 2>/dev/null | grep -E "km-|docker|containerd|typesense" || true

echo ""
echo "=== 2. Stopping km-* Units and docker.service First (Preventing Restart Loops) ==="
km_units=$(systemctl list-units --state=running,activating --no-pager --plain 2>/dev/null | awk '$1 ~ /^km-.*\.service$/ {print $1}' || true)
for unit in $km_units; do
    echo "Stopping systemd unit: ${unit}"
    run_cmd sudo systemctl stop "$unit" || true
done

if systemctl list-unit-files snap.docker.dockerd.service >/dev/null 2>&1 && systemctl is-active --quiet snap.docker.dockerd.service; then
    echo "Stopping conflicting snap.docker.dockerd.service"
    run_cmd sudo systemctl stop snap.docker.dockerd.service || true
fi

if systemctl is-active --quiet docker.service; then
    echo "Stopping docker.service before killing containerd tasks..."
    run_cmd sudo systemctl stop docker.service || true
    if [ "$DRY_RUN" = false ]; then
        sleep 1
    fi
fi

echo ""
echo "=== 3. Purging Orphaned containerd (moby) Tasks, Shims & Port 8108 Listeners ==="
purge_moby_tasks_and_shims

if [ "$START_DOCKER_AFTER" = true ]; then
    echo ""
    echo "=== 4. Restarting Docker Socket/Daemon & Removing Any Remaining Containers ==="
    run_cmd sudo systemctl restart docker.socket || true
    run_cmd sudo systemctl start docker.service || true

    if [ "$DRY_RUN" = false ]; then
        if wait_for_docker_api 10; then
            echo "Docker API is live on $(docker_socket_path)."
            stop_all_docker_containers
            # Re-purge in case stopping containers left any stray task
            purge_moby_tasks_and_shims
        else
            echo "[WARN] Docker API socket did not come up within timeout."
        fi
    fi
fi

echo ""
echo "=== 5. Post-Stop Verification ==="
sudo ctr -n moby tasks ls 2>/dev/null || true
if docker_api_ready; then
    sudo docker ps -a --no-trunc || true
fi
sudo ss -tlpn 2>/dev/null | grep -E ":8108\b" || echo "Port 8108 is not listening."
systemctl list-units --state=running,activating --no-pager 2>/dev/null | grep -E "km-|typesense" || echo "No active/activating km- or typesense units."
