from pymavlink import mavutil
import sys
import time

# 接続
master: mavutil.mavfile = mavutil.mavlink_connection(
    "tcp:127.0.0.1:5762",  source_system=1, source_component=90)
master.wait_heartbeat()
print("接続完了")

# GUIDEDにモード変更
mode = 'GUIDED'
master.set_mode_apm(master.mode_mapping()[mode])

# モード変更を確認
while True:
    if master.flightmode == mode:
        break
    master.recv_msg()
print("モード変更完了")

# アーム
master.arducopter_arm()
master.motors_armed_wait()
print("アーム完了")

# 目標高度
target_altitude = 3

# 離陸
master.mav.command_long_send(
    master.target_system, master.target_component,
    mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
    0, 0, 0, 0, 0, 0, 0, target_altitude)

# 離陸コマンドの結果（COMMAND_ACK）を確認する
# 受理されない例: Rover / ボートでは UNSUPPORTED、固定翼では FAILED
ack = None
end = time.time() + 3
while ack is None and time.time() < end:
    msg = master.recv_match(type='COMMAND_ACK', blocking=True, timeout=1)
    if msg is not None and msg.command == mavutil.mavlink.MAV_CMD_NAV_TAKEOFF:
        ack = msg
accepted = (mavutil.mavlink.MAV_RESULT_ACCEPTED, mavutil.mavlink.MAV_RESULT_IN_PROGRESS)
if ack is None or ack.result not in accepted:
    result = mavutil.mavlink.enums['MAV_RESULT'][ack.result].name if ack else 'ACKなし'
    print(f"離陸コマンドが受理されませんでした: {result}")
    print("この機体は離陸に対応していない可能性があります（Rover / ボートなど）")
    sys.exit(1)
print("離陸コマンドが受理されました")

# メッセージレート変更: GLOBAL_POSITION_INT(33)を10Hzで受信
master.mav.command_long_send(
    master.target_system, master.target_component,
    mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
    0, 33, 100000, 0, 0, 0, 0, 0)

# GLOBAL_POSITION_INT メッセージを要求
# master.mav.global_position_int_send(0, 0, 0, 0, 0, 0, 0, 0, 0)

# 目標高度への到達を確認（60 秒で届かなければ、あきらめて終了する）
end = time.time() + 60
while time.time() < end:
    # GLOBAL_POSITION_INT から相対高度を取得
    recieved_msg = master.recv_match(
        type='GLOBAL_POSITION_INT', blocking=True, timeout=5)
    if recieved_msg is None:
        print("位置（GLOBAL_POSITION_INT）が届きません")
        sys.exit(1)
    current_altitude = recieved_msg.relative_alt / 1000

    print("高度: {}".format(current_altitude))

    if current_altitude >= target_altitude * 0.95:
        print("目標高度に到達")
        break

    time.sleep(0.1)
else:
    print("60 秒以内に、目標高度に到達しませんでした")
    sys.exit(1)

# 切断
master.close()
