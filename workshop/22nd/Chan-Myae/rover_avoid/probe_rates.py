#!/usr/bin/env python3
"""Measure the stereo pipeline on the RDK: rate, size, encoding and age of each image topic.

  python3 probe_rates.py [seconds] [topic ...]

Topics ending in camera_info are read as CameraInfo (cheap way to count big image topics).
age = now - header stamp (how old the picture is when it arrives). Needs: source /opt/tros/humble/setup.bash
"""
import sys
import time

import rclpy
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CameraInfo, Image

DEFAULT_TOPICS = ["/image_combine_raw", "/StereoNetNode/rectify_left_image",
                  "/StereoNetNode/stereonet_depth", "/StereoNetNode/stereonet_visual"]


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    topics = sys.argv[2:] or DEFAULT_TOPICS
    rclpy.init()
    node = rclpy.create_node("probe_rates")
    qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=1)
    stats = {t: {"n": 0, "age": [], "info": "no data"} for t in topics}

    def make_cb(topic):
        def cb(m):
            s = stats[topic]
            s["n"] += 1
            s["age"].append(time.time() - (m.header.stamp.sec + m.header.stamp.nanosec * 1e-9))
            s["info"] = f"{m.width}x{m.height} {getattr(m, 'encoding', 'camera_info')}"
        return cb

    for t in topics:
        node.create_subscription(CameraInfo if t.endswith("camera_info") else Image, t, make_cb(t), qos)
    warm = time.time() + 2.0                        # discovery
    while time.time() < warm:
        rclpy.spin_once(node, timeout_sec=0.1)
    for s in stats.values():
        s["n"], s["age"] = 0, []
    t0 = time.time()
    while time.time() - t0 < secs:
        rclpy.spin_once(node, timeout_sec=0.1)
    for t, s in stats.items():
        ages = sorted(s["age"])
        age = f"{ages[len(ages) // 2] * 1000:6.0f} ms" if ages else "     -"
        print(f"{t:36s} {s['n'] / secs:5.1f} Hz  {s['info']:20s} age {age}")


if __name__ == "__main__":
    main()
