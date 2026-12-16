# コース2: Rover ステレオカメラ障害物回避 / Rover stereo-camera obstacle avoidance

テーマ:「Rover を利用して障害物を避けることをシミュレーター、可能であれば実機でも実践」

## 仕組み / How it works

```
 [ステレオカメラ]          [RDK X5]                              [ArduPilot Rover]
 深度画像  ──ROS 2──▶  stereo_obstacle_bridge.py  ──MAVLink──▶  PRX1_TYPE=2 (MAVLink)
                      (--source ros2)              OBSTACLE_DISTANCE  │
                                                    72 区間 / 90°      ▼
 SITL では代わりに:    stereo_obstacle_bridge.py                  OA_TYPE=1 BendyRuler（経路を曲げる）
 仮想障害物 JSON ──▶   (--source sim, 視野内をレイキャスト)        AVOID_ENABLE=2（近すぎたら止まる）
```

SITL と実機で **ArduPilot に届くメッセージは同じ**。変わるのは入力元だけ。
SITL and the real rover send the **same message** to ArduPilot. Only the input source changes.

## ファイル / Files

| ファイル | 内容 |
|---|---|
| `stereo_obstacle_bridge.py` | 深度 → OBSTACLE_DISTANCE。`--source sim`（SITL）/ `--source ros2`（RDK） |
| `rover_avoid.parm` | 回避パラメータ（PRX1_TYPE, OA_*, AVOID_*）。起動時に読ませる（PRX は再起動が必要） |
| `obstacles_course.json` | 仮想障害物（ポール・パレット）。座標はホームからの北・東 m |
| `obstacles_cc02_posts.json` | ArduPilot SITL's built-in post grid (400 posts, `libraries/SITL/SITL.cpp`), the field in the [cc02 guide](https://github.com/zorosdrone/cc02-ardurover-build-log) screenshot, from its start point; goal behind a post column |
| `obstacles_cc02_diagonal.json` | Same 400 posts; diagonal goal 38 m N, 43.5 m W (like the north-west drive in the cc02 screenshot) |
| `kml_to_obstacles.py` | SITL post grid (`--sitl-posts`) or a KML of round posts → obstacles JSON (north/east m from a start point) |
| `run_avoid_demo.py` | SITL 自動テスト。回避なし / ありを走らせて比較図を作る |
| `gs130w_calib.json` | Final GS130W calibration (used with `--calib`) |
| `rdk_bridge.sh` | Copied to the RDK as `~/stereo_test/bridge.sh`: `check` / `run` |
| `stereo_fast.launch.py`, `rdk_stereo.sh` | Fast pipeline: camera + StereoNet + hardware H.264 in one process (see "Speed" below). On the RDK: `./stereo.sh start [depth\|old]` / `./stereo.sh stop` |
| `stereo_video.py`, `rdk_video.sh` | Video to Mission Planner (RTP UDP 5600): camera 640×360 ~60 fps from the hardware encoder, or the coloured depth view. On the RDK: `./video.sh start [camera\|depth]` / `./video.sh stop` |
| `probe_rates.py`, `probe_h264.py` | Measure topic rates and picture age on the RDK |
| `calibrate.sh` | 校正を 1 コマンドで（ROS 読み込み・Video Streams 確認・カメラ起動）|
| `calibrate_depth.py` | GS130W 深度校正（背景→箱を複数距離→補正オプションを表示）。RDK 上で対話実行 |
| `set_avoid_params.py` | rover_avoid.parm を MAVLink で書き込み・読み返し確認（Rover 以外は拒否） |
| `tests/test_depth_to_sectors.py` | 深度画像 → 区間距離の変換テスト（ROS 2 不要） |

## Step 1: SITL（PC だけ）/ SITL only

```bash
cd ~/drone-japan/ardupilot && ./waf rover          # 初回のみ
cd ~/drone-japan/droneschool/workshop/22nd/Chan-Myae/rover_avoid
~/venv-ardupilot/bin/python run_avoid_demo.py --compare
```

結果（2026-11-30）/ Result:

| | ゴール | ポールとの余裕 | パレットとの余裕 |
|---|---|---|---|
| 回避なし (OA_TYPE=0) | 到達 | **−0.30 m（衝突）** | **−0.25 m（衝突）** |
| ステレオ + BendyRuler | 到達 | +1.98 m | +2.04 m |

![compare](runs/compare.png)

### cc02 post field / cc02 のポスト群 (2026-11-30)

ArduPilot SITL's own posts, as in the cc02 guide's `SITL_BendyRuler.png`: 20 × 20 posts, 1 m radius, 10 m apart, at `post_origin` 51.8752066,14.6487830 + (x·10+3 N, y·10+2 E) (`libraries/SITL/SITL.cpp`). Measured from the guide's start point `51.8752066,14.6487840`. Goal: 38 m north, 1.9 m east, in line with a post column, so the straight line hits the posts at +13, +23 and +33 m north.

The repo's `sitl-posts.kml` has only 217 of them (rows south and columns west of the start are missing), so the grid is made from the SITL formula instead.

```bash
python3 kml_to_obstacles.py --sitl-posts --start 51.8752066,14.6487840 --goal 38,1.9 -o obstacles_cc02_posts.json   # already done
~/venv-ardupilot/bin/python run_avoid_demo.py --compare --obstacles obstacles_cc02_posts.json            # PC
python3 -u run_avoid_demo.py --run avoid --vehicle udpout:127.0.0.1:14552 --bridge-connect udpout:127.0.0.1:14553 --obstacles obstacles_cc02_posts.json   # RDK
```

| | Goal | Closest posts | Result |
|---|---|---|---|
| No avoidance (PC) | reached | Post +33N+2E −0.86 m, Post +23N+2E −0.36 m | **collision** |
| Stereo + BendyRuler (PC) | reached | Post +3N+2E +1.59 m, Post +33N+2E +2.03 m | no collision |
| Stereo + BendyRuler (RDK Control Center SITL) | reached | Post +3N+2E +1.60 m, Post +23N+2E +2.47 m | no collision |

![cc02 compare](runs/compare_cc02_posts.png)

**Diagonal** (`obstacles_cc02_diagonal.json`, add `--timeout 200`): goal 38 m north, 43.5 m west (~49° west of north, 58 m). An exact 45° north-west line from the start passes between the posts (≥ 3.5 m from all), so this angle was picked to hit two posts.

| | Goal | Closest posts | Result |
|---|---|---|---|
| No avoidance (PC) | reached | Post +33N−38E −1.15 m, Post +23N−28E −0.21 m | **collision** |
| Stereo + BendyRuler (PC) | reached | Post +23N−28E +1.56 m, Post +13N−18E +1.61 m | no collision |
| Stereo + BendyRuler (RDK Control Center SITL) | reached | Post +13N−18E +1.23 m, Post +23N−28E +1.24 m | no collision |

![cc02 diagonal](runs/compare_cc02_diagonal.png)

A goal only 2 m from a post (first try: 40 m north) makes the rover overshoot and circle that post, because BendyRuler keeps pushing it away from the goal. Keep the goal ≥ 4 m from any post.
On the RDK, stop the camera bridge during the demo (`./bridge.sh stop`, then `./bridge.sh start` after), and after Restart autopilot wait ~45 s for the EKF before starting.

Mission Planner で見たいとき（手動）: SITL を自分で起動してブリッジを動かす。

```bash
sim_vehicle.py -v Rover -L Kawachi --add-param-file=rover_avoid.parm -w
python3 stereo_obstacle_bridge.py --source sim --obstacles obstacles_course.json   # tcp:5762
```

Mission Planner の Proximity 表示（Ctrl+F → Proximity）で 90° の扇形に障害物が出る。
`OA_DB_OUTPUT=1` なので、地図にも障害物 DB の点が出る。

## Step 2: RDK X5 + GS130W ベンチテスト / RDK bench test

カメラ: **GS130W**（SC132GS グローバルシャッター ×2、ベースライン 7.16 cm）。レンズ中心の地上高 **6.9 cm**。
RDK 上の作業フォルダ: `~/stereo_test/`（`stereo.sh start|stop`、ブリッジのコピー、`pylib/pymavlink` → Control Center の venv へのリンク）。

2026-11-30 に分かったこと / Findings:

- トピック: 深度 `/StereoNetNode/stereonet_depth`（**mono16, mm**, 640×352, 約 8.7 Hz）、
  `/StereoNetNode/stereonet_depth/camera_info`
- 標準 launch は `/userdata/.roslog`（root 専用）にログを書こうとして全ノードが落ちる →
  `~/stereo_test/stereo_web_visual.launch.py`（ログ先だけ変えたコピー）で起動する。
- **camera_info がおかしい**: fx=105, cx=88, cy=48（640 幅なら cx≈320 のはず）。
  mipi_cam が 1920×1080 設定で動き、stereonet が 1/3 に縮小した値を使っているため。
  ネイティブ 1280×1088 + 回転 90° にすると校正が読めない（fx=0, baseline=nan）ので、標準設定のまま使い、
  ブリッジ側で `--fx --fy --cx --cy --depth-scale` を上書きする。
- 仮説（**未検証**）: 工場校正値を一貫して拡大すると fx≈383, cx≈320, cy≈179（水平視野 約 80°）、
  距離は公開値の **約 3.6 倍**。→ 下の実測テストで確定させる。

### Calibration result (2026-11-30, final) / 校正結果

`./calibrate.sh` with the RDK X5 box at 10 tape distances; 2 bad points (something else in view) removed:

| Tape | 30 | 40 | 60 | 70 | 75 | 80 | 90 | 100 cm |
|---|---|---|---|---|---|---|---|---|
| Corrected | 30.1 | 39.7 | 60.9 | 69.6 | 74.7 | 79.8 | 91.4 | 98.6 cm |

- Correction `1/Z = 1/(2.857·raw) − 0.073`: error within **±1.5 cm from 30 to 100 cm**. Beyond 1 m it is extrapolated (not measured).
- fy = 484, cy = 117 from the bottom edges of 3 boxes on the floor (50/80/100 cm, within 3 px). The box tops come out at 8.1–8.5 cm (the real box is 8 cm).
- fx = fy (square pixels) → horizontal view about 66°. Left/right angle is not tape-checked yet.
- Stored in `gs130w_calib.json`; the bridge reads it with `--calib gs130w_calib.json`.
- Under 30 cm the stereo camera cannot measure (lenses 7 cm apart).
- Floor threshold `min_obstacle_h` = 5 cm (in the calib file): at 3 cm the glossy floor at the left image edge read 3–4 cm high and showed as a false obstacle at 315°. Things lower than 5 cm are ignored.
- Each sector is the median of the last 3 frames (`--smooth 3`), so single noisy frames don't flicker.
- Mission Planner's proximity view groups into 45° slices: the camera sees only ±33°, so the 315° / 45° slices show the left / right edge of the picture (−22° to −33° / +22° to +33°).

On the RDK (`~/stereo_test`): `./bridge.sh check` (show what the camera sees) / `./bridge.sh run` (send to the autopilot via UDP 14553).

### Speed (2026-11-30) / 速度

The first video was about 5 fps with a long delay. Measured causes:

- The original D-Robotics launch passes two 1920×1080 frames (6 MB) through ROS for every picture. The CPU was saturated (19% idle), and the camera only delivered 3.6 fps.
- The video was taken from StereoNet's output. StereoNet is limited by the BPU to about 11 Hz.
- ffmpeg waited one frame before sending, and the RTP timestamps used a guessed frame rate.

Fix: `stereo_fast.launch.py` runs the camera, StereoNet and `hobot_codec` as components in one process (frames passed in memory). It turns off the point cloud, the original images and the JPEG web view. The video is a 640×360 second stream from the camera's hardware scaler (`sub_stream_enable`), encoded in hardware. `stereo_video.py` only cuts it into RTP packets, using the camera time.

| Measured on the RDK | Before | After, video off | After, video on |
|---|---|---|---|
| Video to Mission Planner | ~5 fps | – | **~57 fps, picture ~80–120 ms old when sent** |
| Depth (bridge input) | 3–9 Hz | **10.6 Hz, 282 ms** | 8.5 Hz, ~390 ms |
| CPU idle | 19% | 37% | ~9% |

- The GS130W always runs at 60 fps in this mode. The `framerate` and codec `output_framerate` settings are accepted but do nothing, so the video is always ~60 fps (about 10 Mbps; fine on wired LAN, maybe too much on weak Wi-Fi).
- Order on the RDK after every reboot (nothing starts by itself): `./stereo.sh start` (wait ~40 s) → `./bridge.sh start` (proximity) → `./video.sh start` (video). Do not run `./stereo.sh start` twice: the second copy takes the camera and both stop (the script now refuses).
- While the rover drives on its own, `./video.sh stop` gives the depth more CPU (faster obstacle reaction).
- The depth camera_info is identical to the old launch (fx=105.2, cx=87.9, cy=48.0), so `gs130w_calib.json` stays valid.
- Mission Planner must receive on UDP **5600**. Other ports were blocked by the PC firewall in the test.
- During the tests SITL (~50% CPU) and the Control Center backend (~70%) were also running. On the real rover SITL is off, which leaves more room.
- Once, the camera container crashed (segfault) right after a restart. It did not happen again. If `video_run.log` stays at "waiting for /image_h264", check `tail launch.log` for "process has died" and run `./stereo.sh stop && ./stereo.sh start`.

### 実測テスト（メジャーで）/ Tape-measure test

床に何もない場所で、箱（高さ 10 cm 以上）をレンズの**正面 50 cm**、次に **1 m**、次に **50 cm・左 45°** に置く。

```bash
ssh rdk
cd ~/stereo_test && ./stereo.sh start && sleep 35
source /opt/tros/humble/setup.bash
export ROS_LOG_DIR=~/stereo_test/roslog
python3 stereo_obstacle_bridge.py --source ros2 --check --min-range 0.05     # A: そのまま
python3 stereo_obstacle_bridge.py --source ros2 --check --min-range 0.05 \
    --fx 383 --fy 374.5 --cx 320 --cy 178.7 --depth-scale 3.64            # B: 補正案
./stereo.sh stop
```

`最近接 X m @ Y°` が実測（50 cm / 0°、1 m / 0°、50 cm / −45°）に近い方を採用する。

### RDK Control Center の SITL を使う / Using the Control Center's SITL (http://192.168.1.59:8088/)

すべて RDK の中で動かす（実機 Rover と同じ構成）。Mission Planner は PC から UDP 14550。

```
 rdk-sitl (ardurover) ──TCP 5760──▶ rdk-mavlink-router ──UDP 14550──▶ Mission Planner (PC)
                                          ▲ UDP 14553
                     stereo_obstacle_bridge.py（sim または ros2）
```

1. Autopilot Firmware ページ: ログイン → Stop autopilot → Firmware update で Vehicle type **rover** → Install firmware → SITL frame **rover** + Drone Field Kawachi → Apply → Start autopilot（Vehicle が GROUND_ROVER になる）。
2. パラメータ書き込み → Vehicle ページで autopilot を **Restart**（PRX1_TYPE / OA_TYPE を有効化）:
   ```bash
   cd ~/stereo_test && :
   python3 set_avoid_params.py --connect udpout:127.0.0.1:14553
   ```
3. ブリッジ起動（仮想障害物 → 実カメラの順で）:
   ```bash
   python3 -u stereo_obstacle_bridge.py --source sim --connect udpout:127.0.0.1:14553 --obstacles obstacles_course.json
   ```
4. Mission Planner（UDP 14550）で北 40 m のウェイポイント → ARM → AUTO。
   自動でやるなら（ミッション作成・ARM・AUTO・記録・HOLD/DISARM まで）:
   ```bash
   python3 -u run_avoid_demo.py --run avoid --vehicle udpout:127.0.0.1:14552 --bridge-connect udpout:127.0.0.1:14553
   ```
   もう一度走らせる前に **Restart autopilot**（機体をホームに戻す。障害物はホーム基準）。

結果（2026-11-30, RDK X5 上の Control Center SITL, ArduRover stable）: ゴール到達、ポール +2.10 m、パレット +2.32 m、衝突なし（`runs/rdk_avoid.png`）。
※ パラメータ書き込み時、`OA_BR_LOOKAHEAD` は OA_TYPE=1 で再起動した後にしか現れない → 再起動して 2 回目の書き込みで OK。

Copter に戻すときも Vehicle ページで切り替えるだけ（`set_avoid_params.py` は Rover 以外には書き込まない）。

### PC の SITL と接続 / Connect to PC SITL

```bash
python3 stereo_obstacle_bridge.py --source ros2 --connect tcp:<PC の IP>:5762 <上で決めた補正>
```

カメラの前に箱を置く → Mission Planner の Proximity 表示に出るか確認。
注意: SITL の機体が動いても実カメラの景色は変わらないので、ここでは**センサーの確認だけ**。

## Step 3: 実機 Rover / Real rover

フライトコントローラーの TELEM ポート ⇔ RDK（mavlink-router）で同じブリッジを動かす。
最初は低速 (`WP_SPEED 1`)、広い場所、送信機で HOLD にすぐ切り替えられる状態で。

## 注意 / Notes

- `PRX1: No Data` の間は ARM できない（ブリッジが止まったら走り出さない、という安全装置）。
- 視野は前方 90° だけ。横の障害物は `OA_DB_EXPIRE`（5 秒）の間だけ覚えている。
- 床の除去はカメラが**水平**取付の前提（レンズ高 6.9 cm なので `--min-obstacle-h 0.03`）。下向きに傾けるなら `depth_to_sectors` にピッチ補正が必要。
- ステレオは「白い壁・ガラス・暗い場所」が苦手（深度が出ない → 障害物なし扱い）。
