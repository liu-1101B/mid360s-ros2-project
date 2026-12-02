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

try:
    from .path_security import resolve_download_path
except ImportError:  # direct execution: python mid360_dashboard/server.py
    from path_security import resolve_download_path

# ---------------------------------------------------------------- 路径
HOME = Path.home()
BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent


def load_project_env_file(path):
    """Load simple KEY=VALUE config lines without overriding process env."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            os.environ.setdefault(key, value)


# Manual launches get the same local-over-default precedence as the shell scripts.
load_project_env_file(PROJECT_ROOT / "config/system.local.env")
load_project_env_file(PROJECT_ROOT / "config/system.env")

ROS_WS = Path(os.environ.get("ROS_WS", PROJECT_ROOT / "ros2_ws")).expanduser().resolve()
MAPS_DIR = Path(os.environ.get("MAPS_DIR", ROS_WS / "maps")).expanduser().resolve()
BAGS_DIR = Path(os.environ.get("BAGS_DIR", ROS_WS / "bags")).expanduser().resolve()
START_MAPPING = Path(os.environ.get("START_MAPPING", ROS_WS / "start_mapping.sh")).expanduser().resolve()
STATIC_DIR = BASE_DIR / "static"

LIDAR_IP = os.environ.get("LIDAR_IP", "192.168.1.157")
LIDAR_TOPIC = os.environ.get("LIDAR_TOPIC", "/livox/lidar")
IMU_TOPIC = os.environ.get("IMU_TOPIC", "/livox/imu")
LIDAR_PORT = int(os.environ.get("LIDAR_PORT", "56666"))
LIDAR_IFACE = os.environ.get("LIDAR_IFACE", "end0")
DISK_MIN_FREE_GB = int(os.environ.get("DISK_MIN_FREE_GB", "8"))
DISK_STOP_FREE_GB = int(os.environ.get("DISK_STOP_FREE_GB", "4"))
DASHBOARD_HOST = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
DASHBOARD_TOKEN = os.environ.get("MID360_DASHBOARD_TOKEN", "")
ROS_DISTRO = os.environ.get("ROS_DISTRO", "jazzy")
ROS_SETUP = os.environ.get("ROS_SETUP", f"/opt/ros/{ROS_DISTRO}/setup.bash")
WS_INSTALL = Path(os.environ.get("ROS_INSTALL", ROS_WS / "install")).expanduser().resolve()
MAPS_DIR.mkdir(parents=True, exist_ok=True)
BAGS_DIR.mkdir(parents=True, exist_ok=True)

if DASHBOARD_HOST not in {"127.0.0.1", "localhost", "::1"} and not DASHBOARD_TOKEN:
    raise RuntimeError("Non-local Dashboard binding requires MID360_DASHBOARD_TOKEN")

# ---------------------------------------------------------------- ROS 环境
# 无论由谁启动（nohup/systemd/手工），都保证本进程带完整 ROS 2 Jazzy 环境。
# 动态链接器与 rclpy typesupport 搜索依赖 source setup.bash 产生的完整环境
# （LD_LIBRARY_PATH 等运行时无法再改），因此若缺失则经 bash source 后 re-exec 自己。
import sys as _sys
import shlex as _shlex

_ROS = str(Path(ROS_SETUP).expanduser().resolve().parent)
_WS_INSTALL = str(WS_INSTALL)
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


@app.middleware("http")
async def dashboard_auth(request, call_next):
    if DASHBOARD_TOKEN and request.url.path.startswith("/api/"):
        import hmac
        supplied = request.headers.get("authorization", "")
        expected = f"Bearer {DASHBOARD_TOKEN}"
        if not hmac.compare_digest(supplied, expected):
            return JSONResponse({"detail": "authentication required"}, status_code=401)
        response = await call_next(request)
        # The browser WebSocket API cannot set Authorization headers. Establish
        # a same-origin HttpOnly cookie after a successful token-authenticated API
        # request instead of putting the secret in the WebSocket URL/query string.
        response.set_cookie(
            "mid360_dashboard_auth", DASHBOARD_TOKEN, httponly=True,
            secure=request.url.scheme == "https", samesite="strict", path="/"
        )
        return response
    return await call_next(request)


def run_ros(args, timeout=30):
    """在 ROS 环境下执行 CLI 命令，返回 (rc, out)"""
    env = dict(os.environ)
    env["AMENT_PREFIX_PATH"] = f"{_ROS}:{_WS_INSTALL}"
    env["PYTHONPATH"] = f"{_ROS}/lib/python3.12/site-packages"
    env["LD_LIBRARY_PATH"] = f"{_ROS}/lib"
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
def iface_state(iface=None):
    iface = iface or LIDAR_IFACE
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


def resource_info():
    """Best-effort host and FAST-LIO resource telemetry from Linux proc/sysfs."""
    memory = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as stream:
            for line in stream:
                key, value = line.split(":", 1)
                if key in {"MemTotal", "MemAvailable"}:
                    memory[key] = int(value.split()[0])
    except (OSError, ValueError):
        pass

    temperatures = []
    for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            with open(path, encoding="ascii") as stream:
                value = float(stream.read().strip())
            if value > 0:
                temperatures.append(value / 1000.0)
        except (OSError, ValueError):
            continue

    rss_kb = 0
    for pid in proc_running(["fastlio_mapping"]):
        try:
            with open(f"/proc/{pid}/status", encoding="ascii") as stream:
                for line in stream:
                    if line.startswith("VmRSS:"):
                        rss_kb = max(rss_kb, int(line.split()[1]))
                        break
        except (OSError, ValueError, IndexError):
            continue

    try:
        load_1m = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        load_1m = None

    total = memory.get("MemTotal", 0) / 1024 / 1024
    available = memory.get("MemAvailable", 0) / 1024 / 1024
    return {
        "memory_total_gb": round(total, 1),
        "memory_available_gb": round(available, 1),
        "fastlio_rss_gb": round(rss_kb / 1024 / 1024, 2),
        "load_1m": load_1m,
        "max_temperature_c": round(max(temperatures), 1) if temperatures else None,
    }


def driver_service_state():
    env = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "livox-lidar"],
                           capture_output=True, text=True, timeout=5, env=env)
        return (r.stdout.strip() or r.stderr.strip() or "unknown")
    except Exception:
        return "unknown"


def disk_info(path=None):
    path = path or str(BAGS_DIR)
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

            lidar_node.create_subscription(CustomMsg, LIDAR_TOPIC, on_lidar, 10)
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

            imu_node.create_subscription(Imu, IMU_TOPIC, on_imu, 100)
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
        if rc != 0 or LIDAR_TOPIC not in out:
            return False, "未发现 /livox/lidar 话题，请确认雷达驱动在跑"
        free_gb = disk_info()["free_gb"]
        if free_gb < DISK_MIN_FREE_GB:
            return False, f"磁盘剩余 {free_gb}GB < {DISK_MIN_FREE_GB}GB，请先清理"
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
        "disk": disk_info(str(BAGS_DIR)),
        "resources": resource_info(),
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
    try:
        base, p = resolve_download_path(kind, name, MAPS_DIR, BAGS_DIR)
    except PermissionError:
        return JSONResponse({"error": "path traversal"}, 403)
    except FileNotFoundError:
        return JSONResponse({"error": "not found"}, 404)
    if p.is_dir() and kind == "bags":
        if mapctl.running() and mapctl.bag_dir:
            try:
                if Path(mapctl.bag_dir).resolve() == p:
                    return JSONResponse({"error": "cannot archive a bag while it is being recorded"}, 409)
            except OSError:
                pass
        # ZIP creation temporarily duplicates the bag on the same filesystem.
        # Refuse the operation unless the uncompressed upper bound still leaves
        # the configured emergency reserve available.
        bag_bytes = 0
        for root, _, files in os.walk(p, followlinks=False):
            for filename in files:
                candidate = Path(root) / filename
                if candidate.is_symlink():
                    continue
                try:
                    bag_bytes += candidate.stat().st_size
                except OSError:
                    continue
        free_bytes = os.statvfs(base).f_bavail * os.statvfs(base).f_frsize
        reserve_bytes = DISK_STOP_FREE_GB * 1024**3
        if free_bytes < bag_bytes + reserve_bytes:
            return JSONResponse(
                {"error": "insufficient free space to create a bag archive safely"},
                status_code=507,
            )
        zip_path = base / (p.name + ".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(p, followlinks=False):
                dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
                for fn in files:
                    fp = Path(root) / fn
                    if fp.is_symlink() or not fp.resolve().is_relative_to(p):
                        continue
                    z.write(fp, fp.relative_to(p))
        return FileResponse(zip_path, media_type="application/zip",
                            filename=p.name + ".zip")
    if p.is_file() and kind == "bags":
        return JSONResponse({"error": "bag download requires a bag directory"}, 400)
    return JSONResponse({"error": "not found"}, 404)


# ---------------------------------------------------------------- WebSocket 点云
@app.websocket("/ws/points")
async def ws_points(ws: WebSocket):
    if DASHBOARD_TOKEN:
        import hmac
        supplied = ws.cookies.get("mid360_dashboard_auth", "")
        if not hmac.compare_digest(supplied, DASHBOARD_TOKEN):
            await ws.close(code=1008)
            return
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
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 启动
if __name__ == "__main__":
    import uvicorn
    bridge.start()
    uvicorn.run(app, host=DASHBOARD_HOST, port=8082, log_level="warning")
