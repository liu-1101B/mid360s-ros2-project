#!/usr/bin/env bash
# Livox driver supervisor: process liveness is not enough; verify actual ROS data.
set -uo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/lib/project_env.sh"

mid360_source_ros || exit 1
mkdir -p "${ROS_WS}/log"
DRIVER_PID=""
STOP=0

stop_driver() {
  if [[ -n "${DRIVER_PID}" ]] && kill -0 "${DRIVER_PID}" 2>/dev/null; then
    kill -TERM -- "-${DRIVER_PID}" 2>/dev/null || kill -TERM "${DRIVER_PID}" 2>/dev/null || true
    for _ in {1..10}; do
      kill -0 "${DRIVER_PID}" 2>/dev/null || break
      sleep 1
    done
    if kill -0 "${DRIVER_PID}" 2>/dev/null; then
      kill -KILL -- "-${DRIVER_PID}" 2>/dev/null || kill -KILL "${DRIVER_PID}" 2>/dev/null || true
    fi
    wait "${DRIVER_PID}" 2>/dev/null || true
  fi
  DRIVER_PID=""
}

trap 'STOP=1; stop_driver' INT TERM EXIT

echo "[livox-supervisor] waiting for ${LIDAR_IFACE} and ${LIDAR_IP}"
for _ in {1..60}; do
  [[ "${STOP}" -eq 1 ]] && exit 0
  if ip link show "${LIDAR_IFACE}" 2>/dev/null | grep -q LOWER_UP &&
     ping -I "${LIDAR_IFACE}" -c 1 -W 2 "${LIDAR_IP}" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

while [[ "${STOP}" -eq 0 ]]; do
  if ! ip link show "${LIDAR_IFACE}" 2>/dev/null | grep -q LOWER_UP ||
     ! ping -I "${LIDAR_IFACE}" -c 1 -W 2 "${LIDAR_IP}" >/dev/null 2>&1; then
    echo "[livox-supervisor] network unavailable; retry in 5s"
    sleep 5
    continue
  fi

  echo "[livox-supervisor] launching driver"
  if ! mid360_prepare_livox_config; then
    echo "[livox-supervisor] invalid SDK config; retry in 30s"
    sleep 30
    continue
  fi
  setsid ros2 launch "${LIVOX_LAUNCH}" &
  DRIVER_PID=$!
  # SDK discovery/initialization may take ~20s on a cold boot.
  sleep 25
  if [[ "${STOP}" -eq 0 ]] && kill -0 "${DRIVER_PID}" 2>/dev/null &&
     ! timeout 12 python3 "${SCRIPT_DIR}/livox_health_check.py" --timeout 8 --lidar-topic "${LIDAR_TOPIC}" --imu-topic "${IMU_TOPIC}"; then
    echo "[livox-supervisor] no sensor data after startup grace period; restarting"
    stop_driver
  fi

  while [[ "${STOP}" -eq 0 ]] && kill -0 "${DRIVER_PID}" 2>/dev/null; do
    sleep 15
    [[ "${STOP}" -eq 1 ]] && break
    if ! timeout 12 python3 "${SCRIPT_DIR}/livox_health_check.py" --timeout 8 --lidar-topic "${LIDAR_TOPIC}" --imu-topic "${IMU_TOPIC}"; then
      echo "[livox-supervisor] driver alive but ROS data unhealthy; restarting"
      stop_driver
      break
    fi
  done

  if [[ "${STOP}" -eq 0 ]]; then
    stop_driver
    echo "[livox-supervisor] driver stopped/unhealthy; retry in 5s"
    sleep 5
  fi
done
