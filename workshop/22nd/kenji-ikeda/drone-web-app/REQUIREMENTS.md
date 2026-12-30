# 要件

## 概要

ブラウザから MAVLink 対応の機体(ArduPilot)を操作し、状態を確認する最小構成の Web アプリ。

## 目的

CLI の pymavlink スクリプトで行っていた操作を、ブラウザから行えるようにする。

## ターゲットユーザー

ArduPilot と pymavlink を学ぶ人。SITL と BlueOS を使う開発者。

## 機能要件

- `connect` `arm` `disarm` `takeoff` `land` `goto` `mode` を WebSocket の JSON で受け付ける
- 離陸と移動の前に GUIDED へ切り替え、5 秒で切り替わらなければ中止する。待つ間に別の操作が来たら取り消す
- 未アームでの離陸と、現在地から 500 m を超える移動は送らない
- 不正な入力には理由を返し、接続を保つ
- 状態は機体から届いた値だけで更新する
- 機体の STATUSTEXT と、コマンドの拒否を画面に出す
- `/register_service` で BlueOS に登録する

## 非機能要件

- 接続時は HEARTBEAT を 10 秒待つ(件数では数えない)。HEARTBEAT が 5 秒途絶えたら未接続とし、「接続」でやり直せる
- 位置が 2 秒届かなければ、送信要求を出し直す
- GCS の HEARTBEAT を毎秒送る
- 状態の配信は変化したときだけ。位置は最大 10Hz
- MAVLink の処理で WebSocket を止めない
- HTTP の応答に `Cache-Control: no-cache` を付ける
- ほかのサイトからの WebSocket 接続を拒否する
- スマートフォンの幅でも使える

## 将来の拡張案

- 利用者の認証
- ミッションの作成と実行
- 精密着陸(precision landing)の状態表示
