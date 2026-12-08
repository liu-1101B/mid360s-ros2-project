#!/usr/bin/env bash
# 一键看 MID-360 实时点云：自动起 CustomMsg→PointCloud2 转换器 + 打开 RViz(已配好)
# 用法:  ~/ros2_ws/start_pc2_view.sh
WS=/home/lab006/ros2_ws

# 1) 加载环境 (ROS setup 脚本引用未定义变量, 需临时关掉 set -u)
set +u
source /opt/ros/jazzy/setup.bash
source "$WS/install/setup.bash"
set -u

# 2) 启动转换器(若未在跑)
if ! pgrep -f '[l]ivox_pc2_relay.py' >/dev/null; then
    python3 "$WS/livox_pc2_relay.py" >/tmp/relay.log 2>&1 &
    RELAY_PID=$!
    echo "[pc2_view] 转换器已启动 (PID $RELAY_PID), 日志 /tmp/relay.log"
    sleep 3
else
    RELAY_PID=""
    echo "[pc2_view] 转换器已在运行"
fi

cleanup() {
    echo ""
    echo "[pc2_view] 退出, 清理转换器..."
    [ -n "$RELAY_PID" ] && kill "$RELAY_PID" 2>/dev/null
}
trap cleanup EXIT

# 3) 打开 RViz(加载预置配置: Fixed Frame=livox_frame, 订阅 /livox/points, Best Effort)
echo "[pc2_view] 打开 RViz..."
rviz2 --display-config "$WS/rviz_livox.rviz"
