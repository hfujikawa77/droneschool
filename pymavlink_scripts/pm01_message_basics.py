import sys
from pymavlink import mavutil

# 機体への接続
'''
master: mavutil.mavfile = mavutil.mavlink_connection(
    "tcp:127.0.0.1:5762", source_system=1, source_component=90)
master.wait_heartbeat()
'''
## IPアドレスを変える事
master: mavutil.mavfile = mavutil.mavlink_connection(
    "tcp:127.0.0.1:5762", source_system=1, source_component=90)
master.wait_heartbeat()


# メッセージ受信（5 秒待っても届かなければ、終了する）
msg = master.recv_match(type='HEARTBEAT', blocking=True, timeout=5)
if msg is None:
    sys.exit("HEARTBEAT が届きません")
print(msg)

# メッセージ直接送信
master.mav.heartbeat_send(
    mavutil.mavlink.MAV_TYPE_ONBOARD_CONTROLLER,
    mavutil.mavlink.MAV_AUTOPILOT_GENERIC,
    0, 0, 0)

# メッセージ作成して送信
to_send_msg = master.mav.heartbeat_encode(
    mavutil.mavlink.MAV_TYPE_ONBOARD_CONTROLLER,
    mavutil.mavlink.MAV_AUTOPILOT_GENERIC,
    0, 0, 0)
print(to_send_msg)
master.mav.send(to_send_msg)

# Mavlink Inspectorを開いてシステムID、コンポーネントIDを確認する
# HEARTBEATメッセージ定義は下記を参照
# https://mavlink.io/en/messages/common.html#HEARTBEAT