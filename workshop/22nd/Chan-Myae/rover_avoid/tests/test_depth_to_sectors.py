"""depth_to_sectors のオフラインテスト（ROS 2 なしで実行可）: python3 tests/test_depth_to_sectors.py"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stereo_obstacle_bridge import SECTORS, depth_to_sectors  # noqa: E402

W, H, F = 640, 480, 400.0            # 視野 約 77°
CX, CY, CAM_H = W / 2, H / 2, 0.25
FOV = 90.0
INC = FOV / SECTORS
ANGLES = [-FOV / 2 + (j + 0.5) * INC for j in range(SECTORS)]


def render(box=None):
    """水平・前向きカメラから見た 床 (+ 箱) の深度画像 [m] を作る。箱 = (前方 z, 左端 x, 右端 x, 高さ)"""
    v, u = np.mgrid[0:H, 0:W].astype(np.float32)
    depth = np.full((H, W), np.inf, np.float32)
    below = v > CY + 0.5                                  # 地平線より下 → 床
    depth[below] = CAM_H * F / (v[below] - CY)
    if box:
        z, x0, x1, top = box
        x = (u - CX) * z / F
        h = CAM_H - (v - CY) * z / F
        hit = (x >= x0) & (x <= x1) & (h >= 0) & (h <= top) & (z < depth)
        depth[hit] = z
    depth[~np.isfinite(depth)] = 0                       # ステレオの無効値
    return depth


def sector_of(angle):
    return int((angle + FOV / 2) // INC)


def test_floor_only_is_clear():
    d = depth_to_sectors(render(), F, F, CX, CY, ANGLES, CAM_H)
    assert all(x is None for x in d), [x for x in d if x is not None][:5]


def test_box_detected_at_right_place():
    d = depth_to_sectors(render((3.0, 0.2, 0.8, 0.8)), F, F, CX, CY, ANGLES, CAM_H)
    hit = [j for j, x in enumerate(d) if x is not None]
    lo, hi = sector_of(math.degrees(math.atan2(0.2, 3))), sector_of(math.degrees(math.atan2(0.8, 3)))
    assert hit, "箱が検出されない"
    assert min(hit) >= lo - 1 and max(hit) <= hi + 1, (hit, lo, hi)
    for j in hit:                                         # 水平距離 ≈ z / cos(角度)
        expect = 3.0 / math.cos(math.radians(ANGLES[j]))
        assert abs(d[j] - expect) < 0.1, (j, d[j], expect)


def test_low_curb_ignored_and_far_box_out_of_range():
    d = depth_to_sectors(render((2.0, -0.5, 0.5, 0.05)), F, F, CX, CY, ANGLES, CAM_H)
    assert all(x is None for x in d), "5 cm の段差は障害物にしない"
    d = depth_to_sectors(render((12.0, -0.5, 0.5, 0.8)), F, F, CX, CY, ANGLES, CAM_H)
    assert all(x is None for x in d), "max_range 8 m より遠い"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
