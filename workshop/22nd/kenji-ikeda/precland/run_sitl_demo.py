"""SITL で「コンパニオンからの LANDING_TARGET による精密着陸」を通す試験。

1回の試行:
  SITL 起動(初期化) → 10m 上昇 → 目標はホームから数m ずらした地点 → LAND
  → 着地点と目標の距離を測る

精密着陸なし(PLND_ENABLED=0)と比べて、効いているかを数字で見る。

使い方:
  export PATH=~/Desktop/projects/drone-app-flight-challenge/venv/bin:$PATH
  python3 run_sitl_demo.py                 # 既定の4ケース
  python3 run_sitl_demo.py --case plnd_on  # 1ケースだけ
"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
import tempfile
import time

from pymavlink import mavutil

HERE = os.path.dirname(os.path.abspath(__file__))
ARDUPILOT = os.path.expanduser(os.environ.get("ARDUPILOT_DIR", "~/GitHub/ardupilot-juku22"))
BIN = os.path.join(ARDUPILOT, "build/sitl/bin/arducopter")
DEFAULTS = os.path.join(ARDUPILOT, "Tools/autotest/default_params/copter.parm")
HOME = (-35.363261, 149.165230, 584.0, 353.0)

RANGEFINDER = {  # autotest の analog_rangefinder_parameters と同じ
    "RNGFND1_TYPE": 1, "RNGFND1_MIN": 0, "RNGFND1_MAX": 40.0,
    "RNGFND1_SCALING": 12.12, "RNGFND1_PIN": 0, "SIM_SONAR_SCALE": 12,
}

CASES = {
    # name: (精密着陸, 風速m/s, 取りこぼし率, ノイズdeg)
    "baseline_gps":   (False, 0.0, 0.0, 0.5),
    "plnd_on":        (True,  0.0, 0.0, 0.5),
    "plnd_wind5":     (True,  5.0, 0.0, 0.5),
    "plnd_dropout30": (True,  0.0, 0.3, 0.5),
    "plnd_dropout50": (True,  0.0, 0.5, 0.5),
    "plnd_noise1.5":  (True,  0.0, 0.0, 1.5),
    "plnd_noise3":    (True,  0.0, 0.0, 3.0),
    "plnd_bad_mix":   (True,  3.0, 0.5, 1.5),
}


def offset_latlon(lat, lon, dn, de):
    r = 6378137.0
    return (lat + math.degrees(dn / r),
            lon + math.degrees(de / (r * math.cos(math.radians(lat)))))


def dist_m(lat1, lon1, lat2, lon2):
    r = 6378137.0
    dn = math.radians(lat2 - lat1) * r
    de = math.radians(lon2 - lon1) * r * math.cos(math.radians(lat1))
    return math.hypot(dn, de)


def wait_msg(m, type_, cond=lambda x: True, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        msg = m.recv_match(type=type_, blocking=True, timeout=1)
        if msg is not None and cond(msg):
            return msg
    raise TimeoutError(type_)


def run_case(name, plnd, wind, dropout, noise, speedup, target_offset, log_dir):
    params = dict(RANGEFINDER)
    params.update({"PLND_ENABLED": 1 if plnd else 0, "PLND_TYPE": 1,
                   "SIM_WIND_SPD": wind, "SIM_WIND_DIR": 90, "SIM_WIND_TURB": 1 if wind else 0})
    pfile = os.path.join(log_dir, f"{name}.parm")
    with open(pfile, "w") as f:
        for k, v in params.items():
            f.write(f"{k} {v}\n")

    sitl = subprocess.Popen(
        [BIN, "--model", "quad", "--speedup", str(speedup), "-w",
         "--defaults", f"{DEFAULTS},{pfile}", "--home", ",".join(map(str, HOME))],
        cwd=log_dir, stdout=open(os.path.join(log_dir, f"{name}_sitl.txt"), "w"), stderr=subprocess.STDOUT)
    comp = None
    texts = []
    try:
        time.sleep(1.5)
        m = mavutil.mavlink_connection("tcp:127.0.0.1:5760", retries=30)
        m.wait_heartbeat(timeout=30)
        m.mav.command_long_send(m.target_system, m.target_component,
                                mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                                mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 200000, 0, 0, 0, 0, 0)

        home = wait_msg(m, "GLOBAL_POSITION_INT", lambda x: x.lat != 0, 60)
        tlat, tlon = offset_latlon(home.lat / 1e7, home.lon / 1e7, *target_offset)

        comp = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "companion_precland.py"),
             "--conn", "tcp:127.0.0.1:5762", "--target-lat", str(tlat), "--target-lon", str(tlon),
             "--rate", str(10 * speedup), "--dropout", str(dropout), "--noise-deg", str(noise)],
            stdout=open(os.path.join(log_dir, f"{name}_companion.txt"), "w"), stderr=subprocess.STDOUT)

        # GUIDED で arm できるまで待つ(EKF 準備待ち)
        m.set_mode("GUIDED")
        end = time.time() + 120
        while time.time() < end:
            m.mav.command_long_send(m.target_system, m.target_component,
                                    mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 0, 0, 0, 0, 0, 0)
            ack = m.recv_match(type="COMMAND_ACK", blocking=True, timeout=2)
            if ack and ack.command == mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM and ack.result == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("arm できなかった")

        m.mav.command_long_send(m.target_system, m.target_component,
                                mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 0, 10)
        wait_msg(m, "GLOBAL_POSITION_INT", lambda x: x.relative_alt > 9500, 60 / speedup + 30)
        time.sleep(3 / speedup)
        m.set_mode("LAND")

        # 着地して disarm されるまで STATUSTEXT を拾う
        end = time.time() + 120
        while time.time() < end:
            msg = m.recv_match(type=["HEARTBEAT", "STATUSTEXT"], blocking=True, timeout=1)
            if msg is None:
                continue
            if msg.get_type() == "STATUSTEXT":
                texts.append(msg.text)
            elif msg.get_srcComponent() == 1 and not (msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED):
                break
        else:
            raise RuntimeError("着地しなかった")
        pos = wait_msg(m, "GLOBAL_POSITION_INT", timeout=10)
        miss = dist_m(tlat, tlon, pos.lat / 1e7, pos.lon / 1e7)
        miss_home = dist_m(home.lat / 1e7, home.lon / 1e7, pos.lat / 1e7, pos.lon / 1e7)
        plnd_texts = [t for t in texts if "PrecLand" in t or "Plnd" in t]
        return miss, miss_home, plnd_texts
    finally:
        for p in (comp, sitl):
            if p is not None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", choices=list(CASES), action="append")
    ap.add_argument("--speedup", type=int, default=2)
    ap.add_argument("--offset", type=float, nargs=2, default=(3.0, -3.0), metavar=("N", "E"))
    a = ap.parse_args()
    log_dir = tempfile.mkdtemp(prefix="precland_")
    print(f"ログ: {log_dir}")
    print(f"目標 = ホームから北{a.offset[0]}m 東{a.offset[1]}m(ずれ {math.hypot(*a.offset):.2f}m)")
    for name in a.case or CASES:
        plnd, wind, dropout, noise = CASES[name]
        try:
            miss, miss_home, texts = run_case(name, plnd, wind, dropout, noise, a.speedup, a.offset, log_dir)
            print(f"{name:16s} 目標からの距離 {miss:5.2f}m (ホームから {miss_home:5.2f}m)  {texts}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{name:16s} 失敗: {e}", flush=True)


if __name__ == "__main__":
    main()
