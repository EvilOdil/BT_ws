#!/bin/bash
# Container entrypoint: source ROS2, start zenoh bridge, exec robot-bt.
set -euo pipefail

source /opt/ros/humble/setup.bash

if [ ! -f /opt/mola_msgs_from_apt ] && [ -f /opt/ros2_ws/install/setup.bash ]; then
    source /opt/ros2_ws/install/setup.bash
    echo "[entrypoint] Sourced mola_msgs overlay workspace"
fi

ZENOH_BACKEND_IP="${ZENOH_BACKEND_IP:-192.168.8.181}"
ZENOH_BACKEND_PORT="${ZENOH_BACKEND_PORT:-7447}"
ZENOH_ENDPOINT="tcp/${ZENOH_BACKEND_IP}:${ZENOH_BACKEND_PORT}"

echo "[entrypoint] Starting zenoh-bridge-ros2dds -> ${ZENOH_ENDPOINT}"
zenoh-bridge-ros2dds -e "${ZENOH_ENDPOINT}" 2>&1 | sed -u 's/^/[zenoh] /' &
ZENOH_PID=$!

echo "[entrypoint] Waiting for ${ZENOH_BACKEND_IP}:${ZENOH_BACKEND_PORT} ..."
WAIT=0
until nc -z "${ZENOH_BACKEND_IP}" "${ZENOH_BACKEND_PORT}" 2>/dev/null; do
    if [ "${WAIT}" -ge 30 ]; then
        echo "[entrypoint] WARN: backend unreachable after 30s, continuing"
        break
    fi
    sleep 2
    WAIT=$((WAIT + 2))
done

if nc -z "${ZENOH_BACKEND_IP}" "${ZENOH_BACKEND_PORT}" 2>/dev/null; then
    echo "[entrypoint] Backend reachable, giving bridge 2s to handshake"
    sleep 2
fi

if ! kill -0 "${ZENOH_PID}" 2>/dev/null; then
    echo "[entrypoint] ERROR: zenoh-bridge-ros2dds died on startup"
    exit 1
fi

echo $$ > /tmp/robot_bt.pid

CONFIG_PATH="${1:-config/default.yaml}"
echo "[entrypoint] exec robot-bt ${CONFIG_PATH}"
exec robot-bt "${CONFIG_PATH}"
