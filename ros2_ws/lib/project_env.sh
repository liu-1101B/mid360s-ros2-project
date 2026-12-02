#!/usr/bin/env bash
# Shared runtime paths and ROS environment for the MID-360S project.
# This file is sourced by scripts under ros2_ws/.

_MID360_LIB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
_MID360_WS_DEFAULT="$(cd -- "${_MID360_LIB_DIR}/.." && pwd)"
MID360_PROJECT_ROOT="${MID360_PROJECT_ROOT:-$(cd -- "${_MID360_WS_DEFAULT}/.." && pwd)}"

_CONFIG_DEFAULT="${MID360_PROJECT_ROOT}/config/system.env"
_CONFIG_LOCAL="${MID360_PROJECT_ROOT}/config/system.local.env"
if [[ -f "${_CONFIG_DEFAULT}" ]]; then
  # shellcheck disable=SC1090
  source "${_CONFIG_DEFAULT}"
fi
if [[ -f "${_CONFIG_LOCAL}" ]]; then
  # shellcheck disable=SC1090
  source "${_CONFIG_LOCAL}"
fi

ROS_DISTRO="${ROS_DISTRO:-jazzy}"
ROS_SETUP="${ROS_SETUP:-/opt/ros/${ROS_DISTRO}/setup.bash}"
ROS_WS="${ROS_WS:-${MID360_PROJECT_ROOT}/ros2_ws}"
ROS_INSTALL_SETUP="${ROS_INSTALL_SETUP:-${ROS_WS}/install/setup.bash}"

LIDAR_IP="${LIDAR_IP:-192.168.1.157}"
LIDAR_HOST_IP="${LIDAR_HOST_IP:-192.168.1.50}"
LIDAR_IFACE="${LIDAR_IFACE:-end0}"
LIDAR_TOPIC="${LIDAR_TOPIC:-/livox/lidar}"
IMU_TOPIC="${IMU_TOPIC:-/livox/imu}"
DISK_MIN_FREE_GB="${DISK_MIN_FREE_GB:-8}"
DISK_STOP_FREE_GB="${DISK_STOP_FREE_GB:-4}"
FASTLIO_RSS_WARN_GB="${FASTLIO_RSS_WARN_GB:-8}"
FASTLIO_RSS_STOP_GB="${FASTLIO_RSS_STOP_GB:-16}"
SYSTEM_MEM_STOP_GB="${SYSTEM_MEM_STOP_GB:-2}"

MAPS_DIR="${MAPS_DIR:-${ROS_WS}/maps}"
BAGS_DIR="${BAGS_DIR:-${ROS_WS}/bags}"
LIVOX_LAUNCH="${LIVOX_LAUNCH:-${MID360_PROJECT_ROOT}/m360src/livox_ros_driver2-master/launch_ROS2/msg_MID360s_launch.py}"
LIVOX_CONFIG_SOURCE="${LIVOX_CONFIG_SOURCE:-${MID360_PROJECT_ROOT}/m360src/livox_ros_driver2-master/config/MID360s_config.json}"
LIVOX_CONFIG_RUNTIME="${LIVOX_CONFIG_RUNTIME:-${TMPDIR:-/tmp}/mid360s_config_${UID}.json}"
LIVOX_CONFIG_RENDERER="${LIVOX_CONFIG_RENDERER:-${MID360_PROJECT_ROOT}/ros2_ws/render_livox_config.py}"
FASTLIO_CONFIG="${FASTLIO_CONFIG:-${MID360_PROJECT_ROOT}/m360src/FAST_LIO-ROS2/config/mid360.yaml}"
FASTLIO_BIN="${FASTLIO_BIN:-${ROS_WS}/install/fast_lio/lib/fast_lio/fastlio_mapping}"

mid360_prepare_livox_config() {
  if [[ ! -f "${LIVOX_CONFIG_SOURCE}" ]]; then
    echo "[错误] 找不到 Livox SDK 配置模板: ${LIVOX_CONFIG_SOURCE}" >&2
    return 1
  fi
  if ! python3 "${LIVOX_CONFIG_RENDERER}" \
      --source "${LIVOX_CONFIG_SOURCE}" \
      --output "${LIVOX_CONFIG_RUNTIME}" \
      --lidar-ip "${LIDAR_IP}" \
      --host-ip "${LIDAR_HOST_IP}"; then
    echo "[错误] 无法根据统一配置生成 Livox SDK 配置" >&2
    return 1
  fi
  export MID360_LIVOX_CONFIG="${LIVOX_CONFIG_RUNTIME}"
}

mid360_source_ros() {
  if [[ ! -f "${ROS_SETUP}" ]]; then
    echo "[错误] 找不到 ROS 环境: ${ROS_SETUP}" >&2
    return 1
  fi
  if [[ ! -f "${ROS_INSTALL_SETUP}" ]]; then
    echo "[错误] 找不到工作区环境: ${ROS_INSTALL_SETUP}" >&2
    return 1
  fi
  # ROS/colcon 的 setup 脚本引用未加保护的可选变量
  # (AMENT_TRACE_SETUP_FILES / COLCON_TRACE)，与 `set -u` 不兼容，
  # 因此 source 期间临时关闭 nounset，完成后按调用者原状态恢复
  # （不改变调用者的 -u 开关状态）。
  local _mid360_nounset_was_off=0
  case "$-" in *u*) ;; *) _mid360_nounset_was_off=1 ;; esac
  set +u
  # shellcheck disable=SC1090
  source "${ROS_SETUP}"
  # shellcheck disable=SC1090
  source "${ROS_INSTALL_SETUP}"
  if [[ "${_mid360_nounset_was_off}" -eq 1 ]]; then
    set +u
  else
    set -u
  fi
}

mid360_free_gb() {
  local target="${1:-${BAGS_DIR}}"
  df -Pk "${target}" | awk 'NR==2 {printf "%d", $4 / 1024 / 1024}'
}

mid360_rss_gb() {
  local pid="$1" rss_kb
  rss_kb="$(awk '/^VmRSS:/ {print $2}' "/proc/${pid}/status" 2>/dev/null || true)"
  [[ "${rss_kb}" =~ ^[0-9]+$ ]] || { echo 0; return; }
  echo $((rss_kb / 1024 / 1024))
}

mid360_mem_available_gb() {
  local kb
  kb="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo 2>/dev/null || true)"
  [[ "${kb}" =~ ^[0-9]+$ ]] || { echo 0; return; }
  echo $((kb / 1024 / 1024))
}
