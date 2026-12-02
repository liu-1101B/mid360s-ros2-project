#!/usr/bin/env bash
# Record MID-360S lidar/IMU and run FAST-LIO. Ctrl+C performs a graceful save.
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/lib/project_env.sh"
mid360_source_ros

TAG="${1:-map}"
TAG="$(python3 -c 'import re,sys; print(re.sub(r"[^\w-]", "_", sys.argv[1], flags=re.UNICODE)[:48])' "${TAG}")"
[[ -n "${TAG}" ]] || TAG="map"
TS="$(date +%Y%m%d_%H%M%S)"
START_EPOCH="$(date +%s)"
mkdir -p "${MAPS_DIR}" "${BAGS_DIR}"
MAP="${MAPS_DIR}/${TAG}_${TS}.pcd"
BAG="${BAGS_DIR}/${TAG}_${TS}"

BAG_PID=""
FLIO_PID=""
CLEANED=0
STOP_REQUESTED=0
MEMORY_WARNED=0

stop_group() {
  local pid="$1" signal="$2"
  [[ -n "${pid}" ]] || return 0
  kill -"${signal}" -- "-${pid}" 2>/dev/null || kill -"${signal}" "${pid}" 2>/dev/null || true
}

wait_group() {
  local pid="$1" seconds="$2"
  [[ -n "${pid}" ]] || return 0
  for ((i=0; i<seconds*2; i++)); do
    local state
    state="$(ps -o stat= -p "${pid}" 2>/dev/null | tr -d ' ')"
    [[ -z "${state}" || "${state}" == Z* ]] && break
    sleep 0.5
  done
  stop_group "${pid}" KILL
  wait "${pid}" 2>/dev/null || true
}

cleanup() {
  local exit_code=$?
  [[ "${CLEANED}" -eq 1 ]] && return
  CLEANED=1
  trap - INT TERM EXIT
  echo
  echo "== 正在收尾 =="

  if [[ -n "${FLIO_PID}" ]] && kill -0 "${FLIO_PID}" 2>/dev/null; then
    echo "[1/3] 请求 FAST-LIO 保存地图: ${MAP}"
    if timeout 35 ros2 service call /map_save std_srvs/srv/Trigger >/tmp/mid360_map_save.log 2>&1 &&
       grep -q 'success=True' /tmp/mid360_map_save.log; then
      echo "地图保存服务返回成功"
    else
      echo "[警告] 地图保存未确认成功；原始 bag 保留用于离线重建"
      cat /tmp/mid360_map_save.log 2>/dev/null || true
    fi
  else
    echo "[1/3] FAST-LIO 已退出，跳过在线存图"
  fi

  echo "[2/3] 停止 rosbag2"
  if [[ -n "${BAG_PID}" ]] && kill -0 "${BAG_PID}" 2>/dev/null; then
    stop_group "${BAG_PID}" INT
    wait_group "${BAG_PID}" 20
  fi
  BAG_INFO_OK=0
  if [[ -d "${BAG}" ]]; then
    if ros2 bag info "${BAG}" >/tmp/mid360_bag_info.log 2>&1; then
      echo "bag 元数据可读取: ${BAG}"
      BAG_INFO_OK=1
    else
      echo "[警告] bag 元数据检查失败: ${BAG}"
      cat /tmp/mid360_bag_info.log 2>/dev/null || true
    fi
  else
    echo "[警告] bag 目录不存在: ${BAG}"
  fi

  echo "[3/3] 停止 FAST-LIO"
  if [[ -n "${FLIO_PID}" ]] && kill -0 "${FLIO_PID}" 2>/dev/null; then
    stop_group "${FLIO_PID}" TERM
    wait_group "${FLIO_PID}" 10
  fi
  [[ -f "${MAP}" ]] && ls -lh "${MAP}" || true

  # Keep experiment provenance next to the raw bag and the generated map.
  END_EPOCH="$(date +%s)"
  export MID360_META_TAG="${TAG}" MID360_META_STARTED="${START_EPOCH}" MID360_META_ENDED="${END_EPOCH}"
  export MID360_META_MAP="${MAP}" MID360_META_BAG="${BAG}" MID360_META_LIDAR_IP="${LIDAR_IP}"
  export MID360_META_IFACE="${LIDAR_IFACE}" MID360_META_ROS_DISTRO="${ROS_DISTRO}"
  export MID360_META_LIDAR_TOPIC="${LIDAR_TOPIC}" MID360_META_IMU_TOPIC="${IMU_TOPIC}"
  export MID360_META_BAG_VALID="${BAG_INFO_OK}"
  if [[ -d "${BAG}" || -f "${MAP}" ]]; then
    python3 "${SCRIPT_DIR}/write_experiment_metadata.py"
    echo "实验元数据已写入 bag 目录和地图旁的 metadata.json"
  else
    echo "[提示] 本次任务未生成 bag 或地图，跳过实验元数据写入"
  fi
  echo "采集收尾完成"
  return "${exit_code}"
}

request_stop() { STOP_REQUESTED=1; }
trap request_stop INT TERM
trap cleanup EXIT

echo "== 数据预检 =="
if ! timeout 12 python3 "${SCRIPT_DIR}/livox_health_check.py" --timeout 8 --lidar-topic "${LIDAR_TOPIC}" --imu-topic "${IMU_TOPIC}"; then
  echo "[错误] 雷达点云/IMU 数据不健康，拒绝开始采集" >&2
  exit 1
fi

FREE_GB="$(mid360_free_gb "${BAGS_DIR}")"
if (( FREE_GB < DISK_MIN_FREE_GB )); then
  echo "[错误] 磁盘剩余 ${FREE_GB}GiB，小于启动阈值 ${DISK_MIN_FREE_GB}GiB" >&2
  exit 1
fi
echo "磁盘剩余 ${FREE_GB}GiB；低于 ${DISK_STOP_FREE_GB}GiB 将自动停止"

if [[ ! -x "${FASTLIO_BIN}" ]]; then
  echo "[错误] FAST-LIO 可执行文件不存在或不可执行: ${FASTLIO_BIN}" >&2
  exit 1
fi
if [[ ! -f "${FASTLIO_CONFIG}" ]]; then
  echo "[错误] FAST-LIO 配置不存在: ${FASTLIO_CONFIG}" >&2
  exit 1
fi

echo "== 启动 rosbag2: ${BAG} =="
setsid ros2 bag record -o "${BAG}" "${LIDAR_TOPIC}" "${IMU_TOPIC}" &
BAG_PID=$!
sleep 2
if ! kill -0 "${BAG_PID}" 2>/dev/null; then
  echo "[错误] rosbag2 未能启动" >&2
  exit 1
fi

echo "== 启动 FAST-LIO，地图路径: ${MAP} =="
setsid "${FASTLIO_BIN}" --ros-args --params-file "${FASTLIO_CONFIG}" -p map_file_path:="${MAP}" &
FLIO_PID=$!
sleep 3
if ! kill -0 "${FLIO_PID}" 2>/dev/null; then
  echo "[错误] FAST-LIO 启动后立即退出" >&2
  exit 1
fi

echo "采集中。Ctrl+C 正常停止并保存；运行中每 5 秒检查磁盘余量。"
while [[ "${STOP_REQUESTED}" -eq 0 ]]; do
  if ! kill -0 "${FLIO_PID}" 2>/dev/null; then
    echo "[错误] FAST-LIO 已意外退出"
    break
  fi
  if ! kill -0 "${BAG_PID}" 2>/dev/null; then
    echo "[错误] rosbag2 已意外退出，为避免地图与原始数据不一致，停止采集"
    break
  fi
  FREE_GB="$(mid360_free_gb "${BAGS_DIR}")"
  if (( FREE_GB < DISK_STOP_FREE_GB )); then
    echo "[保护] 磁盘仅剩 ${FREE_GB}GiB，触发安全停止"
    break
  fi

  RSS_GB="$(mid360_rss_gb "${FLIO_PID}")"
  MEM_AVAILABLE_GB="$(mid360_mem_available_gb)"
  if (( RSS_GB >= FASTLIO_RSS_WARN_GB && MEMORY_WARNED == 0 )); then
    echo "[警告] FAST-LIO RSS 已达 ${RSS_GB}GiB（警戒线 ${FASTLIO_RSS_WARN_GB}GiB）"
    MEMORY_WARNED=1
  fi
  if (( RSS_GB >= FASTLIO_RSS_STOP_GB )); then
    echo "[保护] FAST-LIO RSS 达到 ${RSS_GB}GiB（停止线 ${FASTLIO_RSS_STOP_GB}GiB），触发安全停止"
    break
  fi
  if (( MEM_AVAILABLE_GB < SYSTEM_MEM_STOP_GB )); then
    echo "[保护] 系统可用内存仅剩 ${MEM_AVAILABLE_GB}GiB，触发安全停止"
    break
  fi
  sleep 5
done
