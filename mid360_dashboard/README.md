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

## 故障排查（真实案例沉淀 2026-12-02）

### ① 页面卡"检测中…"不动
**排查顺序**：
1. `curl http://127.0.0.1:8082/api/status` 看后端是否正常（`lidar_data`、`rates`）
2. 后端正常 → **浏览器缓存了旧 JS**：硬刷新 `Ctrl+Shift+R`。
   平台已加双保险——静态文件 `no-cache`、HTML `no-store`、脚本带 `?v=` 版本号，
   常规情况下普通刷新即可
3. 硬刷新后状态区跳动但 3D 面板红字 → 见 ②
4. 状态区仍不动 → 看页面最底行小字（未捕获 JS 错误显示处）

### ② 3D 视图不显示 / WebGL 不可用
**当前版本已自动降级**：WebGL 任一环节失败（three 缺失 / GPU 上下文 / 渲染器）
会自动切换到 **2D 顶视图**（Canvas 2D，不依赖 GPU：高度着色点云 + 拖拽旋转 +
滚轮缩放），状态区与建图控制始终正常。
Jetson 上 WebGL 失败的根因（2026-12-02 实测）：Xorg 日志
`(EE) NVIDIA(GPU-1): Failed to initialize the NVIDIA graphics device!`
导致 Chromium 的 ANGLE 报 `Display::initialize error 12289: Could not create
the initialization pbuffer`——GPU 进程拿不到可用上下文，snap 版 Chromium 的
SwiftShader 兜底也不生效。想让 3D 转起来可尝试：
- `chromium-browser --disable-gpu` 启动（走 SwiftShader 软件渲染）
- 浏览器地址栏 `chrome://gpu` 查看被禁用的功能
- 换 Firefox（自带软件 GL 兜底）
- 重启机器让 NVIDIA X 驱动完整初始化（Xorg.1.log 无 EE 错误时 3D 一般正常）

### ③ 静态 JS 文件损坏/截断
**教训**：从不可靠代理/网络下载大文件必须校验——
`node --check file.js`（语法）+ 体积对照（three@0.137 min 应为 618904 B）。
本项目曾遭遇：代理中断导致 three.min.js 只下了一半（283KB），浏览器加载即抛
SyntaxError，且旧版单 `<script>` 结构使整个页面（含状态轮询）停摆。
**修复**：重新下载校验通过的文件；前端已重构为"状态区/3D 独立脚本块 +
页面内错误显示"，单点故障不再拖垮全局。

### ④ 雷达链路闪断后平台显示"链路断开"
平台只是如实反映：`end0` carrier 掉了。重插网线两端即可，链路恢复后
驱动若处于"僵尸"状态（进程活但无数据，见上层 README FAQ①）：
`systemctl --user restart livox-lidar`。

### ⑤ 平台"修好了又坏"——本地 git 仓库把工作区还原了
`mid360_dashboard/` 目录同时是**上层本地 git 仓库**（项目主仓库）的跟踪目录。
在 `main` 分支改好并部署后，一旦执行 `git checkout <其他分支>` / IDE 还原
工作区，未提交的修复文件会被**还原成该分支提交里的旧版**（服务不重启，
但磁盘文件已变）。判断方法：
```bash
cd ~/Desktop/MID360S_项目工作文件
git status mid360_dashboard/     # 有 M 说明磁盘与分支 HEAD 不一致
git reflog -5                    # 看最近一次 checkout
```
**规范**：对 dashboard 的修复应在**当前所在分支提交一次**（或先 commit/stash
再切分支）；长期方案是把 `mid360_dashboard` 独立成子仓库或忽略掉，
与 ROS 主仓库解耦。2026-12-02 的修复版已推送到 GitHub 分支
`mid360-dashboard`，任何情况下都可从该分支恢复全套文件。
