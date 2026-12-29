# Kazushi Yoshida — 第22期 コース2

| フォルダ・ファイル | 内容 |
| --- | --- |
| [`drone-web-app/`](drone-web-app/README.md) | Day3 宿題: ドローン Web アプリ（BlueOS Extension） |
| `build-prompt.md` | アプリの生成に使ったプロンプト |
| `pm*.py` | Day2 の pymavlink サンプル（`pymavlink_scripts/` のコピー） |

## BlueOS Extension インストール記録

- 実施日: 2026-12-29
- 環境: MacBook（Apple Silicon）上の Colima 0.9.1 で BlueOS 1.5.0-beta.43 を起動
- 機体: BlueOS 内蔵 SITL（ArduCopter / Quad X、起動位置はドローンフィールド Kawachi）
- イメージ: <https://hub.docker.com/r/kyoshida0424/drone-web-app>（タグ: `22nd-1.0.0`）
- Extension Identifier: `kyoshida0424.drone-web-app`

### 1. Docker Hub に push

![Docker Hub に公開したイメージ](docs/01-dockerhub.png)

### 2. BlueOS にインストール

![BlueOS の INSTALLED 画面](docs/02-blueos-installed.png)

インストール時に入力した設定:

```json
{
  "ExposedPorts": { "9999/tcp": {} },
  "HostConfig": {
    "PortBindings": { "9999/tcp": [{ "HostPort": "9999" }] },
    "ExtraHosts": ["host.docker.internal:172.17.0.1"]
  }
}
```

手順書の `host-gateway` から変えた理由: Colima では `host-gateway` が仮想マシンではなく Mac 本体（192.168.5.2）を指すため、BlueOS の MAVLink Server に届かない。仮想マシン側の Docker ブリッジ（172.17.0.1）を直接指定した。Raspberry Pi では `host-gateway` のままでよい。

### 3. 動作確認

GUIDED で離陸したあと、GoTo で東へ移動しているところ。赤い線が飛んだ軌跡。

![飛行中のアプリ画面](docs/03-app-running.png)

- [x] 左メニューから開ける
- [x] 機体に接続し、ステータスと地図が表示される
- [x] モード変更（GUIDED）、アーム、離陸ができる
- [x] GoTo で移動できる
- [x] 着陸ができる

**分かっている不具合（v1.0.0）:** 接続したまま機体だけを再起動すると、位置と高度の表示が止まる。位置の送信要求を接続時に 1 回しか送っていないため。Extension を再起動して接続し直すと戻る。次の版で、位置が届かないときに要求を送り直すように直す。

## チーム4のテーマ

**BlueOS Extension による precision landing（精密着陸）**

- 何を作るか: カメラ映像から AprilTag を検出し、目印の上に着陸させる Extension
- 機体: ArduCopter（まず SITL で検証する）
- 使う機能: コンパニオンコンピュータ（BlueOS Extension）、MAVLink の `LANDING_TARGET`、ArduPilot の Precision Landing
