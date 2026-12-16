#!/usr/bin/env python3
"""ステレオカメラ → MAVLink OBSTACLE_DISTANCE ブリッジ（コース2: Rover 障害物回避）
Stereo camera -> MAVLink OBSTACLE_DISTANCE bridge (Course 2: Rover obstacle avoidance)

ArduPilot 側の設定 / ArduPilot side:  PRX1_TYPE=2 (MAVLink), OA_TYPE=1 (BendyRuler)

入力ソース / sources:
  --source sim    仮想障害物 (JSON) を、機体の位置・向きからカメラ視野内でレイキャストする。
                  SITL 用。実際のステレオカメラと同じ視野・距離・ノイズを真似る。
                  Raycasts virtual obstacles inside the camera FOV from the vehicle pose (SITL).
  --source ros2   RDK X5 のステレオ深度画像 (ROS 2 sensor_msgs/Image) を使う。
                  Uses the RDK X5 stereo depth image (ROS 2 sensor_msgs/Image).

どちらのソースも同じ OBSTACLE_DISTANCE を送るので、SITL → 実機で ArduPilot 側は何も変わらない。
Both sources send the same message, so nothing changes on the ArduPilot side SITL -> real rover.

例 / examples:
  python3 stereo_obstacle_bridge.py --source sim --obstacles obstacles_course.json
  python3 stereo_obstacle_bridge.py --source ros2 --connect udpout:192.168.1.10:14560 \\
      --depth-topic /StereoNetNode/stereonet_depth --info-topic /StereoNetNode/camera_info
"""
import argparse
import json
import math
import random
import os
import sys
import time

# RDK: Control Center の venv の pymavlink へのリンク（pylib/）を、PYTHONPATH を壊さずに追加
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib"))
import numpy as np

# OBSTACLE_DISTANCE exists only in MAVLink 2; pymavlink uses MAVLink 1 unless this is set before import
os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil

SECTORS = 72                 # OBSTACLE_DISTANCE の distances[] の要素数 / fixed by MAVLink
NO_OBSTACLE = None           # 区間に障害物なし → max_distance+1 cm を送る（ArduPilot は無視＝空き）


# ---------------------------------------------------------------------------
# 共通: 区間の距離 (m) → OBSTACLE_DISTANCE
# ---------------------------------------------------------------------------
def send_heartbeat(master):
    master.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_ONBOARD_CONTROLLER,
                              mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)


class ObstacleSender:
    def __init__(self, master, fov_deg, min_m, max_m, yaw_offset_deg=0.0):
        self.master = master
        self.fov = fov_deg
        self.min_cm = int(min_m * 100)
        self.max_cm = int(max_m * 100)
        self.increment = fov_deg / SECTORS               # 例: 90° / 72 = 1.25°
        self.angle_offset = -fov_deg / 2 + yaw_offset_deg  # 区間 0 の角度（右回り正, 前方 0°）
        self.boot = time.time()
        self.last_hb = 0.0

    def sector_angles_deg(self):
        """各区間の中心角（機体前方 0°、右回り正）"""
        return [self.angle_offset + (j + 0.5) * self.increment for j in range(SECTORS)]

    def send(self, distances_m):
        if time.time() - self.last_hb > 1.0:              # 1 Hz の HEARTBEAT（router に居場所を知らせ続ける）
            send_heartbeat(self.master)
            self.last_hb = time.time()
        dist_cm = []
        for d in distances_m:
            if d is None or not math.isfinite(d) or d * 100 > self.max_cm:
                dist_cm.append(self.max_cm + 1)         # 障害物なし
            else:
                dist_cm.append(int(max(d * 100, self.min_cm)))
        self.master.mav.obstacle_distance_send(
            int((time.time() - self.boot) * 1e6),
            mavutil.mavlink.MAV_DISTANCE_SENSOR_UNKNOWN,  # ステレオ用の型は無い
            dist_cm,
            0,                                           # increment (uint8) は使わない
            self.min_cm, self.max_cm,
            self.increment,                              # increment_f
            self.angle_offset,
            mavutil.mavlink.MAV_FRAME_BODY_FRD)


# ---------------------------------------------------------------------------
# ソース 1: 仮想ステレオカメラ（SITL）
# ---------------------------------------------------------------------------
def ray_circle(pn, pe, dn, de, cn, ce, r):
    """原点 (pn,pe)・方向 (dn,de) のレイと円の最初の交点までの距離。無ければ None"""
    fn, fe = pn - cn, pe - ce
    b = fn * dn + fe * de
    c = fn * fn + fe * fe - r * r
    disc = b * b - c
    if disc < 0:
        return None
    s = math.sqrt(disc)
    for t in (-b - s, -b + s):
        if t > 0:
            return t
    return None


def ray_segment(pn, pe, dn, de, an, ae, bn, be):
    """レイと線分 a-b の交点までの距離。無ければ None"""
    sn, se = bn - an, be - ae
    den = dn * se - de * sn
    if abs(den) < 1e-9:
        return None
    qn, qe = an - pn, ae - pe
    t = (qn * se - qe * sn) / den
    u = (qn * de - qe * dn) / den
    if t > 0 and 0 <= u <= 1:
        return t
    return None


def load_obstacles(path):
    """JSON の障害物を、円と線分のリストに変換する（座標は EKF 原点からの北・東 m）"""
    with open(path) as f:
        data = json.load(f)
    circles, segments = [], []
    for ob in data["obstacles"]:
        if ob["type"] == "circle":
            circles.append((ob["n"], ob["e"], ob["r"]))
        elif ob["type"] == "box":
            n, e, ln, we = ob["n"], ob["e"], ob["len_n"] / 2, ob["len_e"] / 2
            c = [(n - ln, e - we), (n - ln, e + we), (n + ln, e + we), (n + ln, e - we)]
            segments += [(*c[i], *c[(i + 1) % 4]) for i in range(4)]
        else:
            raise ValueError(f"unknown obstacle type {ob['type']}")
    return circles, segments


def raycast(pose, angles_deg, circles, segments, max_m, noise):
    pn, pe, yaw = pose
    # only obstacles the camera could reach (a post field can have hundreds; Python is slow on the RDK)
    circles = [c for c in circles if math.hypot(c[0] - pn, c[1] - pe) - c[2] <= max_m]
    out = []
    for a in angles_deg:
        th = yaw + math.radians(a)
        dn, de = math.cos(th), math.sin(th)
        best = None
        for cn, ce, r in circles:
            t = ray_circle(pn, pe, dn, de, cn, ce, r)
            if t is not None and (best is None or t < best):
                best = t
        for s in segments:
            t = ray_segment(pn, pe, dn, de, *s)
            if t is not None and (best is None or t < best):
                best = t
        if best is not None and best <= max_m:
            best *= 1 + random.gauss(0, noise)          # ステレオ深度は距離に比例して誤差が増える
            out.append(best)
        else:
            out.append(NO_OBSTACLE)
    return out


def run_sim(args, master, sender):
    circles, segments = load_obstacles(args.obstacles)
    # SITL は要求しないと何も流さないので、位置と姿勢を 20 Hz で要求する
    for msg_id in (mavutil.mavlink.MAVLINK_MSG_ID_LOCAL_POSITION_NED,
                   mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE):
        master.mav.command_long_send(
            master.target_system, master.target_component,
            mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0, msg_id, 50000, 0, 0, 0, 0, 0)
    pn = pe = yaw = None
    angles = sender.sector_angles_deg()
    period, nxt, last_log = 1.0 / args.rate, time.time(), 0
    print(f"[sim] obstacles: {len(circles)} circles / {len(segments)} segments, FOV {args.fov} deg, {args.max_range} m")
    while True:
        while True:
            m = master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=False)
            if m is None:
                break
            if m.get_type() == "LOCAL_POSITION_NED":
                pn, pe = m.x, m.y
            else:
                yaw = m.yaw
        now = time.time()
        if now >= nxt:
            nxt += period
            if pn is not None and yaw is not None:
                d = raycast((pn, pe, yaw), angles, circles, segments, args.max_range, args.noise)
                sender.send(d)
                if now - last_log > 1:
                    last_log = now
                    hits = [x for x in d if x is not None]
                    print(f"[sim] pos N{pn:6.1f} E{pe:6.1f} yaw{math.degrees(yaw):6.1f}°  "
                          f"最近接 {min(hits):.2f} m" if hits else
                          f"[sim] pos N{pn:6.1f} E{pe:6.1f}  障害物なし")
        time.sleep(0.005)


# ---------------------------------------------------------------------------
# ソース 2: RDK X5 ステレオ深度画像（ROS 2）
# ---------------------------------------------------------------------------
def depth_to_sectors(depth_m, fx, fy, cx, cy, angles_deg, cam_height_m,
                     min_obstacle_h=0.08, max_obstacle_h=1.0, min_m=0.3, max_m=8.0,
                     min_pixels=15, stride=1):
    """深度画像 (H×W, m) → 区間ごとの最近接距離 (m) のリスト

    - 床と天井を落とす: 各画素の地面からの高さを計算し、min_obstacle_h〜max_obstacle_h だけ残す
      （カメラは水平・前向き、取付高さ cam_height_m を仮定）
    - 区間ごとに 5 パーセンタイルを使う（ステレオの飛び値に強い）
    - stride: 画素の間引き（2 なら 1/4 の画素）。RDK 上の速度用
    速さ: 区間ごとに画像を走査せず、(区間, 距離) で 1 回ソートしてから各区間の 5% 点を取る
    """
    z = depth_m[::stride, ::stride].astype(np.float32)
    h, w = z.shape
    v = (np.arange(h, dtype=np.float32) * stride)[:, None]
    u = (np.arange(w, dtype=np.float32) * stride)[None, :]
    x = (u - cx) * z / fx                                # 右が正
    height = cam_height_m - (v - cy) * z / fy            # 地面からの高さ
    valid = (z > min_m) & (z < max_m) & (height > min_obstacle_h) & (height < max_obstacle_h)
    zv, xv = z[valid], np.broadcast_to(x, z.shape)[valid]
    rng = np.sqrt(xv * xv + zv * zv)                     # 水平面での距離
    ang = np.degrees(np.arctan2(xv, zv))                 # 前方 0°、右が正（FRD と同じ）

    n = len(angles_deg)
    inc = angles_deg[1] - angles_deg[0]
    first = angles_deg[0] - inc / 2
    idx = np.floor((ang - first) / inc).astype(np.int32)
    keep = (idx >= 0) & (idx < n)
    idx, rng = idx[keep], rng[keep]
    order = np.lexsort((rng, idx))                       # 区間ごとに距離の昇順
    idx, rng = idx[order], rng[order]
    starts = np.searchsorted(idx, np.arange(n), "left")
    ends = np.searchsorted(idx, np.arange(n), "right")
    need = max(1, int(round(min_pixels / (stride * stride))))
    out = []
    for j in range(n):
        cnt = ends[j] - starts[j]
        if cnt >= need:
            k = starts[j] + int(0.05 * (cnt - 1))        # 5 パーセンタイル（ソート済みなので添字で取れる）
            out.append(float(rng[k]))
        else:
            out.append(NO_OBSTACLE)
    return out


def correct_depth(raw_m, scale=1.0, inv_offset=0.0):
    """生の深度 → 補正後の深度 (m)。1/Z = 1/(scale*raw) + inv_offset

    GS130W + 1920x1080 設定では、縮小時に cx がずれて視差にオフセットが乗る。
    視差は 1/Z に比例するので、補正は 1/Z の一次式になる。0 (無効) は 0 のまま。
    """
    raw = np.asarray(raw_m, dtype=np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = 1.0 / (scale * raw) + inv_offset
        z = np.where((raw > 0) & (inv > 0), 1.0 / inv, 0.0)
    return z.astype(np.float32)


class SectorSmoother:
    """区間ごとに直近 n フレームの中央値（1 フレームだけのノイズで区間が点滅しないように）

    n フレーム中、半分以上で値がある区間だけ障害物とする。n=1 なら何もしない。
    """
    def __init__(self, n):
        self.n = max(1, n)
        self.hist = []

    def __call__(self, dist):
        self.hist = (self.hist + [dist])[-self.n:]
        if self.n == 1:
            return dist
        out = []
        need = (len(self.hist) + 1) // 2
        for vals in zip(*self.hist):
            v = [x for x in vals if x is not None]
            out.append(float(np.median(v)) if len(v) >= need else NO_OBSTACLE)
        return out


def check_line(dist, angles, depth_m, cx, cy):
    """--check 用: 最近接の障害物の角度と距離、画像中心の生の深度を 1 行で"""
    hits = [(x, a) for x, a in zip(dist, angles) if x is not None]
    v, u = int(round(cy)), int(round(cx))
    h, w = depth_m.shape
    patch = depth_m[max(v - 3, 0):min(v + 4, h), max(u - 3, 0):min(u + 4, w)]
    center = float(np.median(patch)) if patch.size else float("nan")
    near = f"nearest {min(hits)[0]:.2f} m at {min(hits)[1]:+5.1f} deg" if hits else "clear"
    bar = "".join("#" if x is not None and x < 0.5 else "+" if x is not None else "." for x in dist[::2])
    return f"{near:28s} centre depth {center:.2f} m  L[{bar}]R"


def run_ros2(args, sender):
    try:
        import rclpy
        from rclpy.node import Node
        from sensor_msgs.msg import CameraInfo, Image
    except ImportError:
        sys.exit("No rclpy: on the RDK run `source /opt/tros/humble/setup.bash` first")

    # --check では sender が無いので、同じ設定の送信器から角度だけもらう
    angles = (sender or ObstacleSender(None, args.fov, args.min_range, args.max_range,
                                       args.yaw_offset)).sector_angles_deg()

    class Bridge(Node):
        def __init__(self):
            super().__init__("stereo_obstacle_bridge")
            self.k = None
            self.n = 0
            self.smooth = SectorSmoother(args.smooth)
            self.create_subscription(CameraInfo, args.info_topic, self.on_info, 10)
            self.create_subscription(Image, args.depth_topic, self.on_depth, 2)
            self.get_logger().info(f"waiting for {args.depth_topic} / {args.info_topic}")

        def on_info(self, msg):
            if self.k is None:
                k = list(msg.k)                           # [fx 0 cx; 0 fy cy; 0 0 1]
                # GS130W + 1920x1080 設定では camera_info の cx, cy, fx がおかしい → 手動で上書き可
                fx, fy, cx, cy = (v if v is not None else k[i] for v, i in
                                  ((args.fx, 0), (args.fy, 4), (args.cx, 2), (args.cy, 5)))
                self.k = (fx, fy, cx, cy)
                self.get_logger().info(f"camera_info K fx={k[0]:.1f} fy={k[4]:.1f} cx={k[2]:.1f} cy={k[5]:.1f}"
                                       f" {msg.width}x{msg.height} -> using fx={fx:.1f} fy={fy:.1f} cx={cx:.1f}"
                                       f" cy={cy:.1f}, depth_scale={args.depth_scale}, inv_offset={args.inv_offset}")

        def on_depth(self, msg):
            if self.k is None:
                return
            if msg.encoding in ("16UC1", "mono16"):       # mm（hobot_stereonet は mono16）
                d = np.frombuffer(msg.data, np.uint16).reshape(msg.height, msg.width) * 0.001
            elif msg.encoding == "32FC1":                 # m
                d = np.frombuffer(msg.data, np.float32).reshape(msg.height, msg.width)
            else:
                self.get_logger().error(f"unsupported encoding {msg.encoding}")
                return
            d = correct_depth(d, args.depth_scale, args.inv_offset)
            fx, fy, cx, cy = self.k
            dist = depth_to_sectors(d, fx, fy, cx, cy, angles, args.cam_height,
                                    min_obstacle_h=args.min_obstacle_h, max_obstacle_h=args.max_obstacle_h,
                                    min_m=args.min_range, max_m=args.max_range, stride=args.stride)
            dist = self.smooth(dist)
            self.n += 1
            if sender is None:                            # --check: 送らずに表示だけ
                if self.n % 5 == 0:
                    print(check_line(dist, angles, d, cx, cy), flush=True)
                return
            sender.send(dist)
            if self.n % 20 == 0:
                hits = [x for x in dist if x is not None]
                self.get_logger().info(f"sent {self.n}, nearest {min(hits):.2f} m" if hits
                                       else f"sent {self.n}, clear")

    rclpy.init()
    rclpy.spin(Bridge())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", choices=["sim", "ros2"], default="sim")
    p.add_argument("--connect", default="tcp:127.0.0.1:5762", help="MAVLink 接続先")
    p.add_argument("--obstacles", default="obstacles_course.json", help="[sim] 仮想障害物")
    p.add_argument("--fov", type=float, default=90.0, help="水平視野角 (deg)")
    p.add_argument("--yaw-offset", type=float, default=0.0, help="カメラの取付方位 (deg, 右回り)")
    p.add_argument("--min-range", type=float, default=0.3)
    p.add_argument("--max-range", type=float, default=8.0, help="ステレオで信頼できる最大距離 (m)")
    p.add_argument("--noise", type=float, default=0.02, help="[sim] 距離に比例するノイズ (割合)")
    p.add_argument("--rate", type=float, default=10.0, help="[sim] 送信レート (Hz)")
    p.add_argument("--depth-topic", default="/StereoNetNode/stereonet_depth")
    p.add_argument("--info-topic", default="/StereoNetNode/stereonet_depth/camera_info")
    p.add_argument("--cam-height", type=float, default=0.069, help="[ros2] レンズ中心の地上高 (m)")
    p.add_argument("--min-obstacle-h", type=float, default=0.05, help="[ros2] これより低い物は床扱い (m)")
    p.add_argument("--max-obstacle-h", type=float, default=1.0, help="[ros2] これより高い物は無視 (m)")
    p.add_argument("--fx", type=float, help="[ros2] camera_info の fx を上書き")
    p.add_argument("--fy", type=float, help="[ros2] camera_info の fy を上書き")
    p.add_argument("--cx", type=float, help="[ros2] camera_info の cx を上書き")
    p.add_argument("--cy", type=float, help="[ros2] camera_info の cy を上書き")
    p.add_argument("--depth-scale", type=float, default=1.0, help="[ros2] 深度の補正倍率（calibrate_depth.py で決める）")
    p.add_argument("--inv-offset", type=float, default=0.0,
                   help="[ros2] 視差オフセット補正 1/Z = 1/(scale*raw) + offset [1/m]（calibrate_depth.py で決める）")
    p.add_argument("--check", action="store_true", help="[ros2] MAVLink に送らず、検出結果を表示するだけ")
    p.add_argument("--smooth", type=int, default=3, help="[ros2] 区間ごとに直近 n フレームの中央値")
    p.add_argument("--stride", type=int, default=2, help="[ros2] 画素の間引き（速度用、2 = 1/4 の画素）")
    p.add_argument("--calib", help="[ros2] 校正ファイル (gs130w_calib.json)。コマンドラインの指定が優先")
    args = p.parse_args()
    if args.calib:
        # 校正ファイルの値を既定値として使う（コマンドラインで明示した値はそのまま）
        with open(args.calib) as f:
            cal = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
        given = {a.split("=")[0].lstrip("-").replace("-", "_") for a in sys.argv[1:] if a.startswith("--")}
        for k, v in cal.items():
            if k not in given:
                setattr(args, k, v)

    if args.check:
        if args.source != "ros2":
            sys.exit("--check works only with --source ros2")
        return run_ros2(args, None)

    master = mavutil.mavlink_connection(args.connect, source_system=1,
                                        source_component=mavutil.mavlink.MAV_COMP_ID_OBSTACLE_AVOIDANCE)
    # udpout（RDK の mavlink-router 14551-14553 など）は、こちらから送るまで何も届かない。
    # 1 回だと取りこぼすことがあるので、届くまで 1 秒ごとに送り直す（最大 30 秒）
    end = time.time() + 30
    while master.target_system == 0 and time.time() < end:
        if args.connect.startswith("udpout"):
            send_heartbeat(master)
        master.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        hb = master.messages.get("HEARTBEAT")
        if hb is not None and hb.get_srcSystem() != 0:
            master.target_system = hb.get_srcSystem()
    if master.target_system == 0:
        sys.exit(f"No HEARTBEAT from {args.connect} (is the autopilot running?)")
    print(f"connected to autopilot (sys {master.target_system})", flush=True)
    sender = ObstacleSender(master, args.fov, args.min_range, args.max_range, args.yaw_offset)
    if args.source == "sim":
        run_sim(args, master, sender)
    else:
        run_ros2(args, sender)


if __name__ == "__main__":
    main()
