#!/bin/bash
# AGX Orin + Livox MID-360S 驱动一键启动
# 用法: ~/ros2_ws/start_livox.sh
set -e

LIDAR_IP=192.168.1.157
IFACE=end0

source /opt/ros/jazzy/setup.bash
source /home/lab006/ros2_ws/install/setup.bash

echo "== 网络预检 =="
if ! ping -c 2 -W 2 "$LIDAR_IP" > /dev/null 2>&1; then
  echo "[错误] ping 不通雷达 $LIDAR_IP"
  echo "请检查: 1) PoE 电源模块是否通电  2) 网线两端  3) ethtool $IFACE 看 Link detected"
  exit 1
fi
echo "雷达 $LIDAR_IP 可达 ✅"

echo "== 启动驱动 =="
ros2 launch /home/lab006/m360src/livox_ros_driver2-master/launch_ROS2/msg_MID360s_launch.py
