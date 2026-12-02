#!/usr/bin/env python3
"""Check that MID-360S point cloud and IMU messages are arriving."""
import argparse
import time

import rclpy
from rclpy.node import Node
from livox_ros_driver2.msg import CustomMsg
from sensor_msgs.msg import Imu


class HealthProbe(Node):
    def __init__(self):
        super().__init__("mid360_health_probe")
        self.lidar_count = 0
        self.imu_count = 0
        self.last_lidar = None
        self.last_imu = None
        self.create_subscription(CustomMsg, "/livox/lidar", self.on_lidar, 10)
        self.create_subscription(Imu, "/livox/imu", self.on_imu, 100)

    def on_lidar(self, msg):
        self.lidar_count += 1
        self.last_lidar = time.monotonic()

    def on_imu(self, msg):
        self.imu_count += 1
        self.last_imu = time.monotonic()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--min-lidar", type=int, default=3)
    parser.add_argument("--min-imu", type=int, default=10)
    args = parser.parse_args()

    rclpy.init()
    node = HealthProbe()
    deadline = time.monotonic() + args.timeout
    try:
        while time.monotonic() < deadline and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
            if node.lidar_count >= args.min_lidar and node.imu_count >= args.min_imu:
                print(f"OK lidar={node.lidar_count} imu={node.imu_count}")
                return 0
        print(f"NO_DATA lidar={node.lidar_count} imu={node.imu_count}")
        return 1
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
