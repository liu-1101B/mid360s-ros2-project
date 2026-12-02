#!/bin/bash
# Livox MID-360S 驱动守护脚本（由 systemd 服务调用，也可手动运行）
# 功能: 等待雷达可达 -> 启动驱动 -> 驱动退出后自动重启
source /opt/ros/jazzy/setup.bash
source /home/lab006/ros2_ws/install/setup.bash

LIDAR_IP=192.168.1.157
LAUNCH=/home/lab006/m360src/livox_ros_driver2-master/launch_ROS2/msg_MID360s_launch.py

echo "[livox-daemon] 等待 end0 链路起来 (最多 120s)..."
for i in $(seq 1 60); do
  ip link show end0 2>/dev/null | grep -q LOWER_UP && break
  sleep 2
done

echo "[livox-daemon] 等待雷达 $LIDAR_IP 可达 (最多 120s)..."
up=0
for i in $(seq 1 60); do
  if ping -c 1 -W 2 "$LIDAR_IP" > /dev/null 2>&1; then
    up=1
    echo "[livox-daemon] 雷达可达，启动驱动"
    break
  fi
  sleep 2
done
if [ "$up" -ne 1 ]; then
  echo "[livox-daemon] 雷达一直不可达，退出等待 systemd 10s 后重试"
  exit 1
fi

cd /home/lab006/ros2_ws
while true; do
  ros2 launch "$LAUNCH"
  echo "[livox-daemon] 驱动退出(code=$?)，5 秒后重启..."
  sleep 5
done
