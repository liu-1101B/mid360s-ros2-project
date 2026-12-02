#!/usr/bin/env bash
# Start the Livox MID-360S driver after checking network reachability.
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/project_env.sh
source "${SCRIPT_DIR}/lib/project_env.sh"
mid360_source_ros

echo "== 网络预检 =="
if ! ip link show "${LIDAR_IFACE}" >/dev/null 2>&1; then
  echo "[错误] 找不到网卡 ${LIDAR_IFACE}" >&2
  exit 1
fi
if ! ping -I "${LIDAR_IFACE}" -c 2 -W 2 "${LIDAR_IP}" >/dev/null 2>&1; then
  echo "[错误] 雷达 ${LIDAR_IP} 不可达；检查 PoE、电缆和 ${LIDAR_IFACE}" >&2
  exit 1
fi
echo "雷达 ${LIDAR_IP} 可达"
mid360_prepare_livox_config
exec ros2 launch "${LIVOX_LAUNCH}"
