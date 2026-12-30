"""ドローン Web アプリのサーバー(FastAPI + WebSocket)"""
import asyncio
import json
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pymavlink import mavutil

from mavlink_link import MavlinkLink

VERSION = "1.0.0"
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
ENDPOINT = os.environ.get("MAV_ENDPOINT", "udpout:host.docker.internal:14550")
MODES = ("GUIDED", "AUTO", "RTL", "LOITER", "STABILIZE")
MAX_GOTO_DISTANCE = 500      # m。これより遠い目的地は入力ミスとみなして送らない
GUIDED_TIMEOUT = 5

clients: set[asyncio.Queue] = set()
send_order = asyncio.Lock()  # コマンドを受け付けた順に送る
latest_command = 0           # 待っている間に別の操作が来たかを見分ける番号
link: MavlinkLink


class Rejected(Exception):
    """コマンドを送らずに、理由を画面へ返す"""


def deliver(queue, message):
    if queue.full():         # 遅いブラウザには古いものから捨てる
        queue.get_nowait()
    queue.put_nowait(message)


def broadcast(message):
    for queue in clients:
        deliver(queue, message)


@asynccontextmanager
async def lifespan(_app):
    global link
    loop = asyncio.get_running_loop()

    def publish(message):    # MAVLink のスレッドから呼ばれる
        try:
            loop.call_soon_threadsafe(broadcast, message)
        except RuntimeError:
            pass             # サーバー終了後
    link = MavlinkLink(ENDPOINT, publish)
    yield
    link.close()


app = FastAPI(title="Drone Web App", version=VERSION, lifespan=lifespan)


@app.middleware("http")
async def no_cache(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
async def index():
    return FileResponse(FRONTEND / "index.html")


@app.get("/register_service")
async def register_service():
    return {
        "name": "Drone Web App",
        "description": "ブラウザからドローンを操作する(養成塾22期 Kenji Ikeda)",
        "icon": "mdi-quadcopter",
        "company": "",
        "version": VERSION,
        "webpage": "",
        "api": "/docs",
        "avoid_iframes": True,   # WebSocket は BlueOS の埋め込みを通らないため、直接開く
    }


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


# ---- 入力の検証 ----
def number(data, key, label, low, high):
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Rejected(f"{label}を数値で入力してください")
    if not low <= value <= high:
        raise Rejected(f"{label}は {low}〜{high} の範囲で入力してください")
    return float(value)


def distance_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(a))


# ---- コマンド ----
def require_connection():
    if not link.state["connected"]:
        raise Rejected("機体に接続していません。先に「接続」を押してください")


async def send(function, *args):
    async with send_order:
        await asyncio.to_thread(function, *args)


async def ensure_guided(ticket):
    if link.state["mode"] == "GUIDED":
        return
    if "GUIDED" not in link.modes:
        raise Rejected("この機体では GUIDED モードを使えません")
    await send(link.set_mode, "GUIDED")
    loop = asyncio.get_running_loop()
    deadline = loop.time() + GUIDED_TIMEOUT
    while link.state["mode"] != "GUIDED":
        if ticket != latest_command:
            raise Rejected("あとから別の操作が来たため、取り消しました")
        if loop.time() > deadline:
            raise Rejected("GUIDED モードに切り替わらないため、中止しました")
        await asyncio.sleep(0.05)
    if ticket != latest_command:
        raise Rejected("あとから別の操作が来たため、取り消しました")


async def execute(data, ticket):
    mav = mavutil.mavlink
    kind = data.get("type")
    if kind == "connect":
        return link.connect()
    if kind in ("arm", "disarm"):
        require_connection()
        await send(link.command, mav.MAV_CMD_COMPONENT_ARM_DISARM, 1 if kind == "arm" else 0)
        return "アームを送信しました" if kind == "arm" else "ディスアームを送信しました"
    if kind == "land":
        require_connection()
        await send(link.command, mav.MAV_CMD_NAV_LAND)
        return "着陸を送信しました"
    if kind == "mode":
        mode = data.get("mode")
        if mode not in MODES:
            raise Rejected("モードは " + " / ".join(MODES) + " から選んでください")
        require_connection()
        if mode not in link.modes:
            raise Rejected(f"この機体では {mode} モードを使えません")
        await send(link.set_mode, mode)
        return f"モード {mode} を送信しました"
    if kind == "takeoff":
        altitude = number(data, "altitude", "離陸高度", 1, 1000)
        require_connection()
        if not link.state["armed"]:
            raise Rejected("アームしていないため、離陸を送りませんでした")
        await ensure_guided(ticket)
        await send(link.command, mav.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, altitude)
        return f"離陸を送信しました (高度 {altitude:g} m)"
    if kind == "goto":
        latitude = number(data, "latitude", "緯度", -90, 90)
        longitude = number(data, "longitude", "経度", -180, 180)
        altitude = number(data, "altitude", "高度", 0, 1000)
        require_connection()
        if not link.position_is_fresh():
            raise Rejected("現在地が届いていないため、移動を送りませんでした")
        distance = distance_m(link.state["latitude"], link.state["longitude"], latitude, longitude)
        if distance > MAX_GOTO_DISTANCE:
            raise Rejected(f"目的地まで {distance:,.0f} m あります。{MAX_GOTO_DISTANCE} m を超えるため送りませんでした")
        await ensure_guided(ticket)
        await send(link.goto, latitude, longitude, altitude)
        return f"移動を送信しました ({distance:.0f} m 先、高度 {altitude:g} m)"
    raise Rejected(f"知らないコマンドです: {kind}")


async def handle(raw, queue):
    global latest_command
    try:
        try:
            data = json.loads(raw)
        except ValueError:
            raise Rejected("JSON として読めません") from None
        if not isinstance(data, dict):
            raise Rejected("JSON オブジェクトで送ってください")
        latest_command += 1
        text = await execute(data, latest_command)
    except (Rejected, ConnectionError) as error:
        text = str(error)
    except Exception as error:
        text = f"送信できませんでした: {error}"
    deliver(queue, {"type": "status", "message": text})


# ---- WebSocket ----
def same_origin(websocket):
    """ほかのサイトを開いているブラウザから、勝手に操作されるのを防ぐ"""
    origin = websocket.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == websocket.headers.get("host")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not same_origin(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    deliver(queue, {"type": "state", "state": link.state})
    clients.add(queue)

    async def sender():
        while True:
            await websocket.send_text(json.dumps(await queue.get(), ensure_ascii=False))

    sending = asyncio.create_task(sender())
    commands = set()         # GUIDED を待つ間も、次の操作(着陸など)を受け付けられるようにする
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            task = asyncio.create_task(handle(message.get("text") or "", queue))
            commands.add(task)
            task.add_done_callback(commands.discard)
    finally:
        clients.discard(queue)
        sending.cancel()
        await asyncio.gather(sending, return_exceptions=True)
