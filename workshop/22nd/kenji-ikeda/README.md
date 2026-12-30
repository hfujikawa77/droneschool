# 22期 Kenji Ikeda

コース2 Day3 の宿題（ドローン Web アプリの BlueOS Extension 化）と、チーム4のテーマに向けた試作です。

| フォルダ・ファイル | 内容 |
| --- | --- |
| `drone-web-app/` | ブラウザからドローンを操作するアプリ。BlueOS Extension として動く |
| `build-prompt.md` | アプリの生成に使ったプロンプト（教材のコピー） |
| `precland/` | コンパニオンからの精密着陸の試作。SITL での試験結果つき |
| `pm*.py` | Day2 のサンプルコード（教材のコピー） |
| `docs/` | スクリーンショット |

## BlueOS Extension インストール記録

| 項目 | 内容 |
| --- | --- |
| 実施日 | 2026-12-30 |
| 環境 | MacBook（Apple Silicon）。Colima 0.10.3 の上で BlueOS 1.5.0-beta.43 を動かした。ラズパイは使っていない |
| 機体 | BlueOS 内蔵の SITL（ArduCopter） |
| イメージ | [`kenjiked/drone-web-app:22nd-1.0.0`](https://hub.docker.com/r/kenjiked/drone-web-app/tags)（amd64 / arm64） |
| Extension Identifier | `kenjiked.drone-web-app` |

### 1. Docker Hub に公開

![Docker Hub](docs/01-dockerhub.png)

### 2. BlueOS にインストール

![BlueOS](docs/02-blueos-installed.png)

BlueOS の画面から入力する代わりに、同じ内容を BlueOS の API に送るスクリプトを自分で実行してインストールしました（スクリプトは Claude Code で作成）。

インストール時に入れた設定:

```json
{
  "ExposedPorts": { "9999/tcp": {} },
  "HostConfig": {
    "PortBindings": { "9999/tcp": [{ "HostPort": "9999" }] },
    "ExtraHosts": ["host.docker.internal:172.17.0.1"]
  }
}
```

`ExtraHosts` は、授業の資料では `host-gateway` です。Mac の Colima でそのまま使うと、BlueOS ではなく Mac 本体を指してしまい、機体につながりません。そのため BlueOS に届く `172.17.0.1` にしました。ラズパイに入れるときは `host-gateway` に戻します。

### 3. 動作確認

![アプリの画面](docs/03-app-running.png)

インストールしたアプリを BlueOS の左メニューから開き、画面のボタンで SITL の機体を飛ばして確認しました。ブラウザの操作と撮影は Claude Code による自動操作です。

- [x] 左メニューから開ける
- [x] 接続でき、機体の状態が表示される
- [x] モード変更（GUIDED）・アーム・離陸（10 m）
- [x] 移動（GoTo、北へ 33 m）
- [x] 着陸し、DISARMED になる

## チーム4のテーマ

BlueOS Extension による精密着陸（precision landing）。
