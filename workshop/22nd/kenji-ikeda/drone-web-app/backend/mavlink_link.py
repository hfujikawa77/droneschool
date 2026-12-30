"""機体との MAVLink 通信。アプリ全体で 1 本だけ持つ。

スレッドは 1 本(_run)で、接続待ち → 受信 → GCS の HEARTBEAT 送信をまとめて受け持つ。
コマンドの送信は別スレッドから来るので、vehicle に触るときは必ず io_lock を取る。
state を書き換えるのは _run のスレッドだけ。
"""
import logging
import threading
import time

from pymavlink import mavutil

mav = mavutil.mavlink
log = logging.getLogger("uvicorn.error")

CONNECT_TIMEOUT = 10     # 接続時に HEARTBEAT を待つ秒数(件数ではなく時間で数える)
LINK_TIMEOUT = 5         # HEARTBEAT がこの秒数途絶えたら未接続とみなす
POSITION_TIMEOUT = 2     # 位置がこの秒数届かなければ、送信要求を出し直す
STATE_INTERVAL = 0.1     # 位置だけが変わったときの配信間隔(最大 10Hz)
MAX_BATCH = 100          # 1 回のロックで読み出す最大件数

INITIAL_STATE = {
    "connected": False, "armed": False, "mode": "UNKNOWN",
    "latitude": 0.0, "longitude": 0.0, "altitude": 0.0, "heading": 0,
}
LINK_KEYS = ("connected", "armed", "mode")


def is_autopilot(msg):
    """地上局などの HEARTBEAT を除き、本物のオートパイロットだけを通す"""
    return msg.type != mav.MAV_TYPE_GCS and msg.autopilot != mav.MAV_AUTOPILOT_INVALID


class MavlinkLink:
    def __init__(self, endpoint, publish):
        self.endpoint = endpoint
        self.publish = publish          # publish(dict): どのスレッドから呼んでもよい配信関数
        self.state = dict(INITIAL_STATE)
        self.io_lock = threading.Lock()
        self.vehicle = None
        self.modes = {}                 # モード名 → 番号
        self.connecting = False
        self.last_position = 0.0
        self._thread = None
        self._stop = threading.Event()

    # ---- 接続 ----
    def connect(self):
        """接続を始めて、画面に出す文を返す。呼び出し側は待たされない"""
        if self.connecting:
            return "接続処理中です"
        if self.state["connected"]:
            return "すでに接続しています"
        self.connecting = True
        old_thread, self._stop = self._thread, self._replace_stop()
        self._thread = threading.Thread(target=self._run, args=(self._stop, old_thread), daemon=True)
        self._thread.start()
        return f"接続を開始しました ({self.endpoint})"

    def _replace_stop(self):
        self._stop.set()                # 応答のない古い接続が残っていれば終わらせる
        return threading.Event()

    def close(self):
        self._stop.set()

    def _status(self, text):
        self.publish({"type": "status", "message": text})

    def _run(self, stop, old_thread):
        vehicle = None
        try:
            if old_thread:
                old_thread.join()
            vehicle = mavutil.mavlink_connection(self.endpoint)
            heartbeat = self._wait_autopilot(vehicle, stop)
            if heartbeat is None:
                if not stop.is_set():
                    self._status(f"HEARTBEAT が {CONNECT_TIMEOUT} 秒届かず、接続できませんでした")
                return
            self.modes = mavutil.mode_mapping_byname(heartbeat.type) or {}
            self.vehicle = vehicle
            self.connecting = False
            self._receive_loop(vehicle, heartbeat, stop)
        except Exception as error:
            log.exception("MAVLink の接続が終了しました")
            self._status(f"機体との通信でエラーが起きました: {error}")
        finally:
            self.vehicle = None
            self.state = {**self.state, **{key: INITIAL_STATE[key] for key in LINK_KEYS}}
            self._publish_state()
            if vehicle:
                with self.io_lock:
                    vehicle.close()
            if self._stop is stop:
                self.connecting = False

    def _wait_autopilot(self, vehicle, stop):
        deadline = time.monotonic() + CONNECT_TIMEOUT
        next_heartbeat = 0.0
        while time.monotonic() < deadline and not stop.is_set():
            if time.monotonic() >= next_heartbeat:
                self._send_heartbeat(vehicle)
                next_heartbeat = time.monotonic() + 1
            msg = vehicle.recv_match(blocking=True, timeout=0.1)
            if msg and msg.get_type() == "HEARTBEAT" and is_autopilot(msg):
                vehicle.target_system = msg.get_srcSystem()
                vehicle.target_component = msg.get_srcComponent()
                return msg
        return None

    # ---- 受信 ----
    def _receive_loop(self, vehicle, heartbeat, stop):
        self._apply_heartbeat(heartbeat)
        self._publish_state()
        self._status("機体に接続しました")
        now = time.monotonic()
        last_heartbeat = now
        next_send = now
        self.last_position = 0.0
        next_request = now
        published, published_at = self.state, now

        while not stop.is_set():
            batch = []
            with self.io_lock:
                msg = vehicle.recv_match(blocking=True, timeout=0.1)
                while msg:
                    batch.append(msg)
                    msg = vehicle.recv_match(blocking=False) if len(batch) < MAX_BATCH else None
            # threading.Lock は公平ではない。すき間を空けないとコマンド送信がロックを取れない
            time.sleep(0.005)

            now = time.monotonic()
            for msg in batch:
                if (msg.get_srcSystem(), msg.get_srcComponent()) != (vehicle.target_system, vehicle.target_component):
                    continue
                kind = msg.get_type()
                if kind == "HEARTBEAT" and is_autopilot(msg):
                    last_heartbeat = now
                    self._apply_heartbeat(msg)
                elif kind == "GLOBAL_POSITION_INT":
                    self.last_position = now
                    self._apply_position(msg)
                elif kind == "STATUSTEXT":
                    self._status(f"機体: {msg.text}")
                elif kind == "COMMAND_ACK" and msg.result not in (mav.MAV_RESULT_ACCEPTED, mav.MAV_RESULT_IN_PROGRESS):
                    self._status(f"コマンド {msg.command} が拒否されました (result={msg.result})")

            if self.state["connected"] and now - last_heartbeat > LINK_TIMEOUT:
                self.state = {**self.state, **{key: INITIAL_STATE[key] for key in LINK_KEYS}}
                self._status("機体の HEARTBEAT が途絶えました")
            if now >= next_send:
                with self.io_lock:
                    self._send_heartbeat(vehicle)
                next_send = now + 1
            # 接続直後と、機体だけが再起動して要求を忘れたとき
            if now >= next_request and now - self.last_position > POSITION_TIMEOUT:
                with self.io_lock:
                    vehicle.mav.command_long_send(
                        vehicle.target_system, vehicle.target_component, mav.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                        mav.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 100_000, 0, 0, 0, 0, 0)
                next_request = now + POSITION_TIMEOUT

            if self.state != published:
                link_changed = any(self.state[key] != published[key] for key in LINK_KEYS)
                if link_changed or now - published_at >= STATE_INTERVAL:
                    published, published_at = self.state, now
                    self._publish_state()

    def _apply_heartbeat(self, msg):
        names = {number: name for name, number in self.modes.items()}
        self.state = {
            **self.state,
            "connected": True,
            "armed": bool(msg.base_mode & mav.MAV_MODE_FLAG_SAFETY_ARMED),
            "mode": names.get(msg.custom_mode, f"MODE {msg.custom_mode}"),
        }

    def _apply_position(self, msg):
        update = {
            "latitude": msg.lat / 1e7,
            "longitude": msg.lon / 1e7,
            "altitude": msg.relative_alt / 1000,   # mm → m
        }
        if msg.hdg != 65535:                       # 65535 は「不明」
            update["heading"] = round(msg.hdg / 100) % 360
        self.state = {**self.state, **update}

    def _publish_state(self):
        self.publish({"type": "state", "state": self.state})

    def position_is_fresh(self):
        return self.last_position > 0 and time.monotonic() - self.last_position < POSITION_TIMEOUT * 2

    # ---- 送信 ----
    @staticmethod
    def _send_heartbeat(vehicle):
        # UDP の中継(MAVLink Server)は、最近送ってきた相手にしか配信しない。毎秒送り続ける
        vehicle.mav.heartbeat_send(mav.MAV_TYPE_GCS, mav.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    def _send(self, action):
        with self.io_lock:
            vehicle = self.vehicle
            if vehicle is None:
                raise ConnectionError("機体に接続していません")
            action(vehicle)

    def command(self, number, *params):
        params = list(params) + [0] * (7 - len(params))
        self._send(lambda v: v.mav.command_long_send(v.target_system, v.target_component, number, 0, *params))

    def set_mode(self, name):
        # 名前で渡すと直近の HEARTBEAT の機種で番号を引き直してしまうため、番号で渡す
        self._send(lambda v: v.set_mode(self.modes[name]))

    def goto(self, latitude, longitude, altitude):
        self._send(lambda v: v.mav.set_position_target_global_int_send(
            0, v.target_system, v.target_component, mav.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            0b0000111111111000,                    # 位置だけを使う
            int(latitude * 1e7), int(longitude * 1e7), altitude,   # 高度は m の小数
            0, 0, 0, 0, 0, 0, 0, 0))
