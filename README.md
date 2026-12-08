# MID-360S 项目工作文件（完整工程包）

打包日期：2026-12-02　　体积：~420MB
内容：Livox MID-360S 雷达 × Jetson AGX Orin（Ubuntu 24.04 aarch64 + ROS 2 Jazzy）
全套已调通的工作文件——**源码 + 编译产物 + 系统配置 + 数据**，可按"部署说明"在
同配置机器上完整重建。

## 目录结构

```
MID360S_项目工作文件/
├── README.md               ← 本文件（含部署说明）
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
│   ├── start_mapping.sh    ★ 边走边采集一键脚本（建图+bag，Ctrl+C 存图）
│   ├── start_livox.sh      驱动一键启动
│   ├── livox_lidar_daemon.sh  驱动守护脚本（开机自启服务调用）
│   ├── livox_pcd_snap.py   单帧/多帧 PCD 抓取工具
│   ├── maps/               已产出的 SLAM 地图（路线一/纸杯×2/test）
│   ├── bags/               （已清空）
│   └── log/                colcon 日志
├── 系统配置/
│   ├── livox-lidar.service systemd 用户服务（开机自启驱动，配合 loginctl linger）
│   └── nm_连接参数.txt     end0 网口持久 IP 配置（192.168.1.50/24 → 雷达 .157）
├── mid360_dashboard/       ★ 雷达可视化 Web 平台（2026-12-02 新增）
│   ├── server.py           FastAPI 后端（状态API + 建图控制 + WebSocket 点云）
│   ├── static/             前端单页（index.html + three.js + OrbitControls，本地化离线可用）
│   ├── venv/               Python 虚拟环境（fastapi/uvicorn，继承系统 ROS 包）
│   └── mid360-dashboard.service  systemd 用户服务模板（已装到 ~/.config/systemd/user/）
└── 数据样例/               最早期的单帧 PCD 样例 + 预览图（11/6~11/8）
```

## 部署说明（拷到一台同配置 Jetson/Ubuntu 24.04/Jazzy 上）

### 前提
- Ubuntu 24.04 aarch64 + ROS 2 Jazzy（`sudo apt install ros-jazzy-desktop` 级别）
- 目标用户名建议仍是 `lab006`（脚本里有 `/home/lab006/...` 绝对路径，
  换用户需全局替换；`sed -i 's|/home/lab006|/home/你的用户|g'` 脚本内即可）
- 硬件：雷达 + PoE 注入器 + 网线（雷达 192.168.1.157 固定 IP）

### 步骤
```bash
# 1. 把整个包拷到目标机，放进 ~ 下（保持 m360src 与 ros2_ws 同级）
cp -a MID360S_项目工作文件/{m360src,ros2_ws} ~/

# 2. 网口持久 IP（雷达口，例 end0）
nmcli connection add type ethernet ifname end0 con-name livox-lidar \
  ipv4.method manual ipv4.addresses 192.168.1.50/24 connection.autoconnect yes
nmcli connection up livox-lidar

# 3. 开机自启驱动
cp 系统配置/livox-lidar.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now livox-lidar
loginctl enable-linger $USER

# 4. 验证
source ~/ros2_ws/install/setup.bash
ros2 topic hz /livox/lidar        # 应 ~10Hz

# 5. 采集
~/ros2_ws/start_mapping.sh 测试路线    # 走 → Ctrl+C → 存 maps/ + bags/
```

### 换架构/换系统时
`install/` 是本机（aarch64 Jazzy）编译产物，同平台直接可用；不同平台删掉后重编：
```bash
cd ~/ros2_ws && colcon build --symlink-install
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

- **访问**：本机 `http://127.0.0.1:8082`，局域网 `http://<Jetson 任一 IP>:8082`
  （监听 0.0.0.0，手机/PC 同网段即可打开操作）。
- **功能**：
  - 状态面板：end0 链路/IP、驱动服务与进程、点云频率（~10Hz）、IMU 频率（200Hz）、
    帧龄、磁盘剩余
  - 实时 3D 点云：WebSocket 推流（每帧降采样 ≤12000 点，~120KB/帧），
    three.js 渲染，拖拽旋转/滚轮缩放
  - 建图控制：填标签 → "开始建图"（后台调 `start_mapping.sh`）→
    "停止存图"（SIGINT → 自动存 PCD + bag 进 maps/、bags/）
  - 地图库 / Bag 列表：查看与一键下载（目录自动打 zip）
- **服务管理**：
  ```bash
  systemctl --user status|restart|stop mid360-dashboard   # 已 enable，开机自启
  journalctl --user -u mid360-dashboard -f                # 看日志
  ```
- **架构**：FastAPI + uvicorn（`mid360_dashboard/venv`，`--system-site-packages`
  复用系统 ROS 包）；后端内嵌 rclpy 桥接线程（lidar/IMU 分线程统计频率，
  避免重回调饿死 IMU）；前端零外网依赖（three.min.js 0.149 + OrbitControls
  已本地化，断网可用）。
- **注意**：平台只是 `start_mapping.sh` 的遥控层，建图逻辑、磁盘 8GB 保护线、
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

## 特别鸣谢

本项目从接线、配网到编译驱动、FAST-LIO 建图，全程参考了以下 B 站（哔哩哔哩）
教学视频，少走很多弯路，特此鸣谢：

- **Robofish** —— Livox MID-360 × ROS2 系列教学视频
- **三秋四夏11** —— MID-360 ROS2 SLAM 建图定位教学视频

> 感谢两位 UP 主的开源分享与耐心讲解。（如需附上具体视频链接，可在本仓库
> Issues 中补充，或直接在 README 此节追加 b23.tv 短链。）
