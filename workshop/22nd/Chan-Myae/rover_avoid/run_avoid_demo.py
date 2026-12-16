#!/usr/bin/env python3
"""Rover 障害物回避デモ（SITL 自動テスト）/ Rover obstacle-avoidance demo (automated SITL test)

ardurover SITL を起動 → stereo_obstacle_bridge.py (--source sim) を起動 → 北へ 40 m の
ミッションを AUTO で走らせ、仮想障害物との最小距離を記録する。

  python3 run_avoid_demo.py --compare      # 回避なし vs 回避あり を両方走らせて比較図を作る
  python3 run_avoid_demo.py --run avoid    # 回避ありだけ

結果: runs/<run>/track.csv, runs/compare.png
"""
import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time

# RDK: Control Center の venv の pymavlink へのリンク（pylib/）を、PYTHONPATH を壊さずに追加
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib"))
from pymavlink import mavutil

HERE = os.path.dirname(os.path.abspath(__file__))
ARDUPILOT = os.path.expanduser("~/drone-japan/ardupilot")
HOME = "35.879129,140.339683,7,0"        # Drone Field Kawachi（教材と同じ）
GOAL_N = 40.0                            # 北へ 40 m
ROVER_HALF_WIDTH = 0.25                  # SITL rover の半幅 m（衝突判定用）

RUNS = {
    # 回避なし: 近接センサーのデータは届くが、経路回避も単純回避も使わない
    "baseline": {"OA_TYPE": 0, "AVOID_ENABLE": 0},
    "avoid": {},                          # rover_avoid.parm のまま
}


def goal_of(obstacles_path):
    """goal north/east [m] from the obstacles file ("goal": [n, e]); default 40 m north"""
    with open(obstacles_path) as f:
        g = json.load(f).get("goal", [GOAL_N, 0.0])
    return float(g[0]), float(g[1])


def clearance(n, e, obstacles):
    """機体中心から各障害物の表面までの距離 − 機体半幅（< 0 なら衝突）"""
    out = {}
    for ob in obstacles:
        if ob["type"] == "circle":
            d = math.hypot(n - ob["n"], e - ob["e"]) - ob["r"]
        else:
            dn = max(abs(n - ob["n"]) - ob["len_n"] / 2, 0)
            de = max(abs(e - ob["e"]) - ob["len_e"] / 2, 0)
            d = math.hypot(dn, de)
        out[ob["name"]] = d - ROVER_HALF_WIDTH
    return out


def upload_mission(master, lat, lon, goal_lat, goal_lon):
    items = [(lat, lon), (goal_lat, goal_lon)]   # 0 はホーム（上書きされる）
    master.mav.mission_count_send(master.target_system, master.target_component, len(items),
                                  mavutil.mavlink.MAV_MISSION_TYPE_MISSION)
    sent = set()
    while len(sent) < len(items):
        req = master.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST"], blocking=True, timeout=5)
        if req is None:
            sys.exit("Mission upload failed (the autopilot did not request the items)")
        i = req.seq
        la, lo = items[i]
        master.mav.mission_item_int_send(
            master.target_system, master.target_component, i,
            mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            mavutil.mavlink.MAV_CMD_NAV_WAYPOINT, 0, 1, 0, 0, 0, 0,
            int(la * 1e7), int(lo * 1e7), 0, mavutil.mavlink.MAV_MISSION_TYPE_MISSION)
        sent.add(i)
    ack = master.recv_match(type="MISSION_ACK", blocking=True, timeout=5)
    if ack is None or ack.type != 0:
        sys.exit(f"Mission ACK failed: {ack}")


def set_mode(master, name, timeout=30):
    end = time.time() + timeout
    while master.flightmode != name:
        if time.time() > end:
            sys.exit(f"Cannot change to mode {name} (now {master.flightmode})")
        master.set_mode_apm(master.mode_mapping()[name])
        master.recv_match(type="HEARTBEAT", blocking=True, timeout=1)


def arm(master, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        master.arducopter_arm()
        t = time.time() + 2
        while time.time() < t:
            m = master.recv_match(blocking=True, timeout=0.5)
            if m is not None and m.get_type() == "STATUSTEXT" and "Arm" in m.text:
                print("   ", m.text)
            if master.motors_armed():
                return
    sys.exit("Cannot ARM")


def run_one(name, overrides, speedup, obstacles_path, timeout_s, vehicle=None, bridge_conn=None):
    """vehicle=None なら SITL を起動する。接続文字列なら、既に動いている機体（RDK Control Center 等）を使う"""
    rundir = os.path.join(HERE, "runs", name)
    os.makedirs(rundir, exist_ok=True)
    over = os.path.join(rundir, "override.parm")
    with open(over, "w") as f:
        for k, v in overrides.items():
            f.write(f"{k} {v}\n")
    defaults = ",".join([os.path.join(ARDUPILOT, "Tools/autotest/default_params/rover.parm"),
                         os.path.join(HERE, "rover_avoid.parm"), over])
    sitl = bridge = None
    if vehicle is None:
        sitl_log = open(os.path.join(rundir, "sitl.log"), "w")
        sitl = subprocess.Popen(
            [os.path.join(ARDUPILOT, "build/sitl/bin/ardurover"), "--model", "rover", "--wipe",
             "-I0", "--speedup", str(speedup), "--home", HOME, "--defaults", defaults],
            cwd=rundir, stdout=sitl_log, stderr=subprocess.STDOUT)
        time.sleep(1.5)
    try:
        master = mavutil.mavlink_connection(vehicle or "tcp:127.0.0.1:5760", source_system=255)
        if vehicle and vehicle.startswith("udpout"):
            # the router sends nothing until it hears from us, and one packet is sometimes lost:
            # resend every second until the vehicle answers (like the bridge does)
            end = time.time() + 30
            while "HEARTBEAT" not in master.messages and time.time() < end:
                master.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                                          0, 0, 0)
                master.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
            if "HEARTBEAT" not in master.messages:
                sys.exit(f"No heartbeat from the vehicle on {vehicle} in 30 s (is the autopilot running?)")
        master.wait_heartbeat(timeout=30)
        if vehicle:
            if master.messages["HEARTBEAT"].type != mavutil.mavlink.MAV_TYPE_GROUND_ROVER:
                sys.exit("The vehicle is not a Rover")
            master.mav.command_long_send(master.target_system, master.target_component,
                                         mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                                         0, mavutil.mavlink.MAVLINK_MSG_ID_LOCAL_POSITION_NED,
                                         100000, 0, 0, 0, 0, 0)
            lp = master.recv_match(type="LOCAL_POSITION_NED", blocking=True, timeout=10)
            if lp is None or math.hypot(lp.x, lp.y) > 2:
                sys.exit(f"The vehicle is not at home ({lp and round(lp.x, 1)}, {lp and round(lp.y, 1)}). "
                         "The obstacles are placed relative to home: Restart autopilot (Vehicle page) first")
        bridge_log = open(os.path.join(rundir, "bridge.log"), "w")
        bridge = subprocess.Popen(
            [sys.executable, "-u", os.path.join(HERE, "stereo_obstacle_bridge.py"),
             "--source", "sim", "--obstacles", obstacles_path,
             "--connect", bridge_conn or "tcp:127.0.0.1:5762",
             "--rate", str(10 * speedup)],
            stdout=bridge_log, stderr=subprocess.STDOUT)
        for msg_id in (mavutil.mavlink.MAVLINK_MSG_ID_LOCAL_POSITION_NED,
                       mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT):
            master.mav.command_long_send(master.target_system, master.target_component,
                                         mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                                         0, msg_id, 100000, 0, 0, 0, 0, 0)
        print(f"[{name}] SITL up, waiting for EKF...")
        arm(master)                                      # EKF が準備できるまで ARM は拒否される
        g = master.recv_match(type="GLOBAL_POSITION_INT", blocking=True, timeout=5)
        lat, lon = g.lat / 1e7, g.lon / 1e7
        gn, ge = goal_of(obstacles_path)
        upload_mission(master, lat, lon, lat + gn / 111320.0,
                       lon + ge / (111320.0 * math.cos(math.radians(lat))))
        set_mode(master, "AUTO")
        print(f"[{name}] ARM + AUTO, driving")

        obstacles = json.load(open(obstacles_path))["obstacles"]
        rows, min_clr = [], {o["name"]: 1e9 for o in obstacles}
        t0, reached, still_since = time.time(), False, None
        while time.time() - t0 < timeout_s / speedup:
            m = master.recv_match(type=["LOCAL_POSITION_NED", "MISSION_ITEM_REACHED", "STATUSTEXT"],
                                  blocking=True, timeout=1)
            if m is None:
                continue
            if m.get_type() == "STATUSTEXT":
                print(f"    SITL: {m.text}")
                continue
            if m.get_type() == "MISSION_ITEM_REACHED":
                if m.seq == 1:
                    reached = True
                    break
                continue
            c = clearance(m.x, m.y, obstacles)
            for k, v in c.items():
                min_clr[k] = min(min_clr[k], v)
            speed = math.hypot(m.vx, m.vy)
            rows.append([round((time.time() - t0) * speedup, 2), m.x, m.y, speed, min(c.values())])
            if speed < 0.05 and m.x > 1:                 # 止まってしまった（単純回避で停止 等）
                still_since = still_since or time.time()
                if (time.time() - still_since) * speedup > 15:
                    print(f"[{name}] stopped for 15 s -> giving up")
                    break
            else:
                still_since = None
        with open(os.path.join(rundir, "track.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t_s", "north_m", "east_m", "speed_mps", "min_clearance_m"])
            w.writerows(rows)
        collided = [k for k, v in min_clr.items() if v < 0]
        closest = sorted(min_clr.items(), key=lambda kv: kv[1])[:4]     # a post field has hundreds
        print(f"[{name}] goal reached: {reached}   smallest clearance: " +
              ", ".join(f"{k} {v:+.2f} m" for k, v in closest) +
              (f"   COLLISION: {collided}" if collided else "   no collision"))
        return {"name": name, "reached": reached, "min_clearance": min_clr, "collided": collided,
                "rows": rows}
    finally:
        if vehicle:                                       # 実機・常駐 SITL: 止めて DISARM
            try:
                set_mode(master, "HOLD", timeout=5)
                master.arducopter_disarm()
            except (SystemExit, KeyError, TypeError):   # no heartbeat yet: no mode map; keep the real error
                pass
        if bridge:
            bridge.terminate()
        if sitl:
            sitl.terminate()
            sitl.wait(timeout=10)


def plot(results, obstacles_path, out):
    try:
        import matplotlib
    except ImportError:
        print("No matplotlib, so no plot (track.csv is saved)")
        return
    matplotlib.use("Agg")
    import matplotlib.patches as mp
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    have = {f.name for f in font_manager.fontManager.ttflist}
    for fam in ("Noto Sans CJK JP", "IPAexGothic", "TakaoGothic", "Noto Serif CJK JP"):
        if fam in have:
            plt.rcParams["font.family"] = fam
            break
    obstacles = json.load(open(obstacles_path))["obstacles"]
    gn, ge = goal_of(obstacles_path)
    es = [row[2] for r in results for row in r["rows"]] + [0.0, ge]
    half = 6.0 if len(obstacles) < 20 else 14.0          # a post field: show the neighbouring columns too
    x0, x1 = min(-half, min(es) - 3), max(half, max(es) + 3)
    ns = [row[1] for r in results for row in r["rows"]] + [0.0, gn]
    y0, y1 = min(-2.0, min(ns) - 2), max(gn, max(ns)) + 3
    if half < 10:
        size = (5, 8)
    else:                                                 # post field: follow the course shape
        w = 8.0
        size = (w, min(10.0, max(4.0, w * (y1 - y0) / (x1 - x0) + 1.0)))
    fig, ax = plt.subplots(figsize=size)
    for ob in obstacles:                                  # x = 東, y = 北
        if not (x0 - 2 < ob["e"] < x1 + 2 and y0 - 2 < ob["n"] < y1 + 2):
            continue                                      # draw only what is in view
        if ob["type"] == "circle":
            ax.add_patch(mp.Circle((ob["e"], ob["n"]), ob["r"], color="#555"))
        else:
            ax.add_patch(mp.Rectangle((ob["e"] - ob["len_e"] / 2, ob["n"] - ob["len_n"] / 2),
                                      ob["len_e"], ob["len_n"], color="#555"))
        ax.annotate(ob["name"], (ob["e"] + 1.2, ob["n"]), fontsize=9 if len(obstacles) < 20 else 6)
    styles = {"baseline": ("#c0392b", "no avoidance"),
              "avoid": ("#1f6feb", "stereo + BendyRuler")}
    for r in results:
        color, label = styles.get(r["name"], ("k", r["name"]))
        e = [row[2] for row in r["rows"]]
        n = [row[1] for row in r["rows"]]
        tag = "collision" if r["collided"] else "clear"
        ax.plot(e, n, color=color, lw=2, label=f"{label} ({tag})")
    ax.plot(ge, gn, marker="*", ms=14, color="#2e7d32", label="goal")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xlabel("East [m]")
    ax.set_ylabel("North [m]")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left" if len(obstacles) < 20 else "best", fontsize=8, framealpha=0.9)
    ax.set_title("Rover SITL: stereo obstacle avoidance")
    fig.tight_layout()
    fig.savefig(out, dpi=130)
    print(f"plot: {out}")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--compare", action="store_true", help="baseline と avoid を両方走らせる")
    g.add_argument("--run", choices=list(RUNS), default="avoid")
    p.add_argument("--speedup", type=int, default=1)
    p.add_argument("--obstacles", default=os.path.join(HERE, "obstacles_course.json"))
    p.add_argument("--timeout", type=float, default=120, help="シミュレーション秒")
    p.add_argument("--vehicle", help="既に動いている機体に接続（例: udpout:127.0.0.1:14552）。SITL を起動しない")
    p.add_argument("--bridge-connect", default="udpout:127.0.0.1:14553", help="--vehicle 時のブリッジ接続先")
    args = p.parse_args()
    if args.vehicle and args.compare:
        sys.exit("--compare cannot be used with --vehicle (changing OA_TYPE needs an autopilot restart)")
    names = list(RUNS) if args.compare else [args.run]
    results = [run_one(n, RUNS[n], args.speedup, args.obstacles, args.timeout,
                       args.vehicle, args.bridge_connect if args.vehicle else None) for n in names]
    stem = os.path.splitext(os.path.basename(args.obstacles))[0].replace("obstacles_", "")
    tag = "" if stem == "course" else f"_{stem}"                   # default course keeps the old names
    plot(results, args.obstacles, os.path.join(HERE, "runs", ("compare" if args.compare else names[0]) + tag + ".png"))
    ok = all(r["reached"] and not r["collided"] for r in results if r["name"] == "avoid")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
