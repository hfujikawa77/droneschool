import sys
import time
from pymavlink import mavutil

# 機体への接続
master: mavutil.mavfile = mavutil.mavlink_connection(
    device="tcp:127.0.0.1:5762", source_system=1, source_component=90)
master.wait_heartbeat()

# GUIDEDモードに設定
# モード番号は機体種別ごとに違う（GUIDED は Copter が 4、Rover / ボートが 15）ので、mode_mapping() で調べる
mode = 'GUIDED'
master.set_mode_apm(master.mode_mapping()[mode])

# モードが変わったことを確認する（5秒で変わらなければ終了する）
end = time.time() + 5
while master.flightmode != mode and time.time() < end:
    master.recv_match(type='HEARTBEAT', blocking=True, timeout=1)
if master.flightmode != mode:
    print(f"モードを {mode} に変更できませんでした（現在のモード: {master.flightmode}）")
    sys.exit(1)

# 目標の緯度・経度、高度を設定
target_lat = 35.8787276
target_lon = 140.3388137
target_alt = 3

# SET_POSITION_TARGET_GLOBAL_INTメッセージを送信
master.mav.set_position_target_global_int_send(
    0, master.target_system, master.target_component,
    mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,  # グローバル座標、相対高度
    0b0000111111111000,
    int(target_lat * 1e7), int(target_lon * 1e7), target_alt,
    0, 0, 0, 0, 0, 0, 0, 0,)

# Rover / ボートは高度を変えられないので、到着の判定に高度を使わない
ignore_alt = master.mav_type in (
    mavutil.mavlink.MAV_TYPE_GROUND_ROVER, mavutil.mavlink.MAV_TYPE_SURFACE_BOAT)

# 位置情報をログに出し続ける
# 届いた位置はすべて読み、表示だけ 1 秒おきにする（読み残すと、古い位置を見ることになる）
# 120 秒で着かなければ、あきらめて終了する
shown = 0
end = time.time() + 120
while time.time() < end:
    msg = master.recv_match(type='GLOBAL_POSITION_INT', blocking=True, timeout=5)
    if msg:
        current_lat = msg.lat / 1e7
        current_lon = msg.lon / 1e7
        current_alt = msg.relative_alt / 1000.0
        if time.time() - shown >= 1:
            print(f"Current position: lat={current_lat}, lon={current_lon}, alt={current_alt}")
            shown = time.time()

        # 目的地に近いかどうかを判定
        near_alt = ignore_alt or abs(current_alt - target_alt) < 0.5
        if abs(current_lat - target_lat) < 0.0001 and abs(current_lon - target_lon) < 0.0001 and near_alt:
            print("Approaching target position, stopping logging.")
            break
            # stop_event.set()
else:
    print("120 秒以内に、目標に着きませんでした")
    sys.exit(1)

print("Position logging stopped. Reached target position.")
