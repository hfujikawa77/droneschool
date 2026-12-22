# Chan Myae — 第22期 ワークフォルダ / 22nd-term work folder

コース2・コース3 の課題と、コース2 チーム2（Rover 障害物回避）の作業です。
Course 2 and Course 3 exercises, and my part of Course 2 Team2 (Rover obstacle avoidance).

| フォルダ / Folder | 内容 / What |
|---|---|
| `pm*.py` | Day 2 pymavlink サンプルのコピー（`pymavlink_scripts/` は編集していません）/ copies of the Day 2 samples |
| [`rover_avoid/`](rover_avoid/README.md) | コース2 チームテーマ: ステレオカメラ → `OBSTACLE_DISTANCE` → BendyRuler。SITL 比較と RDK X5 実機ステレオ / Course 2 team theme: stereo camera obstacle avoidance, SITL comparison and RDK X5 stereo |
| [`blueos-extension-rdkx5/`](blueos-extension-rdkx5/) | **Day 3 宿題: BlueOS Extension** / Day 3 homework: BlueOS Extension |
| `lua-failsafe/` | コース3 Lua 練習（Lesson 1–3b、予測型バッテリーフェイルセーフ）と RF 監視スクリプト / Course 3 Lua lessons and an RF link monitor |

## Day 3 宿題: BlueOS Extension / Day 3 homework

### 構成 / Setup

Raspberry Pi の代わりに **D-Robotics RDK X5** で BlueOS 1.5.0-beta.43 を動かしています
（フライトコントローラ: CUAV V5+ / ArduPilot Rover、USB 接続）。
I run BlueOS 1.5.0-beta.43 on a **D-Robotics RDK X5** instead of a Raspberry Pi, with a CUAV V5+ (ArduPilot Rover) on USB.

RDK X5 で BlueOS を動かすための修正（カーネルパニック対策、UI・ファームウェア画面のパッチなど）は
別リポジトリにまとめています / The fixes needed to run BlueOS on the RDK X5 (kernel panic fix, UI and firmware page patches)
are in a separate repository:
**<https://github.com/yaungwarwar/blueos-rdk-x5>** (`hw/blueos/`)

### Extension: RDK X5 status

BlueOS（Raspberry Pi 向け）では見えない RDK X5 の情報を表示する Extension です。
An extension that shows what BlueOS, built for the Raspberry Pi, cannot show about the RDK X5:

- BPU（AI アクセラレータ）の負荷・クロック・温度・使用プロセス / BPU (AI accelerator) load, clock, temperature and the processes using it
- CPU / DDR / GPU、温度とスロットリング閾値 / CPU, DDR, GPU, temperatures with throttling trip points
- ローバーの systemd サービス（カメラ、障害物、VIO）の CPU・メモリ / CPU and memory of the rover's services (camera, obstacles, VIO)

読み取り専用です（`/sys` と `/proc` のみ、Python 標準ライブラリのみ）。BlueOS の `register_service` に対応し、右ペインに埋め込み表示されます。
Read-only (`/sys` and `/proc` only, Python standard library only). It answers BlueOS `register_service` and opens in the BlueOS side pane.

| ファイル / File | 内容 / What |
|---|---|
| `Dockerfile` | イメージと BlueOS LABEL（`permissions`: host network、`/sys` 読み取り専用）/ image and BlueOS labels |
| `app.py` | HTTP サーバー（`/register_service`, `/api/status`, `/api/history`）/ HTTP server |
| `index.html` | 画面 / the page |
| `push.sh` | arm64 イメージをビルドして Docker Hub に push / build the arm64 image and push it to Docker Hub |
| `install.sh` | RDK 上でローカルビルドしてインストール（開発用）/ local build and install on the RDK (development) |

### Docker Hub → BlueOS インストール記録 / Install record

- [x] RDK X5 上の BlueOS にインストールし動作確認（ローカルビルド、`install.sh`）/ installed and working on BlueOS on the RDK X5 (local build)
- [x] Docker Hub に push（2026-12-16）/ pushed to Docker Hub: [`yaungwarwar/blueos-rdkx5:1.0.2`](https://hub.docker.com/r/yaungwarwar/blueos-rdkx5)（`linux/arm64`、`push.sh`）
- [x] BlueOS の Extensions 画面から Docker Hub のイメージを手動インストールし動作確認（2026-12-16）/ installed from Docker Hub through the BlueOS Extensions page (manual install) and checked that it runs
- [x] スクリーンショット / screenshots (`docs/`)

**1. Docker Hub** — `yaungwarwar/blueos-rdkx5:1.0.2`

![Docker Hub](docs/01-dockerhub.png)

**2. BlueOS Extensions → Installed** — `yaungwarwar/blueos-rdkx5` 1.0.2

![BlueOS Extensions installed](docs/02-blueos-extension-installed.png)

**3. Extension 動作中 / running** — BPU 負荷（stereonet_model）、温度、CPU、ローバーのサービス / BPU load (stereonet_model), temperatures, CPU, rover services

![RDK X5 extension running](docs/03-extension-running.png)

BlueOS の Extensions → Installed → **+**（手動インストール）に入力する値 / Values for the BlueOS manual install:

| 項目 / Field | 値 / Value |
|---|---|
| Extension Identifier | `roverremote.rdkx5` |
| Extension Name | `RDK X5` |
| Docker image | `yaungwarwar/blueos-rdkx5` |
| Docker tag | `1.0.2` |
| Original settings | Dockerfile の `permissions` LABEL / the `permissions` label in the Dockerfile |
