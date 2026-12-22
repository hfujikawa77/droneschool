#!/usr/bin/env python3
"""rover_avoid.parm を MAVLink で機体に書き込み、読み返して確認する。
Write rover_avoid.parm to the vehicle over MAVLink and verify by reading back.

PRX1_TYPE と OA_TYPE は再起動後に有効（RDK Control Center なら Vehicle ページで Restart）。

  python3 set_avoid_params.py                                   # PC SITL (tcp:127.0.0.1:5762)
  python3 set_avoid_params.py --connect udpout:192.168.1.59:14553   # RDK の router 経由
"""
import argparse
import os
import sys
import time

# RDK: Control Center の venv の pymavlink へのリンク（pylib/）を、PYTHONPATH を壊さずに追加
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib"))
from pymavlink import mavutil

HERE = os.path.dirname(os.path.abspath(__file__))


def read_parm(path):
    out = []
    for line in open(path):
        line = line.split("#", 1)[0].strip()
        if line:
            name, value = line.replace(",", " ").split()[:2]
            out.append((name, float(value)))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--connect", default="tcp:127.0.0.1:5762")
    p.add_argument("--file", default=os.path.join(HERE, "rover_avoid.parm"))
    args = p.parse_args()
    m = mavutil.mavlink_connection(args.connect, source_system=1, source_component=90)
    if args.connect.startswith("udpout"):
        m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
    m.wait_heartbeat(timeout=15)
    if m.target_system == 0:
        sys.exit("HEARTBEAT が来ません")
    vt = m.messages["HEARTBEAT"].type
    if vt not in (mavutil.mavlink.MAV_TYPE_GROUND_ROVER, mavutil.mavlink.MAV_TYPE_SURFACE_BOAT):
        sys.exit(f"Rover ではありません（MAV_TYPE {vt}）。Rover に切り替えてから実行してください")
    failed = []
    for name, value in read_parm(args.file):
        for _ in range(3):
            m.mav.param_set_send(m.target_system, m.target_component, name.encode(), value,
                                 mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
            end = time.time() + 2
            got = None
            while time.time() < end:
                r = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
                if r is not None and r.param_id == name:
                    got = r.param_value
                    break
            if got is not None and abs(got - value) < 1e-3:
                print(f"  {name:16s} = {value:g}")
                break
        else:
            failed.append(name)
            print(f"  {name:16s} 失敗 (読み返し {got})")
    if failed:
        sys.exit(f"書き込み失敗: {failed}")
    print("完了。PRX1_TYPE / OA_TYPE を有効にするため、オートパイロットを再起動してください。")


if __name__ == "__main__":
    main()
