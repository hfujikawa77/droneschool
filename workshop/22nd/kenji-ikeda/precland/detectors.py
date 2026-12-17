"""着陸目標の検出器。

検出器は「今の機体の状態」を受け取り、カメラから見た目標の向きを返す。
返り値は Detection(angle_x, angle_y, distance) か None(見えない)。

  angle_x: 画像の右方向の角度 [rad](機体の右 = 正)
  angle_y: 画像の下方向の角度 [rad](機体の後ろ = 正)
  distance: 目標までの距離 [m](不明なら 0)

ArduPilot 側 (AC_PrecLand_MAVLink.cpp) はこれを
  body FRD ベクトル = (-tan(angle_y), tan(angle_x), 1)
として受け取る。カメラは真下向き・画像の上 = 機体の前、が前提。

FakeDetector は SITL 用。機体位置と目標の緯度経度から「カメラに写るはずの向き」を
計算し、画角・ノイズ・取りこぼしを付けて返す。実機ではここを AprilTag 検出に差し替える。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class VehicleState:
    lat: float          # deg
    lon: float          # deg
    alt_rel: float      # 地面(ホーム)からの高さ [m]
    roll: float         # rad
    pitch: float        # rad
    yaw: float          # rad


@dataclass
class Detection:
    angle_x: float
    angle_y: float
    distance: float


def ned_offset_m(lat1, lon1, lat2, lon2):
    """点1から点2への北・東の距離 [m](近距離近似)。"""
    r = 6378137.0
    dn = math.radians(lat2 - lat1) * r
    de = math.radians(lon2 - lon1) * r * math.cos(math.radians(lat1))
    return dn, de


def ned_to_body(vn, ve, vd, roll, pitch, yaw):
    """NED ベクトルを機体座標 (前・右・下) へ回す。"""
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    # R(body->NED) の転置を掛ける
    f = cp * cy * vn + cp * sy * ve - sp * vd
    r = (sr * sp * cy - cr * sy) * vn + (sr * sp * sy + cr * cy) * ve + sr * cp * vd
    d = (cr * sp * cy + sr * sy) * vn + (cr * sp * sy - sr * cy) * ve + cr * cp * vd
    return f, r, d


class FakeDetector:
    def __init__(self, target_lat, target_lon, hfov_deg=70.0, vfov_deg=55.0,
                 noise_deg=0.5, dropout=0.0, max_range_m=30.0, seed=None,
                 blind_alt=None, never_visible=False):
        self.target_lat = target_lat
        self.target_lon = target_lon
        self.blind_alt = blind_alt          # (下限m, 上限m): この高さの間は見えない(影・反射の模擬)
        self.never_visible = never_visible  # 目印が隠れている/無い
        self.half_h = math.radians(hfov_deg) / 2
        self.half_v = math.radians(vfov_deg) / 2
        self.noise = math.radians(noise_deg)
        self.dropout = dropout
        self.max_range = max_range_m
        self.rng = random.Random(seed)

    def detect(self, s: VehicleState) -> Detection | None:
        if self.never_visible:
            return None
        if self.blind_alt and self.blind_alt[0] <= s.alt_rel <= self.blind_alt[1]:
            return None
        dn, de = ned_offset_m(s.lat, s.lon, self.target_lat, self.target_lon)
        dd = max(s.alt_rel, 0.05)  # 目標は地面の高さ
        f, r, d = ned_to_body(dn, de, dd, s.roll, s.pitch, s.yaw)
        if d <= 0:
            return None  # カメラの後ろ側
        ax = math.atan2(r, d)
        ay = math.atan2(-f, d)
        if abs(ax) > self.half_h or abs(ay) > self.half_v:
            return None  # 画角の外
        dist = math.sqrt(f * f + r * r + d * d)
        if dist > self.max_range:
            return None  # 遠すぎて目印が読めない
        if self.rng.random() < self.dropout:
            return None  # 取りこぼし
        ax += self.rng.gauss(0, self.noise)
        ay += self.rng.gauss(0, self.noise)
        return Detection(ax, ay, dist)


class FakeZoneChecker:
    """着陸地点の上に物・人がいないかの判定(SITL用)。

    blocked = [(開始s, 終了s), ...] 見張り開始からの機体時間で「ふさがっている」区間。
    実機ではカメラ映像で着陸パッドの周りに物体が無いかを見る処理に差し替える。
    """

    def __init__(self, blocked=()):
        self.blocked = list(blocked)

    def is_clear(self, t_s: float, s: VehicleState) -> bool:
        return not any(a <= t_s < b for a, b in self.blocked)
