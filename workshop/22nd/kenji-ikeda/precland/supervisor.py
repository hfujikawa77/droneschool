"""着陸の見張り役(コンパニオン側)。卒業課題の②「安全確認と、だめなときの動き」。

背景(2026-12-17 SITL で確認):
  FC 単体の精密着陸は、悪条件が重なって目標を確定できないと
  STRICT=1: 7秒止まってから真下へ降りる(=目標から外れた所に黙って降りる)
  STRICT=2: 降りずに浮き続ける(=電池切れまで待つ)
  のどちらか。ドローンポートではどちらも困る。

この見張り役がやること:
  1. 目標の見え方と着陸地点の空き具合が条件を満たすまで LAND に入らない
  2. 降下中に条件が崩れたら(決めた高さより上なら)上昇して最初からやり直す
  3. やり直しが上限を超えたら、事前に決めた退避地点へ行って降りる
  => 結果は必ず「目標の上に降りた」か「退避地点に降りた」のどちらかになる

時刻は FC の起動からの時間(ATTITUDE.time_boot_ms)で測る。SITL の速度倍率に左右されない。
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import sys

from pymavlink import mavutil

from detectors import FakeDetector, FakeZoneChecker, VehicleState

# ---- 合格条件(数字で先に決める) ----
SEND_PERIOD_S = 0.1          # LANDING_TARGET を送る間隔
GATE_WINDOW_S = 2.0          # LAND に入る前に見る時間幅
GATE_MIN_RATE = 0.7          # その間の検出率の下限
GATE_MAX_GAP_S = 0.4         # その間の途切れの上限(FC 初期化の条件 0.5 秒より厳しく)
ACQUIRE_TIMEOUT_S = 20.0     # 条件がそろうのを待つ上限 → 超えたら1回失敗に数える
# 降下中の見失いは FC 自身の処理(PLND_TIMEOUT・やり直し)に任せる。見張り役は「見えない時間」では止めない。
# (2026-12-17 見えない時間で止めたら、FC 単体なら目標に降りられる一時的な見失いで3回やり直して退避した)
VERTICAL_OK_M = 0.5          # FC が失敗処理(=真下へ降りる)に入ったとき、推定目標からこの距離以内ならそのまま降ろす
STALL_S = 20.0               # 降下中、高さが 0.3m 以上下がらない時間がこれを超えたらやり直す(STRICT=2 の浮き続け対策)
COMMIT_ALT_M = 2.0           # これより下ではやり直さない(降り切る)
APPROACH_ALT_M = 10.0        # やり直すときに戻る高さ
MAX_ATTEMPTS = 3             # 失敗がこの回数に達したら退避地点へ
MODE_GRACE_S = 2.0           # 自分がモードを指示してから、FC の表示が切り替わるのを待つ時間


def offset_latlon(lat, lon, dn, de):
    r = 6378137.0
    return (lat + math.degrees(dn / r),
            lon + math.degrees(de / (r * math.cos(math.radians(lat)))))


def dist_m(lat1, lon1, lat2, lon2):
    r = 6378137.0
    return math.hypot(math.radians(lat2 - lat1) * r,
                      math.radians(lon2 - lon1) * r * math.cos(math.radians(lat1)))


class Supervisor:
    def __init__(self, m, detector, zone, alt_lat, alt_lon, log=print):
        self.m = m
        self.det = detector
        self.zone = zone
        self.alt_lat, self.alt_lon = alt_lat, alt_lon
        self.log = log
        self.att = self.pos = None
        self.armed = True
        self.mode = None
        self.t0 = None
        self.next_send = 0.0
        self.hist = collections.deque()      # (t, 見えたか)
        self.last_seen_t = None
        self.target_est = None               # 目標の推定緯度経度(やり直しの戻り先)
        self.fc_locked = False               # FC が "Init Complete" を出してから "Init Failed" が来ていない
        self.fc_unlocked_since = None
        self.fc_failsafe = False
        self.attempts = 0
        self.state = None
        self.state_t = 0.0
        self.events = []
        self.orig_strict = None
        self.strict_changed = False
        self.expected_mode = "GUIDED"        # 見張り役が最後に指示したモード(引き継ぎ時は GUIDED の前提)
        self.expected_t = None
        self.divert_landing = False

    # ---------- 道具 ----------
    def now(self):
        return self.att.time_boot_ms / 1000.0

    def event(self, text):
        t = self.now() - self.t0
        alt = self.pos.relative_alt / 1000.0
        self.events.append(f"{t:6.1f}s alt={alt:4.1f} {text}")
        self.log(f"[supervisor] {t:6.1f}s alt={alt:4.1f}m {text}", flush=True)

    def set_state(self, s, why=""):
        self.state = s
        self.state_t = self.now()
        self.event(f"→ {s} {why}")

    def command_mode(self, name):
        self.m.set_mode(name)
        self.expected_mode = name
        self.expected_t = self.now()

    def restore_strict(self):
        if self.strict_changed and self.orig_strict is not None:
            # パラメータは保存されて次の飛行にも残るので、元に戻す
            self.m.mav.param_set_send(self.m.target_system, self.m.target_component, b"PLND_STRICT",
                                      self.orig_strict, mavutil.mavlink.MAV_PARAM_TYPE_INT8)
            self.strict_changed = False
            self.event(f"PLND_STRICT を元の {self.orig_strict:.0f} に戻した")

    def goto(self, lat, lon, alt):
        self.m.mav.set_position_target_global_int_send(
            0, self.m.target_system, self.m.target_component,
            mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, 0b110111111000,
            int(lat * 1e7), int(lon * 1e7), alt, 0, 0, 0, 0, 0, 0, 0, 0)

    def vstate(self):
        return VehicleState(self.pos.lat / 1e7, self.pos.lon / 1e7, self.pos.relative_alt / 1000.0,
                            self.att.roll, self.att.pitch, self.att.yaw)

    def window_stats(self, t):
        while self.hist and self.hist[0][0] < t - GATE_WINDOW_S:
            self.hist.popleft()
        if not self.hist or self.hist[0][0] > t - GATE_WINDOW_S + 0.3:
            return 0.0, 99.0  # 窓が埋まっていない
        rate = sum(1 for _, ok in self.hist if ok) / len(self.hist)
        gap, last = 0.0, self.hist[0][0]
        for tt, ok in self.hist:
            if ok:
                gap, last = max(gap, tt - last), tt
        gap = max(gap, t - last)
        return rate, gap

    # ---------- 1周ぶん ----------
    def handle(self, msg):
        typ = msg.get_type()
        if typ == "ATTITUDE":
            self.att = msg
        elif typ == "GLOBAL_POSITION_INT":
            self.pos = msg
        elif typ == "HEARTBEAT" and msg.get_srcComponent() == 1 and msg.type != mavutil.mavlink.MAV_TYPE_GCS:
            self.armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            self.mode = mavutil.mode_string_v10(msg)
        elif typ == "STATUSTEXT" and "PrecLand" in msg.text:
            if "Init Complete" in msg.text:
                self.fc_locked = True
            elif "Init Failed" in msg.text or "Failsafe" in msg.text:
                self.fc_locked = False
            if "Failsafe" in msg.text and self.state == "DESCEND":
                self.fc_failsafe = True
            if self.att and self.pos:
                self.event(f"FC: {msg.text}")

    def tick(self):
        t = self.now()
        if self.t0 is None:
            self.t0 = t
            self.expected_t = t
            self.set_state("ACQUIRE", "見張り開始")

        # 手動優先: 自分が指示していないモードになっていたら、人(プロポ・地上局)が操作したとみなして手を引く。
        # 以後はモードも位置も指示しない。目標の向きだけは送り続ける(人が LAND にすれば精密着陸は効く)。
        if (self.state != "YIELDED" and self.mode is not None and self.mode != self.expected_mode
                and t - self.expected_t > MODE_GRACE_S):
            self.set_state("YIELDED", f"モードが {self.mode} に変わった(指示は {self.expected_mode})=人の操作を優先して手を引く")
            self.restore_strict()
        if not self.fc_locked:
            self.fc_unlocked_since = self.fc_unlocked_since or t
        else:
            self.fc_unlocked_since = None

        # 検出して FC へ送る
        if t >= self.next_send:
            self.next_send = t + SEND_PERIOD_S
            s = self.vstate()
            d = self.det.detect(s) if self.state != "DIVERT" else None  # 退避中は目標を追わせない
            self.hist.append((t, d is not None))
            if d is not None:
                self.last_seen_t = t
                self.m.mav.landing_target_send(int(t * 1e6), 0, mavutil.mavlink.MAV_FRAME_BODY_FRD,
                                               d.angle_x, d.angle_y, d.distance, 0, 0)
                # 目標の位置を推定(やり直しで戻る先)
                f, r = -math.tan(d.angle_y) * s.alt_rel, math.tan(d.angle_x) * s.alt_rel
                dn = f * math.cos(s.yaw) - r * math.sin(s.yaw)
                de = f * math.sin(s.yaw) + r * math.cos(s.yaw)
                self.target_est = offset_latlon(s.lat, s.lon, dn, de)

        alt = self.pos.relative_alt / 1000.0
        clear = self.zone.is_clear(t - self.t0, self.vstate())
        in_state = t - self.state_t

        if self.state == "ACQUIRE":
            rate, gap = self.window_stats(t)
            if clear and self.fc_locked and rate >= GATE_MIN_RATE and gap <= GATE_MAX_GAP_S:
                self.command_mode("LAND")
                self.fc_failsafe = False
                self.min_alt, self.min_alt_t = alt, t
                self.set_state("DESCEND", f"条件OK 検出率{rate:.0%} 途切れ{gap:.1f}s")
            elif in_state > ACQUIRE_TIMEOUT_S:
                why = "着陸地点がふさがっている" if not clear else f"目標が安定しない(検出率{rate:.0%} 途切れ{gap:.1f}s FC確定={self.fc_locked})"
                self.fail(why)

        elif self.state == "DESCEND":
            if not self.armed:
                return self.finish("ON_TARGET_AREA")
            if alt < self.min_alt - 0.3:
                self.min_alt, self.min_alt_t = alt, t
            if alt > COMMIT_ALT_M:
                why = None
                if not clear:
                    why = "降下中に着陸地点がふさがった"
                elif self.fc_failsafe:
                    off = (dist_m(self.pos.lat / 1e7, self.pos.lon / 1e7, *self.target_est)
                           if self.target_est else 99.0)
                    if off <= VERTICAL_OK_M:
                        self.event(f"FCが失敗処理に入ったが推定目標から{off:.2f}m=真下へ降りてよい")
                        self.fc_failsafe = False
                    else:
                        why = f"FCが失敗処理に入り、推定目標から{off:.1f}mずれたまま真下へ降りようとした"
                elif t - self.min_alt_t > STALL_S:
                    why = f"{STALL_S:.0f}秒間降下が進まない"
                if why:
                    self.fail(why)

        elif self.state == "CLIMB_BACK":
            if alt >= APPROACH_ALT_M - 0.5:
                self.hist.clear()
                self.set_state("ACQUIRE", f"{self.attempts}回目のやり直し")

        elif self.state == "DIVERT":
            if not self.armed:
                return self.finish("DIVERTED")
            if not self.divert_landing and dist_m(self.pos.lat / 1e7, self.pos.lon / 1e7, self.alt_lat, self.alt_lon) < 1.0:
                self.command_mode("LAND")
                self.divert_landing = True
                self.event("退避地点で LAND")

        elif self.state == "YIELDED":
            if not self.armed:
                return self.finish("YIELDED")
        return None

    def fail(self, why):
        self.attempts += 1
        self.command_mode("GUIDED")
        if self.attempts >= MAX_ATTEMPTS:
            self.set_state("DIVERT", f"{why} / 失敗{self.attempts}回 → 退避地点へ")
            self.goto(self.alt_lat, self.alt_lon, APPROACH_ALT_M)
            # 退避地点に目標は無い。STRICT=2 のままだと LAND しても降りずに浮き続けるので、
            # 「目標なしでも真下に降りる」に切り替える(2026-12-17 SITL で浮き続けを確認)
            self.m.mav.param_set_send(self.m.target_system, self.m.target_component, b"PLND_STRICT", 0,
                                      mavutil.mavlink.MAV_PARAM_TYPE_INT8)
            self.strict_changed = True
            self.event("PLND_STRICT=0 に切替(退避地点では目標なしで降りる)")
            return
        lat, lon = self.target_est or (self.pos.lat / 1e7, self.pos.lon / 1e7)
        self.set_state("CLIMB_BACK", f"{why} / 失敗{self.attempts}回 → 目標の推定位置の上{APPROACH_ALT_M}mへ")
        self.goto(lat, lon, APPROACH_ALT_M)

    def finish(self, result):
        self.event(f"着地 結果={result}")
        self.restore_strict()
        self.result = {"result": result, "attempts": self.attempts, "events": self.events}
        return self.result

    def run(self, max_s=300.0):
        while True:
            msg = self.m.recv_match(blocking=True, timeout=1)
            if msg is None:
                continue
            self.handle(msg)
            if self.att is None or self.pos is None:
                continue
            if self.t0 is not None and self.now() - self.t0 > max_s:
                return {"result": "TIMEOUT_IN_AIR", "attempts": self.attempts, "events": self.events}
            r = self.tick()
            if r:
                return r


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--conn", default="tcp:127.0.0.1:5762")
    p.add_argument("--target-lat", type=float, required=True)
    p.add_argument("--target-lon", type=float, required=True)
    p.add_argument("--alt-lat", type=float, required=True, help="退避地点")
    p.add_argument("--alt-lon", type=float, required=True)
    p.add_argument("--noise-deg", type=float, default=0.5)
    p.add_argument("--dropout", type=float, default=0.0)
    p.add_argument("--blind-alt", type=float, nargs=2, default=None)
    p.add_argument("--never-visible", action="store_true")
    p.add_argument("--zone-blocked", type=float, nargs=2, action="append", default=[],
                   metavar=("START", "END"), help="見張り開始からの秒")
    p.add_argument("--max-s", type=float, default=300)
    a = p.parse_args()

    m = mavutil.mavlink_connection(a.conn, source_system=1,
                                   source_component=mavutil.mavlink.MAV_COMP_ID_ONBOARD_COMPUTER)
    m.wait_heartbeat(timeout=30)
    for msg_id in (mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE, mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT):
        m.mav.command_long_send(m.target_system, m.target_component,
                                mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0, msg_id, 50000, 0, 0, 0, 0, 0)
    det = FakeDetector(a.target_lat, a.target_lon, noise_deg=a.noise_deg, dropout=a.dropout,
                       blind_alt=a.blind_alt, never_visible=a.never_visible)
    zone = FakeZoneChecker([tuple(z) for z in a.zone_blocked])
    sup = Supervisor(m, det, zone, a.alt_lat, a.alt_lon)
    m.mav.param_request_read_send(m.target_system, m.target_component, b"PLND_STRICT", -1)
    pv = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=5)
    sup.orig_strict = pv.param_value if pv is not None and pv.param_id == "PLND_STRICT" else None
    r = sup.run(a.max_s)
    print("RESULT " + json.dumps(r, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    sys.exit(main())
