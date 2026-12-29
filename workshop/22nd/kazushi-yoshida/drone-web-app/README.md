# Drone Web App

ブラウザからドローンを操作する Web アプリです。ローカルの SITL でも、BlueOS の Extension としても動きます。

## 機能

- 機体への接続、アーム / ディスアーム、離陸、着陸、GoTo、モード変更
- 接続・アーム・モード・緯度・経度・高度・機首方位のリアルタイム表示
- 地図上の現在位置と軌跡（Leaflet + OpenStreetMap）
- 機体が出した警告と、拒否されたコマンドの理由の表示

## 技術スタック

| 層 | 技術 |
| --- | --- |
| バックエンド | Python / FastAPI / pymavlink |
| リアルタイム通信 | WebSocket |
| フロントエンド | HTML / JavaScript / CSS + Leaflet（同梱） |

## ローカルで動かす

前提: Python 3.10 以上。SITL が `tcp:127.0.0.1:5762` で待ち受けていること。

```bash
cd backend
pip install -r requirements.txt
MAV_ENDPOINT=tcp:127.0.0.1:5762 uvicorn main:app --port 9999
```

<http://127.0.0.1:9999/> を開きます。

> **注意:** 認証はありません。`--host 0.0.0.0` で起動すると、同じネットワークの人も機体を操作できます。ローカルでは既定の `127.0.0.1` のまま使ってください。

## Docker で動かす

```bash
docker build -t drone-web-app .
docker run --rm --network host -e MAV_ENDPOINT=tcp:127.0.0.1:5762 drone-web-app
```

## BlueOS に入れる

イメージを Docker Hub に公開します（Raspberry Pi 用の arm64 を含むマルチアーキテクチャ）。

```bash
docker buildx build --platform linux/amd64,linux/arm64 --provenance=false \
  -t <Docker Hub ユーザー名>/drone-web-app:<タグ> --push .
```

BlueOS の **Extensions → INSTALLED → + → Create from scratch** で、イメージ名とタグを入力し、JSON 欄に次を入れます。

```json
{
  "ExposedPorts": { "9999/tcp": {} },
  "HostConfig": {
    "PortBindings": { "9999/tcp": [{ "HostPort": "9999" }] },
    "ExtraHosts": ["host.docker.internal:host-gateway"]
  }
}
```

## 接続先

環境変数 `MAV_ENDPOINT` で切り替えます。

| 値 | 用途 |
| --- | --- |
| `udpout:host.docker.internal:14550` | BlueOS の MAVLink Server（既定） |
| `tcp:127.0.0.1:5762` | ローカルの SITL |

## 使い方

1. **接続** を押し、接続が「接続中」になるのを待つ
2. モードを `GUIDED` にして **設定**
3. **アーム** → すぐに **離陸**（地上で待つと、機体が自動でディスアームします）
4. **移動** で目的地へ飛ばす。**現在地を入力** で今の座標を欄に入れられます
5. **着陸**

アームされていないときの離陸は、機体に送らずに中止します。

## 実装で気をつけたこと

- **HEARTBEAT は件数ではなく時間で待つ。** 1 秒に 1 回しか届かないため、「メッセージを N 件受け取るまで」という待ち方だと、ほかのデータが多いときに接続できません。
- **GCS の HEARTBEAT を 1 秒ごとに送る。** BlueOS の MAVLink Server は、最近送信してきた相手にしか配信しません。
- **本物のオートパイロットだけを見る。** GCS などの HEARTBEAT を拾うと、モードとアームの表示がちらつきます。
- **受信ループの合間にロックを空ける。** 空けないとコマンドの送信が待たされ、操作が遅れます。
- **モード番号は機体種別から引く。** 同じ GUIDED でも Copter は 4、Plane は 15 です。
