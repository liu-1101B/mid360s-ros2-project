#!/bin/bash
# 机器狗边走边采集：FAST-LIO 实时建图 + 全程 bag 录制
# 用法:
#   ~/ros2_ws/start_mapping.sh              # 默认标签 map
#   ~/ros2_ws/start_mapping.sh A栋走廊      # 自定义标签
# 停止: Ctrl+C → 自动: 存地图(pcd) + 停bag(mcap) + 停节点
# 产物: ~/ros2_ws/maps/<标签>_<时间>.pcd   （全局点云地图）
#       ~/ros2_ws/bags/<标签>_<时间>/      （原始雷达+IMU，可离线重跑建图）
# 前提: 雷达驱动已在跑（开机自启；确认: ros2 topic hz /livox/lidar ~10Hz）
set -e

TAG="${1:-map}"
TS=$(date +%Y%m%d_%H%M%S)
MAP_DIR=~/ros2_ws/maps
BAG_DIR=~/ros2_ws/bags
mkdir -p "$MAP_DIR" "$BAG_DIR"
MAP="$MAP_DIR/${TAG}_${TS}.pcd"
BAG="$BAG_DIR/${TAG}_${TS}"
CONFIG=/home/lab006/m360src/FAST_LIO-ROS2/config/mid360.yaml
FASTLIO=/home/lab006/ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping

source /opt/ros/jazzy/setup.bash
source /home/lab006/ros2_ws/install/setup.bash

BAG_PID=""
FLIO_PID=""
CLEANED=0
cleanup() {
  if [ "$CLEANED" -eq 1 ]; then return; fi
  CLEANED=1
  echo ""
  echo "== [1/3] 保存全局地图..."
  if [ -n "$FLIO_PID" ] && timeout 25 ros2 service call /map_save std_srvs/srv/Trigger 2>/dev/null | grep -q 'success=True'; then
    echo "地图已保存: $MAP"
  else
    echo "[警告] 地图保存失败（节点可能已退出）。bag 已保留，可离线重跑建图。"
  fi
  echo "== [2/3] 停止 bag 录制..."
  if [ -n "$BAG_PID" ]; then kill "$BAG_PID" 2>/dev/null || true; fi
  for _ in $(seq 1 20); do kill -0 "$BAG_PID" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$BAG_PID" 2>/dev/null || true
  echo "bag 已保存: $BAG"
  echo "== [3/3] 停止建图节点..."
  if [ -n "$FLIO_PID" ]; then kill "$FLIO_PID" 2>/dev/null || true; fi
  for _ in $(seq 1 20); do kill -0 "$FLIO_PID" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$FLIO_PID" 2>/dev/null || true
  echo "== 采集完成 =="
  ls -la "$MAP" 2>/dev/null || true
}

echo "== 数据预检 =="
if ! timeout 15 ros2 topic hz /livox/lidar 2>/dev/null | grep -q 'average rate'; then
  echo "[错误] /livox/lidar 没有数据！先确认驱动: systemctl --user status livox-lidar"
  exit 1
fi
echo "雷达数据正常 ✅"

# 磁盘保护：bag 约 300MB/分钟，剩余 < 8GB 时拦下（约可录 25 分钟）
AVAIL_KB=$(df -k "$BAG_DIR" | awk 'NR==2{print $4}')
if [ "$AVAIL_KB" -lt 8388608 ]; then
  echo "[错误] 磁盘剩余不足 8GB（当前 $((AVAIL_KB/1024/1024))GB），bag 约 300MB/分钟，先清理再采。"
  echo "        清理旧数据: rm -rf ~/ros2_ws/bags/旧目录  或  ~/ros2_ws/maps/旧pcd"
  exit 1
fi
echo "磁盘剩余 $((AVAIL_KB/1024/1024))GB ✅（约可录 $((AVAIL_KB/1024/300)) 分钟）"

# Ctrl+C / 终端关闭 → 走 cleanup（不直接杀，保证存图+收尾）
trap 'STOP=1' INT
trap 'STOP=1' TERM
trap 'cleanup' EXIT

echo "== 启动 bag 录制（/livox/lidar + /livox/imu）=="
ros2 bag record -o "$BAG" /livox/lidar /livox/imu > /dev/null 2>&1 &
BAG_PID=$!

echo "== FAST-LIO 建图启动，地图将存: $MAP =="
# setsid 让节点独立于终端进程组：Ctrl+C 只发给本脚本，节点由 cleanup 统一停
# （rclcpp 会自装 INT 处理器，无法用"忽略 INT"的方式保护它）
setsid "$FASTLIO" --ros-args --params-file "$CONFIG" -p map_file_path:="$MAP" &
FLIO_PID=$!

echo "   实时看效果: 另开终端 rviz2 -d ~/m360src/FAST_LIO-ROS2/rviz_cfg/fastlio.rviz"
echo "   提前存地图: ros2 service call /map_save std_srvs/srv/Trigger"
echo "   停止采集:   Ctrl+C"
echo "---------------------------------------------"

# 轮询等待（bash 的 wait 对 INT 陷阱不可靠，用 kill -0 轮询代替）
STOP=0
while kill -0 "$FLIO_PID" 2>/dev/null; do
  if [ "$STOP" = "1" ]; then break; fi
  sleep 1
done
cleanup
exit 0
