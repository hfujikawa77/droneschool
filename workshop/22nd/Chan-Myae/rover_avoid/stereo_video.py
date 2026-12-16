#!/usr/bin/env python3
"""Stream the stereo camera to Mission Planner / QGroundControl (H.264 RTP over UDP, like BlueOS).

The camera can be opened by only one program, so while the depth pipeline runs the video comes
from its ROS topics:

  --view camera (default)  left camera, already H.264-encoded in hardware by stereo_fast.launch.py
                           (/image_h264, 640x360 from the camera's hardware scaler, ~60 fps, ~60 ms).
                           This script only cuts the frames into RTP packets: no encoding, no ffmpeg.
  --view depth             camera + coloured depth (/StereoNetNode/stereonet_visual, ~10 fps).
                           Encoded here with the hardware encoder. Needs STEREO_VISUAL=True.

  python3 stereo_video.py                         # camera -> 192.168.1.173:5600
  python3 stereo_video.py --view depth
  python3 stereo_video.py --dest 192.168.1.50:5600

Why it is fast: RTP timestamps come from the camera time of each frame (not a guessed frame rate),
each frame is sent as soon as it arrives, and only the newest picture is ever kept (no queue).

Needs: source /opt/tros/humble/setup.bash (rclpy, img_msgs); hobot_vio for --view depth.
"""
import argparse
import os
import random
import socket
import struct
import sys
import time

import numpy as np

TOPICS = {"camera": "/image_h264", "depth": "/StereoNetNode/stereonet_visual"}
RTP_PAYLOAD = 1200                         # bytes per UDP packet (fits any Wi-Fi / VPN MTU)


def split_nals(annexb):
    """Annex-B byte stream -> list of NAL units (without start codes)"""
    out, i, n = [], 0, len(annexb)
    starts = []
    while True:
        j = annexb.find(b"\x00\x00\x01", i)
        if j < 0:
            break
        starts.append(j + 3)
        i = j + 3
    for k, s in enumerate(starts):
        e = starts[k + 1] - 3 if k + 1 < len(starts) else n
        if k + 1 < len(starts) and e > s and annexb[e - 1] == 0:   # 4-byte start code 00 00 00 01
            e -= 1
        if e > s:
            out.append(annexb[s:e])
    return out


class RtpH264:
    """RFC 6184 packetizer: single NAL packets, FU-A for big NALs. Marker bit on the last packet of a frame."""

    def __init__(self, dest):
        host, port = dest.rsplit(":", 1)
        self.addr = (host, int(port))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seq = random.randrange(1 << 16)
        self.ssrc = random.randrange(1 << 32)
        self.sps = self.pps = None
        self.started = False                  # wait for a keyframe so the receiver can decode at once
        self.frames = self.bytes = 0

    def _packet(self, payload, ts, marker):
        hdr = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 96, self.seq, ts & 0xFFFFFFFF, self.ssrc)
        self.seq = (self.seq + 1) & 0xFFFF
        self.sock.sendto(hdr + payload, self.addr)
        self.bytes += len(payload) + 12

    def send_frame(self, annexb, t_sec):
        nals = split_nals(annexb)
        types = [nal[0] & 0x1F for nal in nals]
        for nal, t in zip(nals, types):
            if t == 7:
                self.sps = nal
            elif t == 8:
                self.pps = nal
        if 5 in types:                                       # IDR: make sure SPS/PPS go first
            if 7 not in types and self.sps and self.pps:
                nals, types = [self.sps, self.pps] + nals, [7, 8] + types
            if self.sps and self.pps:
                self.started = True
        if not self.started:
            return False
        ts = int(t_sec * 90000)
        for k, nal in enumerate(nals):
            last = k == len(nals) - 1
            if len(nal) <= RTP_PAYLOAD:
                self._packet(nal, ts, last)
                continue
            ind = (nal[0] & 0xE0) | 28                       # FU-A
            typ = nal[0] & 0x1F
            body = nal[1:]
            for off in range(0, len(body), RTP_PAYLOAD - 2):
                chunk = body[off:off + RTP_PAYLOAD - 2]
                first, end = off == 0, off + RTP_PAYLOAD - 2 >= len(body)
                fu = typ | (0x80 if first else 0) | (0x40 if end else 0)
                self._packet(bytes([ind, fu]) + chunk, ts, last and end)
        self.frames += 1
        return True


class Stats:
    def __init__(self, label):
        self.label, self.t, self.n, self.age = label, time.time(), 0, []

    def add(self, age_s):
        self.n += 1
        if age_s is not None and 0 <= age_s < 10:
            self.age.append(age_s)
        dt = time.time() - self.t
        if dt >= 5:
            a = sorted(self.age)
            age = f", picture age {a[len(a) // 2] * 1000:.0f} ms" if a else ""
            print(f"  {self.label}: {self.n / dt:.1f} fps{age}", flush=True)
            self.t, self.n, self.age = time.time(), 0, []


def bgr_to_nv12(bgr):
    """BGR (H×W×3) -> NV12 bytes (hardware encoder input)"""
    import cv2
    h, w = bgr.shape[:2]
    i420 = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420).reshape(-1)
    y, u, v = i420[:w * h], i420[w * h:w * h * 5 // 4], i420[w * h * 5 // 4:]
    uv = np.empty(w * h // 2, np.uint8)
    uv[0::2], uv[1::2] = u, v
    return np.concatenate([y, uv]).tobytes()


def run_camera(node, args, rtp):
    """Forward the hardware H.264 frames from stereo_fast.launch.py"""
    from img_msgs.msg import H26XFrame
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    stats = Stats("camera video")
    state = {"last_pts": None, "info": False}

    def on_frame(m):
        pts = m.pts.sec + m.pts.nanosec * 1e-9
        if pts == state["last_pts"]:
            return
        state["last_pts"] = pts
        if rtp.send_frame(bytes(m.data), pts):
            if not state["info"]:
                print(f"streaming camera {m.width}x{m.height} -> {args.dest} (hardware H.264, RTP)", flush=True)
                state["info"] = True
            stats.add(time.time() - pts)

    # depth 10 + best effort: every H.264 frame matters (a lost frame smears the picture until the next keyframe)
    node.create_subscription(H26XFrame, TOPICS["camera"], on_frame,
                             QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT))


def run_depth(node, args, rtp):
    """Encode the coloured depth view here (stereonet_visual is BGR)"""
    from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Image
    from hobot_vio import libsrcampy as srcampy
    stats = Stats("depth video")
    enc = {"e": None, "size": None}

    def on_image(m):
        if m.encoding != "bgr8":
            return
        if enc["e"] is None:
            e = srcampy.Encoder()
            if e.encode(args.channel, 1, m.width, m.height, args.bitrate) != 0:
                sys.exit(f"hardware encoder rejected {m.width}x{m.height} (channel {args.channel} in use?)")
            enc["e"], enc["size"] = e, (m.width, m.height)
            print(f"streaming depth {m.width}x{m.height} -> {args.dest} (H.264 RTP, {args.bitrate} kbps)", flush=True)
        if enc["size"] != (m.width, m.height):
            return
        bgr = np.frombuffer(m.data, np.uint8).reshape(m.height, m.width, 3)
        enc["e"].send_frame(bgr_to_nv12(bgr))
        data = enc["e"].get_img()
        if data and rtp.send_frame(data, time.time()):
            stats.add(time.time() - (m.header.stamp.sec + m.header.stamp.nanosec * 1e-9))

    # keep only the newest picture: never encode an old frame
    node.create_subscription(Image, TOPICS["depth"], on_image,
                             QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                                        reliability=ReliabilityPolicy.BEST_EFFORT))
    return enc


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--view", choices=list(TOPICS), default="camera")
    p.add_argument("--dest", default=os.environ.get("MP_DEST", "192.168.1.173:5600"), help="Mission Planner PC ip:port")
    p.add_argument("--bitrate", type=int, default=1500, help="[depth] kbps")
    p.add_argument("--channel", type=int, default=0, help="[depth] hardware encoder channel (the camera video uses 1)")
    args = p.parse_args()

    try:
        import rclpy
        from rclpy.node import Node
    except ImportError:
        sys.exit("ROS is not loaded: source /opt/tros/humble/setup.bash first (or use ./video.sh)")

    rtp = RtpH264(args.dest)
    rclpy.init()
    node = Node("stereo_video")
    enc = run_camera(node, args, rtp) if args.view == "camera" else run_depth(node, args, rtp)
    print(f"waiting for {TOPICS[args.view]} ... (start the camera with ./stereo.sh start)", flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if enc and enc.get("e"):
            enc["e"].close()


if __name__ == "__main__":
    main()
