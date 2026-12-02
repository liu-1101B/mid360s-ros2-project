# MID-360S 雷达可视化 Web 平台

浏览器一站式查看雷达状态、实时 3D 点云、一键启动/停止 SLAM 建图、下载历史地图与 bag。
面向 Livox MID-360S × Jetson AGX Orin（Ubuntu 24.04 + ROS 2 Jazzy）。

## 功能

- **雷达状态面板**：end0 网口链路/IP、驱动 systemd 服务与进程、点云频率（~10Hz）、
  IMU 频率（200Hz）、最近帧点数、数据帧龄、磁盘剩余；顶部总状态灯
- **实时 3D 点云**：`/livox/lidar` 经 WebSocket 推流（每帧均匀降采样 ≤12000 点，
  ~120KB/帧），three.js 渲染，拖拽旋转 / 滚轮缩放 / 右键平移
- **建图一键控制**：填标签 → 开始建图（后台调用 `start_mapping.sh`，含数据预检与
  磁盘 8GB 保护线）→ 停止存图（SIGINT 触发脚本自动保存 PCD + bag）；
  实时日志窗口 + 耗时计时
- **地图 / Bag 库**：`maps/` 与 `bags/` 列表、大小、时间，一键下载（bag 目录自动打 zip）

## 目录结构

```
mid360_dashboard/
├── server.py                     FastAPI 后端（单文件，含 rclpy 桥接线程）
├── static/
│   ├── index.html                前端单页（状态面板 + 3D 视图 + 控制）
│   ├── three.min.js              three.js 0.149（本地化，断网可用）
│   └── OrbitControls.js          轨道控制器（0.137 UMD，本地化）
├── mid360-dashboard.service      systemd 用户服务模板
├── .gitignore                    排除 venv/ 与日志
└── venv/                         （不入库）Python 虚拟环境
```

## 部署

前提：同配置 Jetson（Ubuntu 24.04 aarch64 + ROS 2 Jazzy + 已编译的 ros2_ws，
见上层工程包 README），驱动服务 `livox-lidar` 在跑。

```bash
# 1. 建虚拟环境（继承系统 ROS Python 包）
python3 -m venv --system-site-packages venv
venv/bin/pip install fastapi 'uvicorn[standard]'

# 2. 装 systemd 用户服务（开机自启）
cp mid360-dashboard.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now mid360-dashboard

# 3. 访问
#    本机   http://127.0.0.1:8082
#    局域网 http://<Jetson IP>:8082   （监听 0.0.0.0）
```

> `server.py` 启动时若发现 ROS 环境缺失，会自动 source `setup.bash` 并 re-exec
> 自己，因此手工启动（`venv/bin/python server.py`）也能工作；
> `ROS_HOME` 统一指向 `/tmp/mid360_ros`（仅日志用，bag/地图路径由脚本显式指定）。

## 服务管理

```bash
systemctl --user status  mid360-dashboard
systemctl --user restart mid360-dashboard
systemctl --user stop    mid360-dashboard
journalctl --user -u mid360-dashboard -f
```

## API / WebSocket

| 路径 | 方法 | 说明 |
|---|---|---|
| `/` | GET | 前端单页 |
| `/api/status` | GET | 链路/驱动/频率/磁盘/建图状态（前端 1.5s 轮询） |
| `/api/mapping/start` | POST `{"tag":"标签"}` | 启动建图（调 start_mapping.sh） |
| `/api/mapping/stop` | POST | 停止建图并保存（SIGINT → 脚本 cleanup） |
| `/api/mapping/log` | GET | 建图脚本实时日志 |
| `/api/maps`、`/api/bags` | GET | 地图 / bag 列表 |
| `/api/download/{maps\|bags}/{name}` | GET | 下载（目录自动 zip） |
| `/ws/points` | WS | 点云字节流：小端 float32 三元组 (x,y,z) × N |

## 架构说明

- 后端内嵌 rclpy 桥接线程：**lidar 与 IMU 分线程各跑一个 executor**——
  lidar 回调较重（每帧 ~2 万点降采样），同线程会饿死 200Hz 的 IMU 统计
- 建图控制是 `start_mapping.sh` 的遥控层：以独立会话（setsid）启动脚本，
  停止时向整个会话发 SIGINT，脚本的 trap 负责存图 + 存 bag + 停节点，
  行为与命令行 Ctrl+C 完全一致
- **注意**：平台进程需有 `~/ros2_ws/maps`、`~/ros2_ws/bags` 的写权限，
  不要从受限沙箱环境启动

## 已知限制

- 点云推流上限 ~12000 点/帧、25Hz；Jetson 上 CPU 占用约 5-10%
- 平台不替代 rviz2 的建图调试功能（坐标轴/位姿/路径等）
- 局域网无鉴权，仅限可信内网使用
