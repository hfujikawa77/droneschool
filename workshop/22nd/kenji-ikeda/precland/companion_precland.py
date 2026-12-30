"""コンパニオン(ラズパイ役)側: 検出結果を LANDING_TARGET として FC へ送り続ける。

FC 側の設定: PLND_ENABLED=1, PLND_TYPE=1 (MAVLink)。
実機でもこのファイルはそのまま使い、検出器だけ差し替える想定。

使い方(SITL):
  python3 companion_precland.py --conn tcp:127.0.0.1:5762 \
      --target-lat -35.3632 --target-lon 149.1652
"""
from __future__ import annotations

import argparse
import time

from pymavlink import mavutil

from detectors import FakeDetector, VehicleState


def run(conn: str, detector, rate_hz: float = 10.0, duration_s: float | None = None,
        verbose: bool = False):
    m = mavutil.mavlink_connection(conn, source_system=1, source_component=mavutil.mavlink.MAV_COMP_ID_ONBOARD_COMPUTER)
    m.wait_heartbeat(timeout=30)
    # 必要なメッセージを 20Hz で流してもらう
    for msg_id in (mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE,
                   mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT):
        m.mav.command_long_send(m.target_system, m.target_component,
                                mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                                msg_id, 50000, 0, 0, 0, 0, 0)

    att = pos = None
    period = 1.0 / rate_hz
    next_send = time.monotonic()
    t0 = time.monotonic()
    sent = seen = 0
    while duration_s is None or time.monotonic() - t0 < duration_s:
        msg = m.recv_match(type=["ATTITUDE", "GLOBAL_POSITION_INT"], blocking=True, timeout=0.05)
        if msg is not None:
            if msg.get_type() == "ATTITUDE":
                att = msg
            else:
                pos = msg
        now = time.monotonic()
        if now < next_send or att is None or pos is None:
            continue
        next_send = now + period
        state = VehicleState(lat=pos.lat / 1e7, lon=pos.lon / 1e7, alt_rel=pos.relative_alt / 1000.0,
                             roll=att.roll, pitch=att.pitch, yaw=att.yaw)
        det = detector.detect(state)
        sent += 1
        if det is None:
            continue  # 見えないときは送らない(FC は 2 秒で目標を見失ったと判断)
        seen += 1
        m.mav.landing_target_send(
            int(time.time() * 1e6) & 0xFFFFFFFFFFFFFFFF,  # time_usec
            0,                                            # target_num
            mavutil.mavlink.MAV_FRAME_BODY_FRD,
            det.angle_x, det.angle_y, det.distance,
            0.0, 0.0,                                     # size_x, size_y
        )
        if verbose and seen % int(rate_hz) == 0:
            print(f"[companion] alt={state.alt_rel:5.1f}m ax={det.angle_x:+.3f} ay={det.angle_y:+.3f} "
                  f"d={det.distance:5.1f}m 検出率={seen}/{sent}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--conn", default="tcp:127.0.0.1:5762")
    p.add_argument("--target-lat", type=float, required=True)
    p.add_argument("--target-lon", type=float, required=True)
    p.add_argument("--rate", type=float, default=10.0)
    p.add_argument("--noise-deg", type=float, default=0.5)
    p.add_argument("--dropout", type=float, default=0.0)
    p.add_argument("--hfov", type=float, default=70.0)
    p.add_argument("--vfov", type=float, default=55.0)
    p.add_argument("--duration", type=float, default=None)
    p.add_argument("--blind-alt", type=float, nargs=2, default=None)
    p.add_argument("--never-visible", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    det = FakeDetector(a.target_lat, a.target_lon, a.hfov, a.vfov, a.noise_deg, a.dropout,
                       blind_alt=a.blind_alt, never_visible=a.never_visible)
    run(a.conn, det, a.rate, a.duration, a.verbose)


if __name__ == "__main__":
    main()
