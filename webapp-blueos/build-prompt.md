# ドローンWeb制御アプリケーション 構築用プロンプト

以下の指示に従って、ドローンをWebブラウザから操作できる最小構成のアプリケーションを新規実装してください。

## 事前確認（実装を始める前に必須）

実装を開始する前に、次の2点を確定すること。

- **名前**: アプリのルートフォルダ名。未指定なら既定の `drone-web-app` を使う（質問は不要）。
- **パス**: 作成先フォルダ。未指定なら、**エージェントを起動したフォルダ（カレントディレクトリ）配下**とする。プロンプトファイルのある場所は読み取り専用の場合があるため、そこには作成しない。

最終的なルートは `<パス>/<名前>/` となる。以降の「ディレクトリ構成」はこのルート直下の構成を指す。

## あなたの役割

あなたは、Python とブラウザフロントエンドに強いシニアエンジニアです。FastAPI、WebSocket、pymavlink、HTML、JavaScript、CSS を使い、ローカルで動作するドローンWeb制御アプリケーションを構築してください。

## プロジェクトの目的

既存の CLI ベース（リポジトリ内の `pymavlink_scripts/` などの pymavlink スクリプト）のドローン制御体験を、Web ブラウザから操作できるように置き換えます。ユーザーはブラウザ上でドローンへ接続し、状態をリアルタイムに確認しながら、アーム、離陸、着陸、モード変更、指定座標への移動を実行できる必要があります。

## 技術制約

- バックエンドは Python + FastAPI、リアルタイム通信は WebSocket
- MAVLink 通信は `pymavlink`
- フロントエンドは素の `HTML + JavaScript + CSS`（ビルドツール不要）
- 地図表示は Leaflet + OpenStreetMap タイル
- 単一リポジトリ内に `backend` と `frontend` を分ける

## ディレクトリ構成

```text
drone-web-app/
  README.md
  REQUIREMENTS.md
  backend/
    main.py
    requirements.txt
  frontend/
    index.html
    script.js
    style.css
```

## 機能仕様

### コマンド（Web UI から WebSocket 経由で送信）

JSON コマンドの `type` と挙動は以下。`takeoff`/`goto` は実行前に `GUIDED` への切替を試みる（最大5秒待機。`mode` は対象外）。待機は `recv_match` を別に呼ばず、受信ループが更新する `mode` 状態を見て判定する。`GUIDED` に切り替わらない・`mode_mapping()` が `None`（`GUIDED` が引けない）場合は、コマンドを送らず `status` で理由を通知して中断する。モード変更は `set_mode()` を使い、`command_long` の `MAV_CMD_DO_SET_MODE` は ArduPilot で反映保証がないため使わない。

| `type` | 挙動 | 入力 |
| --- | --- | --- |
| `connect` | 未接続なら機体への接続を開始（サーバー起動時には自動実行せず、接続ボタン契機） | — |
| `arm` | `MAV_CMD_COMPONENT_ARM_DISARM` を `param1=1` で送信 | — |
| `disarm` | `MAV_CMD_COMPONENT_ARM_DISARM` を `param1=0` で送信 | — |
| `takeoff` | `MAV_CMD_NAV_TAKEOFF` を送信（`param7=目標高度`）。**前提は `GUIDED` かつアーム済み**。未アームなら送らず `status` で通知する（自動アームはしない） | 目標高度 |
| `land` | `MAV_CMD_NAV_LAND` を送信 | — |
| `goto` | `set_position_target_global_int_send` で目標位置を送信 | 緯度・経度・高度 |
| `mode` | `set_mode()` でモード変更（選択肢 `GUIDED`/`AUTO`/`RTL`/`LOITER`/`STABILIZE`） | モード名 |

### リアルタイム状態

MAVLink を継続受信し、以下を状態オブジェクトとして保持・更新する。ステータスパネルの表示項目もこれに一致させること。初期値は接続/アーム=false、モード=`UNKNOWN`、数値=0。`connected` が `false` に戻ったときは `armed`/`mode` も初期値に戻す。

| 項目 | キー | 表示形式 |
| --- | --- | --- |
| 接続状態 | `connected` | 本物のオートパイロットの HEARTBEAT を受信したら `true`、最後の受信から5秒途絶えたら `false`（再受信で `true` に戻る） |
| アーム状態 | `armed` | — |
| フライトモード | `mode` | — |
| 緯度 | `latitude` | 小数6桁 |
| 経度 | `longitude` | 小数6桁 |
| 高度 | `altitude` | 小数2桁 |
| ヘディング | `heading` | 整数 |

### 地図

- Leaflet で表示。初期中心は東京駅付近 `35.681236, 139.767125`
- 機体位置をマーカーで表示し、位置更新のたびに移動・地図中心を追従。**緯度・経度が両方 0（未取得）のときはマーカー・軌跡を更新しない**
- 飛行軌跡をポリラインで表示し、WebSocket 再接続時にクリア。**軌跡の点数は上限（例: 1000点）を設け、超えたら古い点から捨てる**
- マーカーのポップアップに緯度・経度・高度を表示

## バックエンド要件

### ライブラリ

`backend/requirements.txt` に最低限 `fastapi` / `uvicorn` / `websockets` / `pymavlink` を含める。バージョンは動作確認したものに固定する（`==`）。

### FastAPI / WebSocket の責務

- `/static` に `frontend` をマウント、`GET /` で `frontend/index.html` を返す、`WebSocket /ws` を提供
- 起動ポートは **9999**
- WebSocket 接続直後に現在の状態を `{"type":"state","state":{...}}` 形式で即時送信
- クライアントから上表のコマンドを受信。**入力検証を行う**: 不正な JSON・未知の `type`・数値でない値・範囲外の緯度（±90）/経度（±180）・負の高度は、コマンドを送らず `status` でエラーを返し、接続は維持する。結果は `{"type":"status","message":"..."}` で返し、テレメトリー更新時は `{"type":"state","state":{...}}` で送る（生の状態オブジェクトをそのまま送らない。フロントは `msg.type` で判定）

### MAVLink 処理

- 接続先は環境変数 `MAV_ENDPOINT` で切り替え可能にする。未設定時の既定は `tcp:127.0.0.1:5762`
- `mavutil.mavlink_connection(connection_string)` で接続し、**本物のオートパイロットの HEARTBEAT を待つ**。素の `wait_heartbeat()` は GCS 等の HEARTBEAT にも反応して `target_system`/`target_component` と機体種別を誤設定するため、`timeout`（例: 10秒）付きの自前ループで `recv_match(type='HEARTBEAT', blocking=True, timeout=...)` を回し、下記の選別を通ったものだけを採用する。機体種別（`mode_mapping()` の元になる `vehicle_type`）もその HEARTBEAT（`msg.type`）から取る。timeout 時は `status` で通知して終了し、スレッドを残さない
- 接続失敗時は自動再試行せず、接続ボタンでやり直せるようにする。接続処理中の `connect` は無視する（ボタン連打で多重接続しない）
- 接続成功後、`MAV_CMD_SET_MESSAGE_INTERVAL` で `GLOBAL_POSITION_INT`（message_id=33）を 100000 µs（10Hz）程度に設定する（`REQUEST_DATA_STREAM` は旧式なので使わない）
- **UDP（`udpout:`）で接続する場合は、GCS の HEARTBEAT を接続中ずっと 1 秒周期で送り続ける**（`mav.heartbeat_send(MAV_TYPE_GCS, MAV_AUTOPILOT_INVALID, 0, 0, 0)` をバックグラウンドで）。UDP には接続確立がなく、MAVLink のルータ（BlueOS の MAVLink Server など）は直近に送信してきたクライアントにしか配信しないため、接続時の 1 回だけだと 10 秒程度でテレメトリが止まる。TCP（既定の `tcp:127.0.0.1:5762`）では不要だが、送っても無害
- **スレッド安全性**: 受信（executor）・HEARTBEAT 送信（バックグラウンド）・コマンド送信（async 側から）は同じ `vehicle` を触るが、pymavlink は thread-safe ではない。`vehicle` への送受信は `threading.Lock` で直列化する（`recv_match` の timeout が短いのでロックは短時間で解放される）。async 側からの送信も同じロックを取る。**`threading.Lock` は公平ではない**ため、受信ループがロック解放直後に取り直すと送信側が数秒飢餓し、コマンドが遅延して HEARTBEAT の5秒タイムアウトで `connected=false` になる（アーム/ディスアームが効かない症状）。受信ループは `recv_match` をロック内で呼んだあと、ロック外で `time.sleep(0.005)` 程度の隙間を必ず空けること
- **スレッド→WebSocket のブリッジ**: 受信スレッドは状態を直接送らず、`loop.call_soon_threadsafe` で `asyncio.Queue` に積む（または `run_coroutine_threadsafe`）。送信側タスクが取り出して接続中の全クライアントへ配信する。頻度は、状態が変化したときのみ、かつ位置更新は最大 10Hz に間引く
- MAVLink 接続・受信ループ・HEARTBEAT 送信は**アプリ全体で 1 つ**とし、WebSocket 単位では作らない（複数クライアント・ページリロードで二重接続にならないように）。WebSocket 切断時に止めるのはそのクライアント向けの送信処理だけで、MAVLink 受信は止めない
- `recv_match(blocking=True, timeout=0.1)` で受信し、**executor 経由でイベントループをブロックしない**（接続待ちも同様）
- **機体の拒否理由を UI に出す**: 採用した発生源の `STATUSTEXT` は `status` で「機体: <text>」として通知し、`result` が `MAV_RESULT_ACCEPTED` 以外の `COMMAND_ACK` は「コマンド <番号> が拒否されました (result=N)」として通知する（これがないと、アームが拒否されても「送信しました」としか出ず原因が分からない）
- 接続確立に使った HEARTBEAT（`wait` ループで消費したもの）は受信ループに流れないため、受信ループの開始時にその HEARTBEAT からアーム/モードを初期状態へ反映し、`connected=true` と `SET_MESSAGE_INTERVAL` 送信もそこで行う（次の HEARTBEAT まで約1秒 `connected` が `false` のままになるのを防ぐ）
- `GLOBAL_POSITION_INT` → 緯度・経度・高度・ヘディング、`HEARTBEAT` → アーム状態・モードを更新。モード名は `vehicle.mode_mapping()` で逆引き
- **単位変換を必ず行う（変換漏れは典型バグ）**: 緯度経度 `msg.lat/1e7`・`msg.lon/1e7`（送信時 `int(×1e7)`）、高度 `msg.relative_alt/1000`（mm→m。送信時 `int(×1000)`。`msg.alt` は AMSL で意味が異なるためフォールバックに使わない）、ヘディング `msg.hdg/100`（`65535` は不明値として除外）、アーム判定 `bool(msg.base_mode & MAV_MODE_FLAG_SAFETY_ARMED)`
- **HEARTBEAT は発生源を選別する（チラつき防止）**: SITL では GCS 等の `HEARTBEAT` も届くため、`msg.type==MAV_TYPE_GCS` や `msg.autopilot==MAV_AUTOPILOT_INVALID` を除外し、本物のオートパイロットのみでアーム/モードを更新。採用した発生源（`get_srcSystem()`/`get_srcComponent()`）に `target_system`/`target_component` を合わせ、コマンド送信先もそこへ向ける
- `goto` の `set_position_target_global_int_send` は `MAV_FRAME_GLOBAL_RELATIVE_ALT_INT` と、位置のみ有効な type_mask `0b0000111111111000`（速度・加速度・yaw を無効化）を指定する

## フロントエンド要件

### UI 構成

1. **ステータスパネル** … 上表のリアルタイム状態を表示
2. **コントロールパネル** … 接続ボタン、アームボタン、ディスアームボタン、着陸ボタン、離陸高度入力＋離陸ボタン、GoTo の緯度/経度/高度入力＋ボタン、モード選択ドロップダウン＋設定ボタン
3. **地図領域**

### WebSocket クライアント

- 接続先は `ws://${window.location.host}/ws`、ページロード時に自動接続
- 切断時は 3 秒後に再接続し、再接続時に飛行軌跡をクリア
- 機体への接続は接続ボタン操作で `{"type":"connect"}` を送る（ページを開いただけでは機体に繋がない）

## デザイン要件

- シンプルでよい。2カラムのパネル配置、地図は十分な高さを確保
- スマートフォン幅では縦並びに崩れるレスポンシブ対応を入れる

## ドキュメント

- **README.md**: 概要 / 機能一覧 / 技術スタック / 前提条件（Python 3.9 以上、SITL（シミュレータ）が `tcp:127.0.0.1:5762` で待ち受け。接続先を変えるときは環境変数 `MAV_ENDPOINT`）/ 起動手順（`backend` へ移動 → `pip install -r requirements.txt` → `uvicorn main:app --port 9999 --reload` → `http://127.0.0.1:9999/`）/ 使い方 / **注意書き（認証なし。`--host 0.0.0.0` で起動すると LAN 内から機体を操作できてしまうため、通常は `127.0.0.1` のまま使う）**
- **REQUIREMENTS.md**: 概要 / 目的 / ターゲットユーザー / 機能要件 / 非機能要件 / 将来拡張案

## エラーハンドリング・実装ニュアンス

- 未接続時に制御コマンドを送っても致命的に落ちないこと
- WebSocket 切断時は、そのクライアント向けの送信処理を安全に停止する（MAVLink 受信はアプリ全体で継続）。MAVLink 受信の例外はログを残す
- コマンド送信の成否は即断せず、状態更新はテレメトリー受信ベースで反映する（状態更新とコマンド送信は疎結合に）
- `recv_match` の無限ブロックや接続待ち（`timeout` なしの `wait_heartbeat()` を含む）で WebSocket／イベントループが停止しないこと

## 受け入れ条件

### SITL なしで確認できる項目

1. サーバー起動後に `http://127.0.0.1:9999/` で UI が表示される
2. 未接続のまま各コマンドを送ってもサーバーが落ちず、`status` で通知される。不正な入力（空欄・範囲外・不正 JSON）も同様
3. モバイル幅でも UI が破綻しない

### SITL（または実機）が必要な項目

4. 接続ボタンで MAVLink 接続が始まり、`connected` が `true` になる（機体停止で数秒後に `false` に戻る）
5. アーム・ディスアーム・離陸・着陸・GoTo・モード変更の各コマンドを送れる
6. 状態（接続・アーム・モード・緯度・経度・高度・ヘディング）がリアルタイムに更新される
7. 地図上のマーカーと軌跡が更新される

## 出力指示

- 必要な全ファイルを、そのまま保存して実行できる形で実装すること
- 余計な抽象化は避け、理解しやすい最小構成にすること
- ただし、WebSocket 処理と MAVLink 受信処理のブロッキング問題には確実に対処すること
