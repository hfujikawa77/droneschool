#!/usr/bin/env python3
"""Depth calibration for the GS130W stereo camera (run on the RDK through ./calibrate.sh)

Record the empty scene, then place a box straight ahead at several tape-measured distances.
Prints the correction options for stereo_obstacle_bridge.py and saves calib_samples.json.

Offline test: python3 calibrate_depth.py --npz boxes1.npz --distances 50
"""
import argparse
import os
import sys
import time

import numpy as np

# RDK: Control Center の venv の pymavlink へのリンク（pylib/）を、PYTHONPATH を壊さずに追加
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib"))
from stereo_obstacle_bridge import correct_depth

WIN_COLS = (200, 440)   # 画像中央（640 幅）
WIN_ROWS = (60, 150)
EXPECT_FX = 420         # 箱の幅チェック用のおおよその焦点距離 (px)。2 回の測定で 290〜460    # 背景なし（オフライン）のときだけ使う。床を避ける


def target_raw(depth_raw_m, background=None):
    """箱の生の深度（中央値）と幅 (px)

    background（箱なしの深度）があれば、それより 15% 以上近い画素を箱とみなす（床に強い）。
    """
    if background is not None:
        win = depth_raw_m[:, WIN_COLS[0]:WIN_COLS[1]]
        bg = background[:, WIN_COLS[0]:WIN_COLS[1]]
        mask = (win > 0) & ((bg <= 0) | (win < bg * 0.85))
    else:
        win = depth_raw_m[WIN_ROWS[0]:WIN_ROWS[1], WIN_COLS[0]:WIN_COLS[1]]
        v = win[win > 0]
        near = np.percentile(v, 3)
        mask = (win > 0) & (win < near * 1.15)
    if mask.sum() < 50:
        return float("nan"), 0
    # 中央に一番近い「列の連続した塊」だけを箱とみなす（手・足・椅子を除外）
    colmask = mask.sum(axis=0) >= 5
    runs, start = [], None
    for c, on in enumerate(list(colmask) + [False]):
        if on and start is None:
            start = c
        elif not on and start is not None:
            runs.append((start, c - 1))
            start = None
    if not runs:
        return float("nan"), 0
    centre = win.shape[1] / 2
    a, b = min(runs, key=lambda r: 0 if r[0] <= centre <= r[1] else min(abs(r[0] - centre), abs(r[1] - centre)))
    vals = win[:, a:b + 1][mask[:, a:b + 1]]
    if vals.size < 50:
        return float("nan"), 0
    return float(np.median(vals)), int(b - a + 1)


def fit(raws, trues):
    """1/Z = (1/scale) * (1/raw) + offset を最小二乗で解く"""
    x = 1 / np.asarray(raws)
    y = 1 / np.asarray(trues)
    if len(raws) == 1:
        return 1 / (y[0] / x[0]), 0.0
    a, b = np.polyfit(x, y, 1)
    return 1 / a, b


def floor_fit(depth_m, cam_height, cols=(440, 620), rows=(200, 350)):
    """補正済み深度の床から fy, cy を推定: 1/Z = (v - cy) / (H * fy)"""
    v = np.arange(*rows)
    z = depth_m[rows[0]:rows[1], cols[0]:cols[1]]
    zz = np.array([np.median(r[r > 0]) if (r > 0).any() else np.nan for r in z])
    ok = np.isfinite(zz)
    p, q = np.polyfit(v[ok], 1 / zz[ok], 1)
    return 1 / (cam_height * p), -q / p


def grab_live(n=5):
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image

    class G(Node):
        def __init__(self):
            super().__init__("calibrate_depth")
            self.frames = []
            self.create_subscription(Image, "/StereoNetNode/stereonet_depth", self.cb, qos_profile_sensor_data)

        def cb(self, m):
            self.frames.append(np.frombuffer(m.data, np.uint16).reshape(m.height, m.width) * 0.001)

    g = G()
    end = time.time() + 10
    while len(g.frames) < n and time.time() < end:
        rclpy.spin_once(g, timeout_sec=0.5)
    g.destroy_node()
    if not g.frames:
        sys.exit("No depth images. Is the camera running (./stereo.sh start) and the Video Stream stopped?")
    return np.median(np.stack(g.frames), axis=0)


def save_samples(samples, args):
    """あとで解析できるように保存（calib_samples.json）"""
    import json
    out = {"box_width_cm": args.box_width_cm, "cam_height": args.cam_height,
           "samples": [{"true_m": t, "raw_m": r, "width_px": w} for t, r, w, _ in samples]}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "calib_samples.json"), "w") as f:
        json.dump(out, f, indent=1)
    np.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "calib_last_frame.npy"), samples[-1][3])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--box-width-cm", type=float, help="width (cm) of the box face pointing at the camera")
    p.add_argument("--cam-height", type=float, default=0.069)
    p.add_argument("--npz", help="offline: file saved by grab_pair.py")
    p.add_argument("--distances", type=float, nargs="*", help="offline: tape distance (cm) for the npz")
    args = p.parse_args()

    samples = []                                  # (true_m, raw_m, width_px, frame)
    if args.npz:
        z = np.load(args.npz, allow_pickle=True)
        frame = np.median(z["depth"].astype(float) / 1000, axis=0)
        raw, w = target_raw(frame)
        samples.append((args.distances[0] / 100, raw, w, frame))
    else:
        try:
            import rclpy
        except ImportError:
            sys.exit("ROS is not loaded. Run ./calibrate.sh instead\n"
                     "(or first: source /opt/tros/humble/setup.bash)")
        rclpy.init()
        input("Step 1: REMOVE the box (nothing in front of the camera), then press Enter > ")
        background = grab_live(10)
        print("   Empty scene recorded.\n")
        print("Step 2: put the box straight in front of the camera, type its distance in cm, press Enter.\n"
              "        Type  undo  to delete the last point. Press Enter on an empty line when finished.")
        while True:
            s = input(f"\nPoint {len(samples) + 1} - distance in cm > ").strip()
            if not s:
                break
            if s.lower() == "undo":
                if samples:
                    t, r, _, _ = samples.pop()
                    print(f"   Deleted point {len(samples) + 1} ({t * 100:.0f} cm)")
                    save_samples(samples, args) if samples else None
                else:
                    print("   Nothing to delete")
                continue
            try:
                cm = float(s)
            except ValueError:
                print("   Please type a number, for example 50")
                continue
            if cm < 30:
                print("   Too close: under 30 cm the stereo camera cannot measure. Use 30-200 cm.")
                continue
            for k in (3, 2, 1):
                print(f"   Hands away from the camera... {k}", end="\r", flush=True)
                time.sleep(1)
            print(" " * 40, end="\r")
            frame = grab_live()
            raw, w = target_raw(frame, background)
            expect = EXPECT_FX * (args.box_width_cm or 8) / 100 / (cm / 100)
            if np.isfinite(raw) and not (0.5 * expect <= w <= 2.0 * expect):
                print(f"   Something else is in the picture (found {w} px wide, the box should be about "
                      f"{expect:.0f} px).\n   Step out of view (hands, feet, chair) and type the distance again.")
                continue
            if not np.isfinite(raw):
                print("   Box not found (looks the same as the empty scene). Move it and try again.")
                continue
            samples.append((cm / 100, raw, w, frame))
            print(f"   Saved point {len(samples)}: tape {cm:.0f} cm -> camera raw {raw * 100:.1f} cm, box width {w} px")
            save_samples(samples, args)
    if not samples:
        sys.exit("No points recorded")

    trues = [s[0] for s in samples]
    raws = [s[1] for s in samples]
    scale, off = fit(raws, trues)
    print(f"\nCorrection: 1/Z = 1/({scale:.3f} * raw) + {off:.3f}")
    for t, r, w, _ in samples:
        z = float(correct_depth(np.array([r]), scale, off)[0])
        print(f"   tape {t * 100:6.1f} cm   raw {r * 100:6.1f} cm   corrected {z * 100:6.1f} cm   error {(z - t) * 100:+5.1f} cm")

    fx = None
    if args.box_width_cm:
        fxs = [w * t / (args.box_width_cm / 100) for t, _, w, _ in samples if w > 0]
        fx = float(np.median(fxs))
        print(f"From box width: fx = {fx:.0f} px (horizontal view about {2 * np.degrees(np.arctan(320 / fx)):.0f} deg)")
    fy, cy = floor_fit(correct_depth(samples[-1][3], scale, off), args.cam_height)
    print(f"From the floor: fy = {fy:.0f} px, cy = {cy:.0f} (assumes the camera is level)")

    fx = fx or fy
    print("\nBridge options (copy these):")
    print(f"  --depth-scale {scale:.3f} --inv-offset {off:.3f} --fx {fx:.0f} --fy {fy:.0f} --cx 320 --cy {cy:.0f}")
    if len(samples) < 3:
        print("Note: few points, so this is provisional. Measure 4 or more distances between 30 and 200 cm.")


if __name__ == "__main__":
    main()
