#!/usr/bin/env python3
"""Check the hardware H.264 topic: frame rate, size, bitrate, keyframes, and age (now - pts).

  python3 probe_h264.py [seconds] [topic]       default 8 s, /image_h264
"""
import sys
import time

import rclpy
from img_msgs.msg import H26XFrame
from rclpy.qos import QoSProfile, ReliabilityPolicy


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    topic = sys.argv[2] if len(sys.argv) > 2 else "/image_h264"
    rclpy.init()
    node = rclpy.create_node("probe_h264")
    st = {"n": 0, "bytes": 0, "key": 0, "age": [], "info": "no data"}

    def cb(m):
        d = bytes(m.data)
        st["n"] += 1
        st["bytes"] += len(d)
        if b"\x00\x00\x01\x67" in d[:200] or b"\x00\x00\x01\x65" in d[:200]:
            st["key"] += 1
        st["age"].append(time.time() - (m.pts.sec + m.pts.nanosec * 1e-9))
        st["info"] = f"{m.width}x{m.height} {bytes(m.encoding).rstrip(bytes(1)).decode()}"

    node.create_subscription(H26XFrame, topic, cb, QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT))
    warm = time.time() + 2.0
    while time.time() < warm:
        rclpy.spin_once(node, timeout_sec=0.1)
    st.update(n=0, bytes=0, key=0, age=[])
    t0 = time.time()
    while time.time() - t0 < secs:
        rclpy.spin_once(node, timeout_sec=0.1)
    ages = sorted(st["age"])
    age = f"{ages[len(ages) // 2] * 1000:.0f} ms" if ages else "-"
    print(f"{topic}: {st['n'] / secs:.1f} fps  {st['info']}  {st['bytes'] * 8 / secs / 1000:.0f} kbps  "
          f"keyframes {st['key']}  age {age}")


if __name__ == "__main__":
    main()
