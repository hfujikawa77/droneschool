"""ドローンWeb制御アプリ バックエンド（FastAPI + WebSocket + pymavlink）

MAVLink の接続・受信・HEARTBEAT 送信はアプリ全体で 1 つだけ持ち、
ブラウザが何画面つながっても共有する。
"""

import asyncio
import json
import logging
import math
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pymavlink import mavutil

APP_VERSION = "1.0.0"
# 既定は BlueOS 用。ローカル確認では MAV_ENDPOINT=tcp:127.0.0.1:5762 を渡す
MAV_ENDPOINT = os.environ.get("MAV_ENDPOINT", "udpout:host.docker.internal:14550")
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

CONNECT_TIMEOUT = 10.0    # 接続時に HEARTBEAT を待つ秒数
HEARTBEAT_TIMEOUT = 5.0   # この秒数 HEARTBEAT が途絶えたら未接続とみなす
MODE_TIMEOUT = 5.0        # GUIDED への切替を待つ秒数
MODES = ("GUIDED", "AUTO", "RTL", "LOITER", "STABILIZE")

mavlink = mavutil.mavlink
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("drone-web-app")


def enum_name(enum: str, value: int) -> str:
    entry = mavlink.enums[enum].get(value)
    return entry.name if entry else str(value)


def is_autopilot(msg) -> bool:
    """GCS や BlueOS 内部サービスを除いた、本物のオートパイロットの HEARTBEAT か"""
    return msg.type != mavlink.MAV_TYPE_GCS and msg.autopilot != mavlink.MAV_AUTOPILOT_INVALID


class Drone:
    def __init__(self) -> None:
        self.vehicle = None
        self.modes: dict[str, int] = {}
        self.state: dict = {}
        self._reset_state()
        self.connecting = False
        self.stopping = False   # アプリの終了
        self.reconnect = False  # 応答がない接続を閉じて、つなぎ直す
        self._run_lock = threading.Lock()  # 接続〜受信を同時に 2 つ動かさない
        # pymavlink は thread-safe ではないため、送受信はこのロックで直列化する
        self._lock = threading.Lock()
        self._last_heartbeat = 0.0
        self._last_position_push = 0.0
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()

    def _reset_state(self) -> None:
        self.state.update(connected=False, armed=False, mode="UNKNOWN")
        for key in ("latitude", "longitude", "altitude", "heading"):
            self.state.setdefault(key, 0)

    # ---- ブラウザへの配信（受信スレッド → asyncio） ----

    def _broadcast(self, payload: dict) -> None:
        for queue in self.clients:
            if queue.full():
                queue.get_nowait()  # 遅いクライアントには新しい情報を優先する
            queue.put_nowait(payload)

    def _publish(self, payload: dict) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._broadcast, payload)

    def notify(self, message: str) -> None:
        log.info(message)
        self._publish({"type": "status", "message": message})

    def push_state(self) -> None:
        self._publish({"type": "state", "state": dict(self.state)})

    # ---- 接続と受信（executor のスレッドで動く） ----

    def run(self) -> None:
        """接続してから切断されるまで、受信と HEARTBEAT 送信を続ける"""
        with self._run_lock:  # 前の受信ループが終わるのを待つ
            self.reconnect = False
            try:
                heartbeat = self._open()
                self._on_heartbeat(heartbeat)
                self._request_position()
            except Exception as error:  # noqa: BLE001 画面に理由を出して、ボタンでやり直せるようにする
                self._close()
                self.notify(f"接続に失敗しました: {error}")
                return
            finally:
                self.connecting = False
            self.notify(f"機体へ接続しました（{MAV_ENDPOINT}）")
            self._receive_loop()
            self._close()

    def _open(self):
        self.vehicle = mavutil.mavlink_connection(MAV_ENDPOINT)
        # 「受信した件数」ではなく「経過時間」で待つ。ほかのメッセージが
        # どれだけ流れていても、1 秒に 1 回の HEARTBEAT を取りこぼさない
        deadline = time.monotonic() + CONNECT_TIMEOUT
        while time.monotonic() < deadline and not self.stopping:
            self._send_heartbeat()
            msg = self.vehicle.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
            if msg and is_autopilot(msg):
                self.vehicle.target_system = msg.get_srcSystem()
                self.vehicle.target_component = msg.get_srcComponent()
                # mode_mapping() は直近の HEARTBEAT に左右されるため、機体種別から明示的に作る
                self.modes = mavutil.mode_mapping_byname(msg.type) or {}
                return msg
        raise TimeoutError(
            f"{CONNECT_TIMEOUT:.0f}秒以内に機体の HEARTBEAT が届きませんでした（接続先 {MAV_ENDPOINT}）")

    def _close(self) -> None:
        with self._lock:
            if self.vehicle:
                self.vehicle.close()
            self.vehicle = None
        self._reset_state()
        self.push_state()

    def _send_heartbeat(self) -> None:
        with self._lock:
            self.vehicle.mav.heartbeat_send(mavlink.MAV_TYPE_GCS, mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    def _request_position(self) -> None:
        # GLOBAL_POSITION_INT を 10Hz（100000 マイクロ秒おき）で要求する
        self._command(mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                      mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 100000)

    def _receive_loop(self) -> None:
        last_sent = 0.0
        while not (self.stopping or self.reconnect):
            now = time.monotonic()
            try:
                # UDP では送り続けないと MAVLink Server が配信をやめる
                if now - last_sent >= 1:
                    self._send_heartbeat()
                    last_sent = now
                with self._lock:
                    msg = self.vehicle.recv_match(blocking=True, timeout=0.1)
                if msg:
                    self._handle(msg)
            except Exception:  # noqa: BLE001 受信の失敗でアプリ全体を止めない
                log.exception("MAVLink の受信でエラーが起きました")
                time.sleep(0.5)
            if self.state["connected"] and time.monotonic() - self._last_heartbeat > HEARTBEAT_TIMEOUT:
                self._reset_state()
                self.push_state()
                self.notify("機体からの HEARTBEAT が途絶えました")
            time.sleep(0.005)  # 送信側がロックを取れるように隙間を空ける

    def _handle(self, msg) -> None:
        if (msg.get_srcSystem() != self.vehicle.target_system
                or msg.get_srcComponent() != self.vehicle.target_component):
            return
        kind = msg.get_type()
        if kind == "HEARTBEAT":
            if is_autopilot(msg):
                self._on_heartbeat(msg)
        elif kind == "GLOBAL_POSITION_INT":
            self._on_position(msg)
        elif kind == "STATUSTEXT":
            self.notify(f"機体: {msg.text}")
        elif kind == "COMMAND_ACK" and msg.result not in (
                mavlink.MAV_RESULT_ACCEPTED, mavlink.MAV_RESULT_IN_PROGRESS):
            self.notify(f"コマンド {enum_name('MAV_CMD', msg.command)} が拒否されました "
                        f"({enum_name('MAV_RESULT', msg.result)})")

    def _on_heartbeat(self, msg) -> None:
        self._last_heartbeat = time.monotonic()
        mode = next((name for name, number in self.modes.items() if number == msg.custom_mode),
                    f"MODE {msg.custom_mode}")
        new = {"connected": True, "mode": mode,
               "armed": bool(msg.base_mode & mavlink.MAV_MODE_FLAG_SAFETY_ARMED)}
        if any(self.state[key] != value for key, value in new.items()):
            self.state.update(new)
            self.push_state()

    def _on_position(self, msg) -> None:
        self.state.update(latitude=msg.lat / 1e7, longitude=msg.lon / 1e7,
                          altitude=msg.relative_alt / 1000)  # mm → m（離陸地点からの高さ）
        if msg.hdg != 65535:  # 65535 は「不明」
            self.state["heading"] = msg.hdg / 100
        now = time.monotonic()
        if now - self._last_position_push >= 0.1:
            self._last_position_push = now
            self.push_state()

    # ---- 機体への送信（executor から呼ぶ。ロック待ちでイベントループを止めないため） ----

    def _command(self, command: int, *params: float) -> None:
        values = list(params) + [0] * (7 - len(params))
        with self._lock:
            if self.vehicle is None:
                raise ConnectionError("機体が切断されました")
            self.vehicle.mav.command_long_send(
                self.vehicle.target_system, self.vehicle.target_component, command, 0, *values)

    def arm(self, on: bool) -> str:
        self._command(mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1 if on else 0)
        return f"{'アーム' if on else 'ディスアーム'}を送信しました"

    def set_mode(self, name: str) -> str:
        if name not in self.modes:
            raise ValueError(f"この機体では {name} モードを使えません")
        with self._lock:
            if self.vehicle is None:
                raise ConnectionError("機体が切断されました")
            self.vehicle.set_mode(self.modes[name])
        return f"モード変更（{name}）を送信しました"

    def _ensure_guided(self) -> None:
        if self.state["mode"] == "GUIDED":
            return
        self.set_mode("GUIDED")
        deadline = time.monotonic() + MODE_TIMEOUT
        while time.monotonic() < deadline:
            if self.state["mode"] == "GUIDED":
                return
            time.sleep(0.05)
        raise TimeoutError("GUIDED モードに切り替わらないため、中止しました")

    def takeoff(self, altitude: float) -> str:
        if not self.state["armed"]:
            raise ValueError("アームされていないため、離陸を中止しました")
        self._ensure_guided()
        self._command(mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, altitude)
        return f"離陸（高度 {altitude:g} m）を送信しました"

    def land(self) -> str:
        self._command(mavlink.MAV_CMD_NAV_LAND)
        return "着陸を送信しました"

    def goto(self, latitude: float, longitude: float, altitude: float) -> str:
        self._ensure_guided()
        with self._lock:
            if self.vehicle is None:
                raise ConnectionError("機体が切断されました")
            self.vehicle.mav.set_position_target_global_int_send(
                0, self.vehicle.target_system, self.vehicle.target_component,
                mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                0b0000111111111000,  # 位置だけを使う
                round(latitude * 1e7), round(longitude * 1e7),
                altitude,  # このメッセージの高度は m 単位の小数
                0, 0, 0, 0, 0, 0, 0, 0)
        return f"移動（{latitude:.6f}, {longitude:.6f}, 高度 {altitude:g} m）を送信しました"


drone = Drone()


# ---- コマンドの検証と実行 ----

def number(data: dict, key: str, label: str, low: float, high: float) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}には数値を入力してください")
    if not low <= value <= high:
        raise ValueError(f"{label}は {low:g} から {high:g} の範囲で入力してください")
    return float(value)


def plan(data) -> tuple:
    """受け取った JSON を検証し、実行する関数と引数を返す"""
    if not isinstance(data, dict):
        raise ValueError("コマンドの形式が正しくありません")
    kind = data.get("type")
    if kind == "arm":
        return drone.arm, True
    if kind == "disarm":
        return drone.arm, False
    if kind == "land":
        return (drone.land,)
    if kind == "takeoff":
        altitude = number(data, "altitude", "離陸高度", 0, 1000)
        if altitude == 0:
            raise ValueError("離陸高度は 0 より大きくしてください")
        return drone.takeoff, altitude
    if kind == "goto":
        return (drone.goto, number(data, "latitude", "緯度", -90, 90),
                number(data, "longitude", "経度", -180, 180), number(data, "altitude", "高度", 0, 1000))
    if kind == "mode":
        if data.get("mode") not in MODES:
            raise ValueError("選択できないモードです")
        return drone.set_mode, data["mode"]
    raise ValueError(f"未知のコマンドです: {kind}")


async def execute(text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return "コマンドの形式が正しくありません（JSON ではありません）"
    loop = asyncio.get_running_loop()
    if isinstance(data, dict) and data.get("type") == "connect":
        if drone.connecting:
            return "接続処理中です"
        if drone.state["connected"]:
            return "接続済みです"
        drone.connecting = True
        drone.reconnect = True  # 応答のない古い接続が残っていれば閉じる
        loop.run_in_executor(None, drone.run)
        return f"接続しています（最大 {CONNECT_TIMEOUT:.0f} 秒）"
    try:
        function, *args = plan(data)
        if not drone.state["connected"]:
            return "機体に接続していません。先に「接続」を押してください"
        return await loop.run_in_executor(None, function, *args)
    except (ValueError, TimeoutError, OSError) as error:
        return str(error)


# ---- HTTP / WebSocket ----

@asynccontextmanager
async def lifespan(_: FastAPI):
    drone.loop = asyncio.get_running_loop()
    yield
    drone.stopping = True


app = FastAPI(title="Drone Web App", version=APP_VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/register_service")
async def register_service():
    """BlueOS が左メニューの項目を作るために読む情報"""
    return {
        "name": "Drone Web App",
        "description": "ブラウザからドローンを操作する Web アプリ（養成塾22期 Kazushi Yoshida）",
        "icon": "mdi-quadcopter",
        "company": "",
        "version": APP_VERSION,
        "webpage": "",
        "api": "/docs",
        "avoid_iframes": True,  # WebSocket は BlueOS のプロキシを通らないため、ポートを直接開く
    }


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    queue.put_nowait({"type": "state", "state": dict(drone.state)})
    drone.clients.add(queue)

    async def sender():
        while True:
            await ws.send_json(await queue.get())

    async def receiver():
        while True:
            message = await execute(await ws.receive_text())
            await queue.put({"type": "status", "message": message})

    tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = task.exception()
            if error and not isinstance(error, (WebSocketDisconnect, RuntimeError)):
                log.error("WebSocket エラー: %r", error)
    finally:
        # 止めるのはこの画面への配信だけ。MAVLink の受信は続ける
        drone.clients.discard(queue)
        for task in tasks:
            task.cancel()
