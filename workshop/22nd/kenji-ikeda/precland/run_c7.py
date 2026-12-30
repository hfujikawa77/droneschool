"""C7 の比較試験: FC 単体の精密着陸 vs 見張り役(supervisor.py)つき。

結果の分類(機体がどこに降りたか):
  目標上   = 目標から 0.5m 以内
  退避地点 = 退避地点から 1.5m 以内
  その他   = 上のどちらでもない所に降りた(=ポートでは事故)
  空中     = 制限時間内に降りなかった

使い方:
  export PATH=~/Desktop/projects/drone-app-flight-challenge/venv/bin:$PATH
  python3 run_c7.py                       # 全ケース
  python3 run_c7.py --case sup_bad_mix    # 1ケース
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time

from pymavlink import mavutil

from run_sitl_demo import BIN, DEFAULTS, HOME, RANGEFINDER, dist_m, offset_latlon, wait_msg

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET_OFF = (3.0, -3.0)     # 目標 = ホームから北3m・西3m
ALTERNATE_OFF = (-10.0, 10.0)  # 退避地点 = ホームから南10m・東10m

BAD = dict(wind=3.0, dropout=0.5, noise=1.5)
CASES = {
    # name: (見張り役, STRICT, 条件)
    "fc_bad_mix_s1":    (False, 1, dict(BAD)),
    "fc_bad_mix_s2":    (False, 2, dict(BAD)),
    "fc_blind_mid_s1":  (False, 1, dict(blind=(3.0, 6.0))),
    "fc_never_s1":      (False, 1, dict(never=True)),
    "sup_nominal":      (True, 1, dict()),
    "sup_bad_mix":      (True, 1, dict(BAD)),
    "sup_blind_mid":    (True, 1, dict(blind=(3.0, 6.0))),
    "sup_never":        (True, 1, dict(never=True)),
    "sup_zone_short":   (True, 1, dict(zone=[(0, 10)])),
    "sup_zone_long":    (True, 1, dict(zone=[(0, 1000)])),
    "sup_zone_descent": (True, 1, dict(zone=[(12, 25)])),
    # 人の割り込み: pilot=(きっかけ, 値, 切り替えるモード)。alt=この高さを下回ったら / t=見張り開始から何秒後
    "sup_pilot_descent": (True, 2, dict(pilot=("alt", 6.0, "LOITER"))),
    "sup_pilot_acquire": (True, 2, dict(never=True, pilot=("t", 8.0, "LOITER"))),
    "sup_pilot_divert":  (True, 2, dict(never=True, pilot=("t", 63.0, "LOITER"))),
    "fc_never_s2":      (False, 2, dict(never=True)),
    "sup_bad_mix_s2":   (True, 2, dict(BAD)),
    "sup_never_s2":     (True, 2, dict(never=True)),
}


def detector_args(c):
    a = ["--noise-deg", str(c.get("noise", 0.5)), "--dropout", str(c.get("dropout", 0.0))]
    if c.get("blind"):
        a += ["--blind-alt", *map(str, c["blind"])]
    if c.get("never"):
        a += ["--never-visible"]
    return a


def run_case(name, sup, strict, c, speedup, log_dir, air_limit_s):
    params = dict(RANGEFINDER)
    wind = c.get("wind", 0.0)
    params.update({"PLND_ENABLED": 1, "PLND_TYPE": 1, "PLND_STRICT": strict,
                   "SIM_WIND_SPD": wind, "SIM_WIND_DIR": 90, "SIM_WIND_TURB": 1 if wind else 0})
    pfile = os.path.join(log_dir, f"{name}.parm")
    with open(pfile, "w") as f:
        f.writelines(f"{k} {v}\n" for k, v in params.items())
    sitl = subprocess.Popen(
        [BIN, "--model", "quad", "--speedup", str(speedup), "-w",
         "--defaults", f"{DEFAULTS},{pfile}", "--home", ",".join(map(str, HOME))],
        cwd=log_dir, stdout=open(os.path.join(log_dir, f"{name}_sitl.txt"), "w"), stderr=subprocess.STDOUT)
    comp = None
    comp_out = os.path.join(log_dir, f"{name}_companion.txt")
    try:
        time.sleep(1.5)
        m = mavutil.mavlink_connection("tcp:127.0.0.1:5760", retries=30)
        m.wait_heartbeat(timeout=30)
        m.mav.command_long_send(m.target_system, m.target_component,
                                mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                                mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 200000, 0, 0, 0, 0, 0)
        home = wait_msg(m, "GLOBAL_POSITION_INT", lambda x: x.lat != 0, 60)
        hlat, hlon = home.lat / 1e7, home.lon / 1e7
        tlat, tlon = offset_latlon(hlat, hlon, *TARGET_OFF)
        alat, alon = offset_latlon(hlat, hlon, *ALTERNATE_OFF)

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
        wait_msg(m, "GLOBAL_POSITION_INT", lambda x: x.relative_alt > 9500, 90)

        common = ["--conn", "tcp:127.0.0.1:5762", "--target-lat", str(tlat), "--target-lon", str(tlon),
                  *detector_args(c)]
        if sup:
            cmd = [sys.executable, os.path.join(HERE, "supervisor.py"), *common,
                   "--alt-lat", str(alat), "--alt-lon", str(alon), "--max-s", str(air_limit_s)]
            for z in c.get("zone", []):
                cmd += ["--zone-blocked", *map(str, z)]
        else:
            cmd = [sys.executable, os.path.join(HERE, "companion_precland.py"), *common,
                   "--rate", str(10 * speedup)]
        comp = subprocess.Popen(cmd, stdout=open(comp_out, "w"), stderr=subprocess.STDOUT)
        if not sup:
            time.sleep(3 / speedup)
            m.set_mode("LAND")

        texts = []
        end = time.time() + air_limit_s / speedup + 30
        landed = False
        pilot = c.get("pilot")
        t_start = time.time()
        pilot_t = None          # 人が割り込んだ時刻
        pilot_done = False      # 人が最後に LAND を入れたか
        violations = []         # 割り込み後に、人が選んだモード以外になった記録
        HOLD_S = 20.0           # 人のモードが保たれるかを見る時間(機体時間)
        while time.time() < end:
            msg = m.recv_match(type=["HEARTBEAT", "STATUSTEXT", "GLOBAL_POSITION_INT"], blocking=True, timeout=1)
            if msg is None:
                continue
            typ = msg.get_type()
            if typ == "STATUSTEXT":
                texts.append(msg.text)
            elif typ == "GLOBAL_POSITION_INT":
                if pilot and pilot_t is None:
                    hit = (msg.relative_alt / 1000.0 < pilot[1] if pilot[0] == "alt"
                           else (time.time() - t_start) * speedup >= pilot[1])
                    if hit:
                        m.set_mode(pilot[2])
                        pilot_t = time.time()
            elif msg.get_srcComponent() == 1:
                if not (msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED):
                    landed = True
                    break
                if pilot_t is not None and not pilot_done:
                    el = (time.time() - pilot_t) * speedup
                    mode = mavutil.mode_string_v10(msg)
                    if el > 1.0 and mode != pilot[2]:
                        violations.append(f"{el:.0f}s後に{mode}")
                    if el > HOLD_S:
                        m.set_mode("LAND")   # 人が自分で降ろす
                        pilot_done = True
        if pilot:
            texts.append("PILOT " + ("割り込みなし" if pilot_t is None else
                                     ("モード保持OK" if not violations else "上書きされた: " + ",".join(violations))))
        pos = wait_msg(m, "GLOBAL_POSITION_INT", timeout=10)
        plat, plon = pos.lat / 1e7, pos.lon / 1e7
        d_t, d_a = dist_m(tlat, tlon, plat, plon), dist_m(alat, alon, plat, plon)
        if not landed:
            outcome = "空中"
        elif d_t <= 0.5:
            outcome = "目標上"
        elif d_a <= 1.5:
            outcome = "退避地点"
        else:
            outcome = "その他"
        time.sleep(1)
        return outcome, d_t, d_a, texts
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
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--air-limit", type=float, default=150, help="空中に居てよい上限(機体時間の秒)")
    a = ap.parse_args()
    log_dir = tempfile.mkdtemp(prefix="precland_c7_")
    print(f"ログ: {log_dir}", flush=True)
    for name in a.case or CASES:
        sup, strict, c = CASES[name]
        for i in range(a.repeat):
            try:
                outcome, d_t, d_a, texts = run_case(f"{name}_{i}", sup, strict, c, a.speedup, log_dir, a.air_limit)
                extra = ""
                if sup:
                    with open(os.path.join(log_dir, f"{name}_{i}_companion.txt")) as f:
                        res = [l for l in f if l.startswith("RESULT ")]
                    if res:
                        r = json.loads(res[-1][7:])
                        extra = f"見張り={r['result']} 失敗回数={r['attempts']}"
                    extra += "".join(" 人の操作=" + t[6:] for t in texts if t.startswith("PILOT "))
                print(f"{name:18s} #{i} {outcome:4s} 目標から{d_t:5.2f}m 退避地点から{d_a:5.2f}m {extra}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"{name:18s} #{i} 試験失敗: {e}", flush=True)


if __name__ == "__main__":
    main()
