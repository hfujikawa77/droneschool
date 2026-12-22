"""Turns raw messages into link readings. No network access here, so it is easy to test."""
import math
import re

SENSOR_RC_RECEIVER = 1 << 16   # MAV_SYS_STATUS_SENSOR_RC_RECEIVER
ARMED_FLAG = 128               # MAV_MODE_FLAG_SAFETY_ARMED


# ---------- unit conversions ----------
def radio_to_dbm(raw, scale):
    """RADIO_STATUS rssi/noise byte -> dBm. 255 means 'unknown'."""
    if raw is None or raw == 255:
        return None
    if scale == "sik":            # SiK / RFD900 / 3DR radios
        return raw / 1.9 - 127
    if scale == "int8":           # some Wi-Fi bridges send dBm as a signed byte
        return float(raw - 256 if raw > 127 else raw)
    return None                   # "percent": there is no honest dBm value


def rc_reading(raw, mode):
    """RC_CHANNELS.rssi (0..254) -> (dBm, link quality %). 255 means RSSI is off."""
    if raw is None or raw == 255:
        return None, None
    if mode == "crsf":            # ArduPilot maps -120..-50 dBm onto 0..full scale
        return -120 + 70 * raw / 254, None
    if mode == "crsf_lq":         # RC_OPTIONS bit 11: value is link quality * 2.5
        return None, min(100.0, raw * 255 / 254 / 2.5)
    return None, raw * 100 / 254  # generic receiver: percent only


def distance_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    a, b = math.radians(lat1), math.radians(lat2)
    h = (math.sin((b - a) / 2) ** 2
         + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * r * math.asin(min(1, math.sqrt(h)))


# ---------- MAVLink2Rest tree ----------
def _bits(v, names=None):
    """Bit fields arrive as {'bits': n}, n, or 'FLAG_A | FLAG_B' depending on version."""
    if isinstance(v, dict):
        v = v.get("bits", 0)
    if isinstance(v, str):
        return sum(bit for name, bit in (names or {}).items() if name in v)
    return int(v or 0)


class Mavlink:
    """Remembers message counters, because MAVLink2Rest keeps serving old messages."""

    def __init__(self):
        self.seen = {}

    def _age(self, key, entry, now):
        t = (entry.get("status") or {}).get("time") or {}
        # last_update as well as counter: the counter restarts if the service restarts
        stamp = (t.get("counter"), t.get("last_update"))
        old = self.seen.get(key)
        if old is None:
            first = t.get("last_update_seconds_ago")
            self.seen[key] = (stamp, now - first if isinstance(first, (int, float)) else now)
        elif old[0] != stamp:
            self.seen[key] = (stamp, now)
        return now - self.seen[key][1]

    def read(self, tree, want_vehicle, now):
        vehicles = tree.get("vehicles", tree) if isinstance(tree, dict) else {}
        out = {"vehicle": None, "radio": None, "msgs": {}}
        autopilots = []
        for vid, veh in vehicles.items():
            for cid, comp in ((veh or {}).get("components") or {}).items():
                msgs = (comp or {}).get("messages") or {}
                for name in ("RADIO_STATUS", "RADIO"):
                    if name in msgs:
                        e = msgs[name]
                        age = self._age((vid, cid, name), e, now)
                        if out["radio"] is None or age < out["radio"]["age"]:
                            out["radio"] = dict(e.get("message") or {}, age=age, src=f"{vid}/{cid}")
                if str(cid) == "1" and "HEARTBEAT" in msgs:
                    age = self._age((vid, cid, "HEARTBEAT"), msgs["HEARTBEAT"], now)
                    autopilots.append((str(vid) != str(want_vehicle), age > 3, int(vid), msgs, age))
        if not autopilots:
            return out
        _, _, vid, msgs, age = min(autopilots, key=lambda a: a[:3])

        def get(name):
            e = msgs.get(name)
            return dict(e.get("message") or {}, age=self._age((vid, 1, name), e, now)) if e else None

        hb = get("HEARTBEAT")
        hb["age"] = age
        out["vehicle"] = vid
        out["msgs"] = {n: get(n) for n in
                       ("RC_CHANNELS", "SYS_STATUS", "GLOBAL_POSITION_INT", "HOME_POSITION", "GPS_RAW_INT")}
        out["msgs"]["HEARTBEAT"] = hb
        out["rate_hz"] = sum(((e.get("status") or {}).get("time") or {}).get("frequency") or 0
                             for n, e in msgs.items() if self._age((vid, 1, n), e, now) < 3)
        return out


def summarise(m, cfg):
    """One flat snapshot of vehicle + telemetry + RC from the reading above."""
    msgs = m["msgs"]
    hb, rc, sysst = msgs.get("HEARTBEAT"), msgs.get("RC_CHANNELS"), msgs.get("SYS_STATUS")
    pos, home = msgs.get("GLOBAL_POSITION_INT"), msgs.get("HOME_POSITION")
    veh = {"id": m["vehicle"], "alive": bool(hb and hb["age"] < 3), "rate_hz": m.get("rate_hz"),
           "armed": bool(hb and _bits(hb.get("base_mode"), {"SAFETY_ARMED": ARMED_FLAG}) & ARMED_FLAG)}
    if pos and (pos.get("lat") or pos.get("lon")) and pos["age"] < 5:
        hdg = pos.get("hdg")
        veh.update(lat=pos["lat"] / 1e7, lon=pos["lon"] / 1e7, alt_rel=pos.get("relative_alt", 0) / 1000,
                   hdg=None if hdg in (None, 65535) else hdg / 100)
    if home and (home.get("latitude") or home.get("longitude")):
        veh["home"] = [home["latitude"] / 1e7, home["longitude"] / 1e7]

    radio = None
    if m["radio"]:
        r, scale = m["radio"], cfg["radio_scale"]
        radio = {"fresh": r["age"] < 5, "age": r["age"], "src": r["src"], "raw": r.get("rssi"),
                 "dbm": radio_to_dbm(r.get("rssi"), scale), "remote_dbm": radio_to_dbm(r.get("remrssi"), scale),
                 "noise_dbm": radio_to_dbm(r.get("noise"), scale) if scale == "sik" else None,
                 "remote_noise_dbm": radio_to_dbm(r.get("remnoise"), scale) if scale == "sik" else None,
                 "lq": r.get("rssi") if scale == "percent" and r.get("rssi") != 255 else None,
                 "txbuf": r.get("txbuf"), "rxerrors": r.get("rxerrors"), "fixed": r.get("fixed")}

    rcl = None
    if rc:
        dbm, lq = rc_reading(rc.get("rssi"), cfg["rc_scale"])
        n = min(rc.get("chancount") or 0, 18)
        ok = None
        if sysst:
            names = {"SENSOR_RC_RECEIVER": SENSOR_RC_RECEIVER}
            if _bits(sysst.get("onboard_control_sensors_enabled"), names) & SENSOR_RC_RECEIVER:
                ok = bool(_bits(sysst.get("onboard_control_sensors_health"), names) & SENSOR_RC_RECEIVER)
        rcl = {"fresh": rc["age"] < 3 and n > 0 and ok is not False, "age": rc["age"], "raw": rc.get("rssi"),
               "dbm": dbm, "lq": lq, "healthy": ok,
               "channels": [rc.get(f"chan{i}_raw") for i in range(1, n + 1)]}
    return {"vehicle": veh, "radio": radio, "rc": rcl}


# ---------- Wi-Fi: text output of `iw` ----------
def parse_iw_dev(text):
    out, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Interface "):
            cur = {"iface": s.split()[1], "type": None, "ssid": None, "freq": None, "txpower": None, "width": None}
            out.append(cur)
        elif cur is None:
            continue
        elif s.startswith("type "):
            cur["type"] = s[5:]
        elif s.startswith("ssid "):
            cur["ssid"] = s[5:]
        elif s.startswith("txpower "):
            cur["txpower"] = float(s.split()[1])
        elif s.startswith("channel "):
            f, w = re.search(r"\((\d+)", s), re.search(r"width: (\d+)", s)
            cur["freq"], cur["width"] = int(f[1]) if f else None, int(w[1]) if w else None
    return out


def parse_stations(text):
    out, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Station "):
            cur = {"mac": "..." + s.split()[1][-5:], "dbm": None}   # full address is never shown or stored
            out.append(cur)
            continue
        if cur is None or ":" not in s:
            continue
        key, val = (x.strip() for x in s.split(":", 1))
        num = re.match(r"-?\d+(\.\d+)?", val)
        if not num:
            continue
        num = float(num[0])
        field = {"signal": "dbm", "tx bitrate": "tx_mbps", "rx bitrate": "rx_mbps", "tx retries": "retries",
                 "tx failed": "failed", "tx packets": "tx_packets", "inactive time": "idle_ms"}.get(key)
        if field:
            cur[field] = num
    return out


def parse_survey_noise(text):
    used = False
    for line in text.splitlines():
        if "frequency:" in line:
            used = "in use" in line
        elif used and "noise:" in line:
            return float(line.split(":")[1].split()[0])
    return None
