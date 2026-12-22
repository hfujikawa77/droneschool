"""A pretend flight. It builds the same raw data a real drone gives, so the whole app is exercised."""
import math
import random

HOME = (18.7883, 98.9853)
PERIOD = 300.0


def _fspl(d_m, mhz):
    return 32.44 + 20 * math.log10(max(d_m, 1) / 1000) + 20 * math.log10(mhz)


def frame(t):
    ph = (t % PERIOD) / PERIOD
    reach = 1500 * math.sin(math.pi * ph) ** 1.2 + 4
    ang = math.radians(35 + 70 * math.sin(2 * math.pi * ph))
    alt = 60 * min(1, 8 * math.sin(math.pi * ph)) + 1
    lat = HOME[0] + reach * math.cos(ang) / 111320
    lon = HOME[1] + reach * math.sin(ang) / (111320 * math.cos(math.radians(HOME[0])))
    d = math.hypot(reach, alt)
    fade = 2.2 * math.sin(t / 3.1) + random.gauss(0, 1.1)
    telem = 20 + 4.3 - _fspl(d, 915) - 6 + fade
    rc = 20 + 4 - _fspl(d, 2440) - 5 + 1.5 * math.sin(t / 2.3) + random.gauss(0, 1)
    wifi = 15 + 2 - _fspl(d, 2437) - 8 + random.gauss(0, 1.5)
    sik = lambda dbm: int(max(0, min(254, round((dbm + 127) * 1.9))))
    n = int(t * 2)

    def e(msg, hz):
        return {"message": msg, "status": {"time": {"counter": n, "frequency": hz, "last_update": str(n)}}}

    sticks = [int(1500 + 180 * math.sin(t / (1.1 + i))) for i in range(4)]
    rcm = {f"chan{i + 1}_raw": v for i, v in enumerate(sticks + [1800, 1000, 1500, 1000])}
    rcm.update(chancount=8, rssi=int(max(0, min(254, (rc + 120) / 70 * 254))))
    ap = {
        "HEARTBEAT": e({"base_mode": {"bits": 209}}, 1),
        "SYS_STATUS": e({"onboard_control_sensors_enabled": {"bits": 65536},
                         "onboard_control_sensors_health": {"bits": 65536}}, 2),
        "GLOBAL_POSITION_INT": e({"lat": int(lat * 1e7), "lon": int(lon * 1e7), "relative_alt": int(alt * 1000),
                                  "hdg": int(math.degrees(ang) % 360 * 100)}, 4),
        "HOME_POSITION": e({"latitude": int(HOME[0] * 1e7), "longitude": int(HOME[1] * 1e7)}, 0.1),
        "RC_CHANNELS": e(rcm, 4),
        "RADIO_STATUS": e({"rssi": sik(telem), "remrssi": sik(telem - 2), "noise": sik(-104 + random.gauss(0, 1)),
                           "remnoise": sik(-101 + random.gauss(0, 1)), "txbuf": 96,
                           "rxerrors": int(t % PERIOD / 9), "fixed": int(t % PERIOD / 20)}, 1),
    }
    tree = {"vehicles": {"1": {"components": {"1": {"messages": ap}}}}}
    up = wifi > -84
    w = {"iface": "wlan0", "type": "AP", "ssid": "Demo-drone", "freq": 2437, "width": 20, "txpower": 15.0,
         "noise_dbm": -95.0, "stations": [{"mac": "...de:mo", "dbm": round(wifi), "idle_ms": 40, "retries": int(t % PERIOD / 4),
         "tx_packets": int(t % PERIOD * 30), "failed": 0, "tx_mbps": max(6.5, min(72.2, (wifi + 92) * 2)),
         "rx_mbps": max(6.5, min(65, (wifi + 92) * 1.8))}] if up else [],
         "tx_kbps": 2400 + random.gauss(0, 200) if up else 0, "rx_kbps": 60 + random.gauss(0, 8) if up else 0}
    return tree, [w]


SCAN = [{"ssid": s, "frequency": f, "signallevel": l} for s, f, l in
        (("Demo school 1", 2412, -52), ("Demo school 2", 2412, -67), ("Demo office", 2437, -71),
         ("Demo cafe", 2462, -80), ("Demo school 5G", 5180, -63), ("", 2422, -84))]
