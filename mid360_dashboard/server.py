#!/usr/bin/env python3
"""
MID-360S 雷达可视化平台后端
- 雷达链路 / 驱动服务 / 话题频率 / 磁盘状态        GET /api/status
- 实时 3D 点云 WebSocket（/livox/lidar 降采样）    WS   /ws/points
- 建图一键控制（调 start_mapping.sh，SIGINT 存图） POST /api/mapping/start|stop
- 地图 / bag 浏览与下载                            GET  /api/maps|bags|download
"""
import asyncio
import glob
import os
import re
import signal
import socket
import subprocess
import threading
import time
import zipfile
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# ---------------------------------------------------------------- 路径
HOME = Path.home()
ROS_WS = HOME / "ros2_ws"
MAPS_DIR = ROS_WS / "maps"
BAGS_DIR = ROS_WS / "bags"
START_MAPPING = ROS_WS / "start_mapping.sh"
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

LIDAR_IP = "192.168.1.157"
LIDAR_PORT = 56666
LIDAR_IFACE = "end0"
MAPS_DIR.mkdir(parents=True, exist_ok=True)
BAGS_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- ROS 环境
# 无论由谁启动（nohup/systemd/手工），都保证本进程带完整 ROS 2 Jazzy 环境。
# 动态链接器与 rclpy typesupport 搜索依赖 source setup.bash 产生的完整环境
# （LD_LIBRARY_PATH 等运行时无法再改），因此若缺失则经 bash source 后 re-exec 自己。
import sys as _sys
import shlex as _shlex

_ROS = "/opt/ros/jazzy"
_WS_INSTALL = "/home/lab006/ros2_ws/install"
# ROS_HOME 统一指向 /tmp 下可写目录（rclpy 写日志用；bag/地图路径由脚本显式指定，不受影响）
os.environ["ROS_HOME"] = "/tmp/mid360_ros"
os.makedirs("/tmp/mid360_ros/log", exist_ok=True)
if "AMENT_PREFIX_PATH" not in os.environ:
    _py = _shlex.quote(_sys.executable)
    _script = _shlex.quote(os.path.abspath(_sys.argv[0]))
    _args = " ".join(_shlex.quote(a) for a in _sys.argv[1:])
    _cmd = (f"source {_ROS}/setup.bash >/dev/null 2>&1; "
            f"source {_WS_INSTALL}/setup.bash >/dev/null 2>&1; "
            f"export ROS_HOME=/tmp/mid360_ros; "
            f"exec {_py} {_script} {_args}")
    os.execvp("bash", ["bash", "-c", _cmd])
app = FastAPI(title="MID-360S Dashboard")


def run_ros(args, timeout=30):
    """在 ROS 环境下执行 CLI 命令，返回 (rc, out)"""
    env = dict(os.environ)
    env["AMENT_PREFIX_PATH"] = "/opt/ros/jazzy:/home/lab006/ros2_ws/install"
    env["PYTHONPATH"] = "/opt/ros/jazzy/lib/python3.12/site-packages"
    env["LD_LIBRARY_PATH"] = "/opt/ros/jazzy/lib"
    env["ROS_HOME"] = "/tmp/mid360_ros"
    env["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"
    os.makedirs("/tmp/mid360_ros/log", exist_ok=True)
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           timeout=timeout, env=env, cwd=str(ROS_WS))
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return -1, str(e)


# ---------------------------------------------------------------- 状态采集
def iface_state(iface="end0"):
    try:
        with open(f"/sys/class/net/{iface}/carrier") as f:
            up = f.read().strip() == "1"
        speed = -1
        try:
            with open(f"/sys/class/net/{iface}/speed") as f:
                speed = int(f.read().strip())
        except Exception:
            pass
        ip = ""
        r = subprocess.run(["ip", "-4", "-o", "addr", "show", iface],
                           capture_output=True, text=True, timeout=5)
        m = re.search(r"inet (\S+)", r.stdout)
        if m:
            ip = m.group(1)
        return {"up": up, "speed": speed, "ip": ip}
    except Exception:
        return {"up": False, "speed": -1, "ip": ""}


def proc_running(patterns):
    try:
        r = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True,
                           text=True, timeout=5)
        pids = []
        for line in r.stdout.splitlines()[1:]:
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            if any(p in parts[1] for p in patterns):
                pids.append(int(parts[0]))
        return pids
    except Exception:
        return []


def driver_service_state():
    env = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "livox-lidar"],
                           capture_output=True, text=True, timeout=5, env=env)
        return (r.stdout.strip() or r.stderr.strip() or "unknown")
    except Exception:
        return "unknown"


def disk_info(path="/home"):
    try:
        st = os.statvfs(path)
        return {"total_gb": round(st.f_blocks * st.f_frsize / 2**30, 1),
                "free_gb": round(st.f_bavail * st.f_frsize / 2**30, 1)}
    except Exception:
        return {"total_gb": 0, "free_gb": 0}


# ---------------------------------------------------------------- ROS 桥接线程
class RosBridge:
    """独立线程内跑 rclpy：
    - 统计 /livox/lidar、/livox/imu 频率
    - 把每帧点云降采样后写入 latest_frame 供 WS 读取
    """
    WS_MAX_PTS = 12000

    def __init__(self):
        self.ready = False
        self.error = None
        self.lidar_hz = 0.0
        self.imu_hz = 0.0
        self.last_pts = 0
        self.last_frame_time = None
        # latest frame buffer
        self._seq = 0
        self._buf = bytearray()
        self._buf_lock = threading.Lock()
        self._stop = threading.Event()

    def start(self):
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        """两个独立线程各跑一个 executor：
        - lidar 线程：回调较重（每帧 ~2 万点降采样），不能拖累 IMU 统计
        - imu 线程：轻量计数
        """
        try:
            import array
            import rclpy
            from rclpy.executors import SingleThreadedExecutor
            from livox_ros_driver2.msg import CustomMsg
            from sensor_msgs.msg import Imu
            rclpy.init()
            stats = {"lidar_n": 0, "imu_n": 0, "t0": time.time()}
            lock = threading.Lock()
            _out = array.array("f", [0.0]) * (self.WS_MAX_PTS * 3)

            # ---------- lidar 节点（重回调） ----------
            lidar_node = rclpy.create_node("dash_lidar")

            def on_lidar(msg):
                pts = msg.points
                n = len(pts)
                if n == 0:
                    return
                self.last_pts = n
                self.last_frame_time = time.time()
                with lock:
                    stats["lidar_n"] += 1
                # 均匀降采样到 ≤ WS_MAX_PTS 点
                m = min(n, self.WS_MAX_PTS)
                cnt = 0
                stride = max(1, (n + m - 1) // m)
                for i in range(0, n, stride):
                    if cnt >= m:
                        break
                    p = pts[i]
                    _out[cnt * 3] = p.x
                    _out[cnt * 3 + 1] = p.y
                    _out[cnt * 3 + 2] = p.z
                    cnt += 1
                data = _out[:cnt * 3].tobytes()
                with self._buf_lock:
                    self._buf = bytearray(data)
                    self._seq += 1

            lidar_node.create_subscription(CustomMsg, "/livox/lidar", on_lidar, 10)
            ex_l = SingleThreadedExecutor()
            ex_l.add_node(lidar_node)

            def spin_lidar():
                while not self._stop.is_set() and rclpy.ok():
                    ex_l.spin_once(timeout_sec=0.05)

            threading.Thread(target=spin_lidar, daemon=True).start()

            # ---------- imu 节点（轻回调，独立线程保证 200Hz 不被拖慢） ----------
            imu_node = rclpy.create_node("dash_imu")

            def on_imu(msg):
                with lock:
                    stats["imu_n"] += 1

            imu_node.create_subscription(Imu, "/livox/imu", on_imu, 100)
            ex_i = SingleThreadedExecutor()
            ex_i.add_node(imu_node)
            self.ready = True

            while not self._stop.is_set() and rclpy.ok():
                ex_i.spin_once(timeout_sec=0.05)
                now = time.time()
                if now - stats["t0"] >= 5.0:
                    with lock:
                        dt = now - stats["t0"]
                        self.lidar_hz = stats["lidar_n"] / dt
                        self.imu_hz = stats["imu_n"] / dt
                        stats["lidar_n"] = 0
                        stats["imu_n"] = 0
                        stats["t0"] = now
        except Exception as e:
            self.error = repr(e)
            self.ready = False

    def snapshot(self):
        age = None
        if self.last_frame_time:
            age = round(time.time() - self.last_frame_time, 2)
        return {"monitor": self.ready,
                "lidar_hz": round(self.lidar_hz, 2),
                "imu_hz": round(self.imu_hz, 2),
                "last_pts": self.last_pts,
                "frame_age_s": age,
                "error": self.error}

    def latest_frame(self):
        """返回 (seq, bytes)；seq 为 0 表示尚无数据"""
        with self._buf_lock:
            if self._seq == 0:
                return 0, b""
            return self._seq, bytes(self._buf)

    def stop(self):
        self._stop.set()
        try:
            import rclpy
            if rclpy.ok():
                rclpy.shutdown()
        except Exception:
            pass


bridge = RosBridge()


# ---------------------------------------------------------------- 建图控制
class MappingController:
    def __init__(self):
        self.proc = None
        self.log_lines = []
        self.tag = None
        self.started = None
        self.finished = None
        self.map_file = None
        self.bag_dir = None
        self._watcher = None

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, tag):
        if self.running():
            return False, "已有建图任务在运行"
        if not START_MAPPING.exists():
            return False, f"找不到 {START_MAPPING}"
        rc, out = run_ros(["ros2", "topic", "list"], timeout=25)
        if rc != 0 or "/livox/lidar" not in out:
            return False, "未发现 /livox/lidar 话题，请确认雷达驱动在跑"
        free_gb = disk_info()["free_gb"]
        if free_gb < 8:
            return False, f"磁盘剩余 {free_gb}GB < 8GB（bag 约 300MB/分钟），请先清理"
        safe_tag = re.sub(r"[^\w\u4e00-\u9fff\-]", "_", tag or "map")[:40] or "map"
        self.tag = safe_tag
        ts = time.strftime("%Y%m%d_%H%M%S")
        self.map_file = str(MAPS_DIR / f"{safe_tag}_{ts}.pcd")
        self.bag_dir = str(BAGS_DIR / f"{safe_tag}_{ts}")
        self.started = time.time()
        self.finished = None
        self.log_lines = []
        env = {**os.environ, "HOME": str(HOME),
               "ROS_HOME": "/tmp/mid360_ros",
               "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
        self.proc = subprocess.Popen(
            ["bash", str(START_MAPPING), safe_tag],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, env=env, cwd=str(ROS_WS),
            start_new_session=True, bufsize=1)
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                self._watcher = loop.create_task(self._watch())
        except RuntimeError:
            pass
        return True, "已启动"

    async def _watch(self):
        proc = self.proc
        loop = asyncio.get_event_loop()
        while True:
            line = await loop.run_in_executor(None, proc.stdout.readline)
            if not line:
                break
            line = line.rstrip()
            self.log_lines.append(line)
            if len(self.log_lines) > 500:
                self.log_lines = self.log_lines[-500:]
            if "地图已保存:" in line:
                m = re.search(r"地图已保存:\s*(\S+)", line)
                if m:
                    self.map_file = m.group(1)
        await loop.run_in_executor(None, proc.wait)
        self.finished = time.time()

    def stop(self):
        if not self.running():
            return False, "没有正在运行的建图任务"
        try:
            os.killpg(self.proc.pid, signal.SIGINT)
            return True, "已发送停止信号，脚本正在保存地图与 bag..."
        except Exception as e:
            return False, f"发送信号失败: {e}"

    def status(self):
        if self.proc is None:
            return {"state": "idle", "tag": None, "elapsed": 0,
                    "last": self._last_summary()}
        if self.proc.poll() is None:
            return {"state": "running", "tag": self.tag,
                    "elapsed": round(time.time() - self.started, 1),
                    "map_file": self.map_file, "bag_dir": self.bag_dir,
                    "log_tail": self.log_lines[-12:]}
        return {"state": "stopped", "tag": self.tag,
                "elapsed": round((self.finished or time.time()) - self.started, 1),
                "last": self._last_summary()}

    def _last_summary(self):
        if self.proc is None:
            return None
        return {"tag": self.tag, "map_file": self.map_file,
                "bag_dir": self.bag_dir,
                "finished": (time.strftime("%H:%M:%S", time.localtime(self.finished))
                             if self.finished else None)}


mapctl = MappingController()


# ---------------------------------------------------------------- API
@app.get("/api/status")
def api_status():
    rates = bridge.snapshot()
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "iface": iface_state(),
        "lidar_data": bool(rates.get("monitor") and rates.get("lidar_hz", 0) > 1),
        "driver": {"service": driver_service_state(),
                   "process": len(proc_running(["livox_ros_driver2_node"])) > 0},
        "rates": rates,
        "disk": disk_info(),
        "mapping": mapctl.status(),
    }


@app.post("/api/mapping/start")
async def api_map_start(body: dict | None = None):
    tag = (body or {}).get("tag", "map")
    ok, msg = mapctl.start(tag)
    return JSONResponse({"ok": ok, "msg": msg},
                        status_code=200 if ok else 409)


@app.post("/api/mapping/stop")
def api_map_stop():
    ok, msg = mapctl.stop()
    return JSONResponse({"ok": ok, "msg": msg})


@app.get("/api/mapping/log")
def api_map_log():
    return {"lines": mapctl.log_lines[-120:]}


@app.get("/api/maps")
def api_maps():
    items = []
    for f in sorted(glob.glob(str(MAPS_DIR / "*.pcd")), reverse=True):
        st = os.stat(f)
        items.append({"name": os.path.basename(f),
                      "size_mb": round(st.st_size / 2**20, 2),
                      "mtime": time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime))})
    return {"maps": items, "dir": str(MAPS_DIR)}


@app.get("/api/bags")
def api_bags():
    items = []
    for d in sorted(glob.glob(str(BAGS_DIR / "*")), reverse=True):
        if not os.path.isdir(d):
            continue
        size, nfiles = 0, 0
        for root, _, files in os.walk(d):
            for fn in files:
                nfiles += 1
                try:
                    size += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
        items.append({"name": os.path.basename(d),
                      "size_mb": round(size / 2**20, 1),
                      "files": nfiles,
                      "mtime": time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(d)))})
    return {"bags": items}


@app.get("/api/download/{kind}/{name:path}")
def api_download(kind: str, name: str):
    base = MAPS_DIR if kind == "maps" else BAGS_DIR
    p = (base / name).resolve()
    if not str(p).startswith(str(base.resolve())):
        return JSONResponse({"error": "path traversal"}, 403)
    if p.is_dir():
        zip_path = base / (p.name + ".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(p):
                for fn in files:
                    fp = os.path.join(root, fn)
                    z.write(fp, os.path.relpath(fp, p))
        return FileResponse(zip_path, media_type="application/zip",
                            filename=p.name + ".zip")
    if p.is_file():
        return FileResponse(p, filename=p.name)
    return JSONResponse({"error": "not found"}, 404)


# ---------------------------------------------------------------- WebSocket 点云
@app.websocket("/ws/points")
async def ws_points(ws: WebSocket):
    await ws.accept()
    last_seq = 0
    try:
        while True:
            seq, data = bridge.latest_frame()
            if seq != last_seq and data:
                last_seq = seq
                await ws.send_bytes(data)
            await asyncio.sleep(0.04)  # ~25Hz 上限，实际受雷达帧率限制
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


# ---------------------------------------------------------------- 静态
class NoCacheStaticFiles(StaticFiles):
    """禁止浏览器缓存静态文件（开发/部署机单页应用，避免旧版 JS 滞留）"""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


app.mount("/static", NoCacheStaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    r = HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------------------------------------------------------- 启动
if __name__ == "__main__":
    import uvicorn
    bridge.start()
    uvicorn.run(app, host="0.0.0.0", port=8082, log_level="warning")
