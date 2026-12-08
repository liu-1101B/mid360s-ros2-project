#!/usr/bin/env python3
"""
livox CustomMsg → sensor_msgs/PointCloud2 转换器
订阅 /livox/lidar (livox_ros_driver2/CustomMsg)，转发为 /livox/points (PointCloud2)。
用途：RViz 只认 PointCloud2，FAST-LIO 只认 CustomMsg，本节点让两者同时工作。
"""
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import PointCloud2, PointField
from livox_ros_driver2.msg import CustomMsg

FIELDS = [
    PointField(name='x', offset=0,  datatype=PointField.FLOAT32, count=1),
    PointField(name='y', offset=4,  datatype=PointField.FLOAT32, count=1),
    PointField(name='z', offset=8,  datatype=PointField.FLOAT32, count=1),
    PointField(name='intensity', offset=12, datatype=PointField.UINT8, count=1),
]
DT = np.dtype([('x', '<f4'), ('y', '<f4'), ('z', '<f4'),
               ('intensity', 'u1'), ('_pad', 'u1', 3)])  # 16 字节对齐


class Relay(Node):
    def __init__(self):
        super().__init__('livox_pc2_relay')
        self.pub = self.create_publisher(
            PointCloud2, '/livox/points', qos_profile_sensor_data)
        self.sub = self.create_subscription(
            CustomMsg, '/livox/lidar', self.cb, qos_profile_sensor_data)
        self.n = 0
        self.get_logger().info('转换器已启动: /livox/lidar(CustomMsg) -> /livox/points(PointCloud2)')

    def cb(self, msg):
        n = msg.point_num
        if n == 0:
            return
        pts = msg.points
        arr = np.zeros(n, dtype=DT)
        # numpy 批量填充（比逐点 append 快一个量级）
        xs = np.fromiter((p.x for p in pts), dtype=np.float32, count=n)
        ys = np.fromiter((p.y for p in pts), dtype=np.float32, count=n)
        zs = np.fromiter((p.z for p in pts), dtype=np.float32, count=n)
        inten = np.fromiter((p.reflectivity for p in pts), dtype=np.uint8, count=n)
        arr['x'], arr['y'], arr['z'], arr['intensity'] = xs, ys, zs, inten

        out = PointCloud2()
        out.header = msg.header          # frame_id = livox_frame
        out.height = 1
        out.width = n
        out.fields = FIELDS
        out.point_step = 16
        out.row_step = 16 * n
        out.is_bigendian = False
        out.is_dense = True
        out.data = arr.tobytes()
        self.pub.publish(out)
        self.n += 1
        if self.n % 50 == 1:
            self.get_logger().info(f'已转发 {self.n} 帧, 最近帧 {n} 点')


def main():
    rclpy.init()
    node = Relay()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
