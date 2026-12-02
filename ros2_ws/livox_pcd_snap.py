#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Livox MID-360S 点云快照 → PCD 文件（机器狗感知/定位可直接读取）

PCD 格式: binary, FIELDS = x y z intensity (float32 x3 + uint8)

用法（先确保驱动在跑：~/ros2_ws/start_livox.sh）：
  ~/ros2_ws/livox_pcd_snap.py                 # 抓 3 帧，间隔 1 秒
  ~/ros2_ws/livox_pcd_snap.py -n 10 -s 1      # 抓 10 帧，间隔 1 秒（约 1 秒一帧，凑成 10 秒扫描）
  ~/ros2_ws/livox_pcd_snap.py --loop 1        # 持续模式：每 1 秒存一帧，Ctrl+C 停止
  ~/ros2_ws/livox_pcd_snap.py -o /path/dir    # 指定输出目录

默认输出：~/Desktop/livox_pcd/m360_<时间戳>_f<帧号>.pcd
"""
import argparse
import os
import time

import numpy as np
import rclpy
from rclpy.node import Node

from livox_ros_driver2.msg import CustomMsg

PCD_DT = np.dtype([("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "u1")])


class SnapNode(Node):
    def __init__(self):
        super().__init__("livox_pcd_snap")
        self.latest = None      # (N,3) float64
        self.latest_int = None  # (N,) uint8 反射强度
        self.latest_total = 0
        self.create_subscription(CustomMsg, "/livox/lidar", self.cb, 10)

    def cb(self, msg):
        n = msg.point_num
        if n == 0:
            return
        pts = np.empty((n, 3), dtype=np.float64)
        inten = np.empty(n, dtype=np.uint8)
        for i, p in enumerate(msg.points):
            pts[i, 0] = p.x
            pts[i, 1] = p.y
            pts[i, 2] = p.z
            inten[i] = p.reflectivity
        m = np.isfinite(pts).all(axis=1) & (np.abs(pts).max(axis=1) < 200.0)
        self.latest = pts[m]
        self.latest_int = inten[m]
        self.latest_total = n


def save_pcd(pts, inten, path):
    """保存 binary PCD (x y z intensity)"""
    n = len(pts)
    arr = np.empty(n, dtype=PCD_DT)
    arr["x"] = pts[:, 0]
    arr["y"] = pts[:, 1]
    arr["z"] = pts[:, 2]
    arr["intensity"] = inten
    header = (
        "# .PCD v0.7 - Point Cloud Data file format (Livox MID-360S, "
        f"{time.strftime('%Y-%m-%d %H:%M:%S')})\n"
        "VERSION 0.7\n"
        "FIELDS x y z intensity\n"
        "SIZE 4 4 4 1\n"
        "TYPE F F F U\n"
        "COUNT 1 1 1 1\n"
        f"WIDTH {n}\n"
        "HEIGHT 1\n"
        f"VIEWPORT 0 {n} 0 {n}\n"
        f"POINTS {n}\n"
        "DATA binary\n"
    )
    with open(path, "wb") as f:
        f.write(header.encode("ascii"))
        arr.tofile(f)


def main():
    ap = argparse.ArgumentParser(description="Livox point cloud snapshot to PCD")
    ap.add_argument("-n", "--frames", type=int, default=3, help="抓帧数（默认3）")
    ap.add_argument("-s", "--interval", type=float, default=1.0, help="帧间隔秒（默认1）")
    ap.add_argument("--loop", type=float, nargs="?", const=1.0, default=None,
                    help="持续模式：每 N 秒存一帧，Ctrl+C 停止")
    ap.add_argument("-o", "--outdir", default=os.path.expanduser(
        "~/Desktop/livox_pcd"), help="输出目录")
    ap.add_argument("--merge", action="store_true",
                    help="合并模式：把这段时间内所有帧拼成【一个】PCD（某地点的完整点云）")
    ap.add_argument("-d", "--duration", type=float, default=5.0,
                    help="合并模式采集时长（秒，默认5）")
    ap.add_argument("--tag", default="", help="文件名标签，如 --tag 实验室门口")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)

    rclpy.init()
    node = SnapNode()
    print("等待 /livox/lidar 数据（15 秒超时）...")
    t0 = time.time()
    while node.latest is None and time.time() - t0 < 15 and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.2)
    if node.latest is None:
        print("[错误] 没收到点云！确认驱动在跑：ros2 topic hz /livox/lidar")
        rclpy.shutdown()
        return

    if args.merge:
        # 合并模式：采集 duration 秒内全部帧 → 拼成一个 PCD
        tag = args.tag.replace(" ", "_")
        ts = time.strftime("%Y%m%d_%H%M%S")
        name = f"m360_{tag}_{ts}.pcd" if tag else f"m360_merged_{ts}.pcd"
        path = os.path.join(args.outdir, name)
        print(f"[合并模式] 采集 {args.duration:.0f} 秒内全部帧 → 1 个文件: {path}")
        t_end = time.time() + args.duration
        all_pts, all_int, n_frames = [], [], 0
        try:
            while rclpy.ok() and time.time() < t_end:
                rclpy.spin_once(node, timeout_sec=0.05)
                if node.latest is not None:
                    all_pts.append(node.latest.copy())
                    all_int.append(node.latest_int.copy())
                    n_frames += 1
            merged_pts = np.concatenate(all_pts, axis=0)
            merged_int = np.concatenate(all_int, axis=0)
            save_pcd(merged_pts, merged_int, path)
            print(f"已保存: {path}  ({n_frames} 帧合并, {len(merged_pts)} 点, "
                  f"{os.path.getsize(path)/1e6:.2f} MB)")
        except KeyboardInterrupt:
            if all_pts:
                merged_pts = np.concatenate(all_pts, axis=0)
                merged_int = np.concatenate(all_int, axis=0)
                save_pcd(merged_pts, merged_int, path)
                print(f"\n中途停止，已保存 {n_frames} 帧合并结果: {path}")
            else:
                print("\n无数据，未保存。")
        rclpy.shutdown()
        return

    idx = 0
    print(f"开始抓帧 → {args.outdir}")
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)
            if node.latest is None:
                time.sleep(0.05)
                continue
            ts = time.strftime("%Y%m%d_%H%M%S")
            path = os.path.join(args.outdir, f"m360_{ts}_f{idx:03d}.pcd")
            save_pcd(node.latest, node.latest_int, path)
            mb = os.path.getsize(path) / 1e6
            print(f"已保存: {path}  ({node.latest_total} 点, {mb:.2f} MB)")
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
