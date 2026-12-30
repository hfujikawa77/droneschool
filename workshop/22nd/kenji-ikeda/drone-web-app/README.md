# Drone Web App

ブラウザからドローンに接続し、状態を見ながらアーム・離陸・移動・着陸を行う Web アプリです。BlueOS の Extension としても、手元の Mac / PC でも動きます。

`../build-prompt.md` をもとに生成し、`dronify-blueos` スキルの手順で Extension 化しました。

## 機能

- 接続、アーム、ディスアーム、離陸、着陸、モード変更(GUIDED / AUTO / RTL / LOITER / STABILIZE)
- 緯度・経度・高度を指定した移動(GoTo)。地図のクリックでも緯度・経度を入れられる
- 接続・アーム・モード・緯度・経度・高度・ヘディングの表示
- 地図上の機体位置と飛行軌跡(1000 点まで)
- 機体からのメッセージと、コマンドが拒否された理由の表示

## 技術スタック

Python 3.11 / FastAPI / WebSocket / pymavlink / HTML・JavaScript・CSS / Leaflet 1.7.1(同梱)

| ファイル | 役割 |
| --- | --- |
| `backend/main.py` | 画面の配信、WebSocket、入力の検証、コマンドの受付 |
| `backend/mavlink_link.py` | 機体との通信(接続待ち・受信・HEARTBEAT 送信)。アプリ全体で 1 本 |
| `frontend/` | 画面 |
| `Dockerfile` | BlueOS Extension 用のイメージ |

## 手元で動かす

前提: Python 3.11 以上、`tcp:127.0.0.1:5762` で待ち受ける SITL

```bash
cd backend
pip install -r requirements.txt
MAV_ENDPOINT=tcp:127.0.0.1:5762 uvicorn main:app --port 9999 --reload
```

<http://127.0.0.1:9999/> を開きます。

`build-prompt.md` では `MAV_ENDPOINT` の既定値は `tcp:127.0.0.1:5762` ですが、Extension 化で `udpout:host.docker.internal:14550`(BlueOS の MAVLink Server)に変えています。手元で動かすときは上のように指定してください。

## Docker イメージを作る

```bash
docker build -t drone-web-app .
```

BlueOS に入れるときの設定(ポートと `ExtraHosts`)は、`Dockerfile` の `permissions` にあります。

## 使い方

1. 「接続」を押す
2. モードで `GUIDED` を選び、「設定」を押す
3. 「アーム」を押し、すぐに「離陸」を押す(地上で待つと自動で解除される)
4. 緯度・経度・高度を入れて「移動」を押す
5. 「着陸」を押す

現在地から 500 m を超える目的地には移動しません。入力ミスで遠くへ飛ぶのを防ぐためです。

## 注意

**認証はありません。** `--host 0.0.0.0` で起動した場合や BlueOS に入れた場合は、同じネットワークの誰でも機体を操作できます。手元では `127.0.0.1` のまま使い、BlueOS は信頼できるネットワークで使ってください。

地図の画像は OpenStreetMap から読み込みます。インターネットにつながらない場所では背景が出ませんが、機体の位置と軌跡は表示されます。
