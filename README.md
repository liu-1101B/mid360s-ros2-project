# MID-360S 项目工作文件（完整工程包）

打包日期：2026-12-02　　体积：~420MB
内容：Livox MID-360S 雷达 × Jetson AGX Orin（Ubuntu 24.04 aarch64 + ROS 2 Jazzy）
全套已调通的工作文件——**源码 + 编译产物 + 系统配置 + 数据**，可按"部署说明"在
同配置机器上完整重建。

## 目录结构

```
MID360S_项目工作文件/
├── README.md               ← 本文件（含部署说明）
├── THIRD_PARTY_NOTICES.md   ← 第三方许可证据与待核查事项
├── config/
│   └── system.env          ← 统一运行配置（机器私有覆盖放 system.local.env）
├── m360src/                全部第三方源码（已打补丁，可直接编译）
│   ├── livox_ros_driver2-master/   雷达 ROS2 驱动（CMakeLists 已修）
│   ├── Livox-SDK2-master/          Livox C SDK
│   ├── FAST_LIO-ROS2/              FAST-LIO SLAM（C++17 已适配、ikd-Tree 已补全）
│   │   └── config/mid360.yaml      ★ 本项目雷达配置（话题/帧率/外参/存图路径）
│   ├── ikd-Tree-main/              FAST-LIO 依赖
│   └── rosbag2-jazzy/
├── ros2_ws/                colcon 工作区（含已编译的 install/，同架构可直接用）
│   ├── src/                软链 → ../m360src/（已修正为相对路径，整包可搬）
│   ├── install/            编译产物（fast_lio + livox_ros_driver2）
│   ├── lib/project_env.sh  统一路径、配置与 ROS 环境
│   ├── start_mapping.sh    ★ 边走边采集一键脚本（建图+bag，Ctrl+C 存图）
│   ├── start_livox.sh      驱动一键启动
│   ├── livox_lidar_daemon.sh  数据级健康检查与自动恢复
│   ├── livox_health_check.py  点云/IMU 实际数据探测
│   ├── render_livox_config.py  根据统一配置生成 Livox 运行配置
│   ├── write_experiment_metadata.py  写入实验元数据
│   ├── livox_pcd_snap.py   单帧/多帧 PCD 抓取工具
│   ├── maps/               已产出的 SLAM 地图（路线一/纸杯×2/test）
│   ├── bags/               （已清空）
│   └── log/                colcon 日志
├── 系统配置/
│   ├── livox-lidar.service systemd 用户服务（开机自启驱动，配合 loginctl linger）
│   └── nm_连接参数.txt     end0 网口持久 IP 配置（192.168.1.50/24 → 雷达 .157）
├── mid360_dashboard/       ★ 雷达可视化 Web 平台（2026-12-02 新增）
│   ├── server.py           FastAPI 后端（状态API + 建图控制 + WebSocket 点云）
│   ├── path_security.py    下载路径安全校验
│   ├── tests/              路径穿越与下载边界回归测试
│   ├── static/             前端单页（index.html + three.js + OrbitControls，本地化离线可用）
│   ├── venv/               Python 虚拟环境（fastapi/uvicorn，继承系统 ROS 包）
│   └── mid360-dashboard.service  systemd 用户服务模板（已装到 ~/.config/systemd/user/）
└── 数据样例/               最早期的单帧 PCD 样例 + 预览图（11/6~11/8）
```

## 部署说明（拷到一台同配置 Jetson/Ubuntu 24.04/Jazzy 上）

### 前提
- Ubuntu 24.04 aarch64 + ROS 2 Jazzy（`sudo apt install ros-jazzy-desktop` 级别）
- 项目目录建议整体放在 `~/Desktop/MID360S_项目工作文件`，也可以放在其他位置；
  若目录不同，请同步修改两个 systemd 服务文件中的 `MID360_PROJECT_ROOT`、`ROS_WS` 和 `ROS_INSTALL`；不再需要改源码中的用户绝对路径。
- 硬件：雷达 + PoE 注入器 + 网线（雷达 192.168.1.157 固定 IP）

### 步骤
```bash
# 1. 整个项目目录一起复制，不能只复制 m360src 和 ros2_ws
mkdir -p ~/Desktop
cp -a MID360S_项目工作文件 ~/Desktop/

# 2. 统一配置（按实际网卡/IP修改 config/system.local.env）
cd ~/Desktop/MID360S_项目工作文件
cp config/system.env config/system.local.env
# 编辑 system.local.env；默认值已匹配本项目当前雷达环境

# 3. 网口持久 IP（雷达口，例 end0）
nmcli connection add type ethernet ifname end0 con-name livox-lidar \
  ipv4.method manual ipv4.addresses 192.168.1.50/24 connection.autoconnect yes
nmcli connection up livox-lidar

# 4. 首次部署或更换平台时编译工作区
cd ~/Desktop/MID360S_项目工作文件/ros2_ws
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install

# 5. 开机自启驱动
mkdir -p ~/.config/systemd/user
cp ~/Desktop/MID360S_项目工作文件/系统配置/livox-lidar.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now livox-lidar
loginctl enable-linger $USER

# 6. 验证
source ~/Desktop/MID360S_项目工作文件/ros2_ws/install/setup.bash
ros2 topic hz /livox/lidar        # 应 ~10Hz

# 7. 采集
~/Desktop/MID360S_项目工作文件/ros2_ws/start_mapping.sh 测试路线    # 走 → Ctrl+C → 存 maps/ + bags/
```

### 换架构/换系统时
`install/` 是本机（aarch64 Jazzy）编译产物，同平台直接可用；不同平台删掉后重编：
```bash
cd ~/Desktop/MID360S_项目工作文件/ros2_ws && colcon build --symlink-install
```
（源码补丁已包含在 m360src 里：驱动 CMakeLists、FAST-LIO C++17、ikd-Tree 补全。）

## 关键参数备忘

| 项 | 值 |
|---|---|
| 雷达 IP | 192.168.1.157（固定） |
| 主机雷达口 | 192.168.1.50/24 |
| 数据 | /livox/lidar 10Hz × ~2万点/帧；/livox/imu 200Hz |
| SLAM 配置 | m360src/FAST_LIO-ROS2/config/mid360.yaml（lidar_type 1, det_range 100） |
| 存图 | /map_save 服务触发；bag 约 240MB/分钟 |

## 雷达可视化 Web 平台（mid360_dashboard）

浏览器一站式看雷达状态、实时 3D 点云、一键建图。

- **访问**：默认仅监听本机 `http://127.0.0.1:8082`。如需局域网访问，在
  `config/system.local.env` 中设置 `DASHBOARD_HOST=0.0.0.0` 和强随机
  `MID360_DASHBOARD_TOKEN`，再重启服务；浏览器会提示输入令牌。
- **功能**：
  - 状态面板：end0 链路/IP、驱动服务与进程、点云频率（~10Hz）、IMU 频率（200Hz）、
    帧龄、磁盘剩余
  - 实时 3D 点云：WebSocket 推流（每帧降采样 ≤12000 点，~120KB/帧），
    three.js 渲染，拖拽旋转/滚轮缩放
  - 建图控制：填标签 → "开始建图"（后台调 `start_mapping.sh`）→
    "停止存图"（SIGINT → 自动存 PCD + bag 进 maps/、bags/）
  - 地图库 / Bag 列表：查看与一键下载（目录自动打 zip）
- **首次安装与服务管理**：
  ```bash
  cd ~/Desktop/MID360S_项目工作文件
  python3 -m venv --system-site-packages mid360_dashboard/venv
  mid360_dashboard/venv/bin/pip install fastapi uvicorn
  cp mid360_dashboard/mid360-dashboard.service ~/.config/systemd/user/
  systemctl --user daemon-reload
  systemctl --user enable --now mid360-dashboard
  systemctl --user status mid360-dashboard
  journalctl --user -u mid360-dashboard -f
  ```
  如果项目不在 `~/Desktop/MID360S_项目工作文件`，请同步修改两个 service 文件中的
  `MID360_PROJECT_ROOT`、`ROS_WS` 和 `ROS_INSTALL`。
- **架构**：FastAPI + uvicorn（`mid360_dashboard/venv`，`--system-site-packages`
  复用系统 ROS 包）；后端内嵌 rclpy 桥接线程（lidar/IMU 分线程统计频率，
  避免重回调饿死 IMU）；前端零外网依赖（three.min.js 0.149 + OrbitControls
  已本地化，断网可用）。
- **注意**：平台只是 `start_mapping.sh` 的遥控层，建图逻辑、磁盘空间保护、
  存图流程都在脚本里，行为与命令行完全一致。平台进程不要从受限沙箱/受限权限
  环境启动，否则 maps/、bags/ 写盘会被拒（服务走 systemd 用户会话，无此问题）。

## 常见问题速查

### ① 网卡通、ping 通，但没数据（"僵尸驱动"）★ 真实案例 2026-12-02
**症状**：`ping 192.168.1.157` 全通、`systemctl --user status livox-lidar` 显示
active，但 `ros2 topic hz /livox/lidar` 没输出、话题列表里连 `/livox/lidar` 都没有。

**原因**：驱动节点在**网口 IP 还没就绪时**启动，SDK 初始化报
`bind failed`（UDP 端口绑不上），节点停留在初始化失败状态。它**没有退出**，
所以守护脚本的"崩溃重启"逻辑不会触发——节点"假活"，之后 IP 恢复了它也不会
自己重试，就一直不出数据（本案例挂了 ~2 天）。

**修复**（一条命令）：
```bash
systemctl --user restart livox-lidar     # 重启后 ~20s 恢复 10Hz
```

**判断顺序**：数据没了先查日志找根因——
```bash
journalctl --user -u livox-lidar --no-pager | tail -20
# 看到 "bind failed / Failed to init livox lidar sdk / Init lds lidar fail" 就是这种
# 看到 "Link is Down" 才是物理链路问题
```

### ② 链路反复闪断 → 彻底 NO-CARRIER（真实案例 2026-11-10）
网线内部断芯的典型死法：内核日志里 `Link is Up/Down` 反复抖几次后彻底没链路。
现象：网口灯亮但 `ethtool end0` 显示 `Link detected: no`。
**处理**：重插两端 → 不行就换线（手边常备一根短网线）。

### ③ 磁盘写满中断采集
bag 约 240MB/分钟，54G 盘装不了几条长路线。`start_mapping.sh` 已有 8GB 保护线
（低于即拒绝启动），扫完路线记得把 pcd 拷走、删 bag。

### ④ 机器突然变慢（分析/画图卡死）
先查内存大户：`ps aux --sort=-%mem | head`。本机装过 Qwen3-30B 本地大模型
（`local-ai` / `local-ai-webui` 服务，占 20GB 内存并吃满 eMMC），重负载时任何
文件分析都会超时。不用时：`sudo systemctl stop local-ai local-ai-webui`。

## 本仓库与本地文件夹的差异（有意排除）

| 排除项 | 原因 |
|---|---|
| m360src/FAST_LIO-ROS2/doc/（演示 gif + 论文，~98MB） | 上游仓库 hku-mars/FAST_LIO 就有 |
| mid360_dashboard/venv/ | Python 虚拟环境，部署时按 server.py 头部注释重建 |
| ros2_ws/build、log、bags、Livox-SDK2/build | 可再生构建产物 |
| 原始下载 tar.gz 包 | 已解压，目录里就是源码 |
| 21MB 大 pcd 原始文件 | 以 .gz 压缩形式入库（9.8MB），`gunzip -k xxx.pcd.gz` 还原 |


## 工程可靠性改造（feat 分支）

当前可靠性改造在 `feat/system-reliability-and-architecture` 分支进行，尚未合并到 main。

- `config/system.env`：统一雷达 IP、网卡、ROS 发行版、磁盘阈值等默认配置。
- `ros2_ws/lib/project_env.sh`：从项目目录推导工作区、源码、地图和 bag 路径；机器差异放入被忽略的 `config/system.local.env`。
- `ros2_ws/render_livox_config.py`：启动驱动前按统一配置生成临时 Livox SDK JSON，将雷达 IP 和主机 IP 注入运行配置，不直接改写仓库模板。
- `ros2_ws/livox_health_check.py`：同时检查配置指定的点云与 IMU 话题是否真实到达。
- `ros2_ws/livox_lidar_daemon.sh`：驱动启动后进行数据级健康检查，发现进程假活时自动重启。
- `ros2_ws/start_mapping.sh`：启动前检查传感器数据，录制中监控磁盘余量，停止时校验 bag 元数据，并在 bag/地图旁写入实验元数据 JSON。
- Dashboard 默认仅本机监听；如需局域网访问必须配置访问令牌。文件下载接口采用路径包含校验和文件类型白名单，并显示系统可用内存、FAST-LIO RSS、负载和温度。
- `THIRD_PARTY_NOTICES.md` 记录了第三方许可证据；FAST-LIO 的 LICENSE 与 package.xml 声明冲突，暂不擅自修改，需核实上游来源和修订记录后再确定分发许可。

> 当前仍需在 Jetson AGX Orin + MID-360S 实机上验证：ROS 2 环境继承、驱动冷启动时序、SIGINT 收尾、磁盘低水位自动停止，以及 Dashboard 令牌流程。未经实机回归，不应把本分支视为已完成部署验证。
