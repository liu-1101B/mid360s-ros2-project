#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Livox MID-360S 点云快照工具：订阅 /livox/lidar，抓帧渲染成 PNG 保存。

用法（先确保驱动在跑，如 ~/ros2_ws/start_livox.sh）：
  ~/ros2_ws/livox_snap.py                 # 抓 3 帧，间隔 1 秒
  ~/ros2_ws/livox_snap.py -n 5 -s 2       # 抓 5 帧，间隔 2 秒
  ~/ros2_ws/livox_snap.py --loop 5        # 每 5 秒抓一帧，持续运行（Ctrl+C 停止）
  ~/ros2_ws/livox_snap.py -o /path/dir    # 指定输出目录

默认输出：~/Desktop/livox_snapshots/m360_<时间戳>_f<帧号>.png
"""
import argparse
import os
import time

import numpy as np
import rclpy
from rclpy.node import Node

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from livox_ros_driver2.msg import CustomMsg


class SnapNode(Node):
    def __init__(self):
        super().__init__("livox_snap")
        self.latest = None          # 最近一帧点 (N,3)
        self.latest_total = 0       # 原始点数
        self.sub = self.create_subscription(CustomMsg, "/livox/lidar", self.cb, 10)

    def cb(self, msg):
        n = msg.point_num
        if n == 0:
            return
        pts = np.empty((n, 3), dtype=np.float64)
        for i, p in enumerate(msg.points):
            pts[i, 0] = p.x
            pts[i, 1] = p.y
            pts[i, 2] = p.z
        m = np.isfinite(pts).all(axis=1) & (np.abs(pts).max(axis=1) < 200.0)
        self.latest = pts[m]
        self.latest_total = n


def render(pts, path, total_n):
    z = pts[:, 2]
    lo, hi = np.percentile(z, 1), np.percentile(z, 99)
    if hi - lo < 1e-3:
        hi = lo + 1.0
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.5))

    ax = axes[0]  # 俯视图 X-Y
    ax.scatter(pts[:, 0], pts[:, 1], c=z, cmap="viridis", vmin=lo, vmax=hi,
               s=0.5, linewidths=0)
    ax.set_aspect("equal")
    ax.set_xlabel("X (m)")
    ax.set_ylabel("Y (m)")
    ax.set_title("Top view (X-Y), color = height")
    ax.grid(alpha=0.3)

    ax2 = axes[1]  # 前视图 X-Z
    ax2.scatter(pts[:, 0], pts[:, 2], c=z, cmap="viridis", vmin=lo, vmax=hi,
                s=0.5, linewidths=0)
    ax2.set_aspect("equal")
    ax2.set_xlabel("X (m)")
    ax2.set_ylabel("Z (m)")
    ax2.set_title("Front view (X-Z), color = height")
    ax2.grid(alpha=0.3)

    fig.suptitle(f"Livox MID-360S  {time.strftime('%Y-%m-%d %H:%M:%S')}  "
                 f"points={total_n}", fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description="Livox point cloud snapshot to PNG")
    ap.add_argument("-n", "--frames", type=int, default=3, help="抓帧数（默认3）")
    ap.add_argument("-s", "--interval", type=float, default=1.0, help="帧间隔秒（默认1）")
    ap.add_argument("--loop", type=float, nargs="?", const=5.0, default=None,
                    help="持续模式：每 N 秒抓一帧，Ctrl+C 停止")
    ap.add_argument("-o", "--outdir", default=os.path.expanduser(
        "~/Desktop/livox_snapshots"), help="输出目录")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)

    rclpy.init()
    node = SnapNode()
    print(f"等待 /livox/lidar 数据（15 秒超时）...")
    t0 = time.time()
    while node.latest is None and time.time() - t0 < 15 and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.2)
    if node.latest is None:
        print("[错误] 没收到点云！确认驱动在跑：ros2 topic hz /livox/lidar")
        rclpy.shutdown()
        return

    idx = 0
    print(f"开始抓帧，输出目录: {args.outdir}")
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)
            if node.latest is None:
                time.sleep(0.05)
                continue
            ts = time.strftime("%Y%m%d_%H%M%S")
            path = os.path.join(args.outdir, f"m360_{ts}_f{idx:03d}.png")
            render(node.latest, path, node.latest_total)
            print(f"已保存: {path}  ({node.latest_total} 点)")
            idx += 1
            if args.loop is None and idx >= args.frames:
                break
            time.sleep(args.interval if args.loop is None else args.loop)
    except KeyboardInterrupt:
        print("\n手动停止。")
    finally:
        print(f"共保存 {idx} 帧到 {args.outdir}")
        rclpy.shutdown()


if __name__ == "__main__":
    main()
