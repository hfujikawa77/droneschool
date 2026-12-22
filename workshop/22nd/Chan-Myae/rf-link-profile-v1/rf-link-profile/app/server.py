#!/usr/bin/env python3
"""RF Link Profile: BlueOS extension backend. Standard library only.

It only listens: nothing here sends a command or a setting to the flight controller.
"""
import csv
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import demo
import links

STATIC = Path(__file__).parent / "static"
DATA = Path(os.environ.get("DATA_DIR", "/data"))
PORT = int(os.environ.get("PORT", "9877"))
PERIOD = 0.5
TILES = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
AGENT = "RF-Link-Profile/1.7 (BlueOS extension)"     # map services refuse programs that do not say what they are
ESRI = "https://services.arcgisonline.com/ArcGIS/rest/services/{}/MapServer/tile/{{z}}/{{y}}/{{x}}"
MAPS = {
    "esri_sat": ESRI.format("World_Imagery"),
    "esri_topo": ESRI.format("World_Topo_Map"),
    "opentopo": "https://tile.opentopomap.org/{z}/{x}/{y}.png",
    "osm": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    "gsi": "https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png",
}
NOT_SAVED = ("esri_sat", "esri_topo")      # Esri allows offline use only with its own software
MAP_AGE, MAP_BYTES = 30 * 86400, 200_000_000          # saved map pictures: refresh after, keep at most

# aim: "all" = all-round antenna, "track" = turns with the drone, "fixed" = points at azimuth (degrees from north)
LINKS = ("telem", "rc", "wifi", "video")
HWMON = Path("/sys/class/hwmon")       # sensors of the Raspberry Pi
AIM = {"aim": "all", "azimuth": 0.0, "beam": 60.0}
DEFAULTS = {
    "demo": False, "vehicle": 1, "mavlink_url": "", "wifi_iface": "", "ground": None,
    "radio_role": "telem", "radio_scale": "sik", "rc_scale": "crsf",
    "ground_height": 2.0, "fade": 10.0,
    "plan": None, "plan_height": 50.0,      # planned drone place; None = follow the real drone
    # the relay is in use when it has a place; it repeats one of the links
    "relay": {"link": "telem", "pos": None, "height": 10.0, "tx": 20.0, "gain": 2.15, "loss": 1.0, "sens": -105.0, **AIM},
    # sens = weakest signal the receiver can use. Replace with the numbers from your own datasheets.
    "telem": {"name": "SiK telemetry", "freq": 915.0, "tx": 20.0, "gt": 2.15, "gr": 2.15, "loss": 1.0, "sens": -105.0, **AIM},
    "rc": {"name": "ELRS 2.4 GHz, 250 Hz", "freq": 2440.0, "tx": 20.0, "gt": 2.0, "gr": 2.0, "loss": 1.0, "sens": -108.0, **AIM},
    "wifi": {"name": "Wi-Fi 2.4 GHz", "freq": 2437.0, "tx": 15.0, "gt": 2.0, "gr": 0.0, "loss": 1.0, "sens": -82.0, **AIM},
    # video: the drone transmits (tx, gr) and the GCS receives (gt, sens). A VTx does not report its signal.
    "video": {"name": "Analog 5.8 GHz, 25 mW", "freq": 5800.0, "tx": 14.0, "gt": 2.0, "gr": 2.0, "loss": 0.0, "sens": -90.0, **AIM},
}
CHOICES = {"radio_role": ("telem", "wifi"), "radio_scale": ("sik", "int8", "percent"),
           "rc_scale": ("crsf", "crsf_lq", "percent"),
           "aim": ("all", "track", "fixed"), "link": LINKS}
LIMITS = {"freq": (30, 60000), "tx": (-30, 50), "gt": (-20, 50), "gr": (-20, 50), "loss": (0, 60), "sens": (-160, 0),
          "ground_height": (0, 200), "fade": (0, 60), "plan_height": (1, 5000), "height": (0, 5000),
          "gain": (-20, 50), "azimuth": (0, 360), "beam": (5, 360)}


def clean(new, old):
    """Merge posted settings over the old ones, rejecting anything out of range."""
    out = json.loads(json.dumps(old))

    def num(key, v):
        v = float(v)
        lo, hi = LIMITS[key]
        if not lo <= v <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        return v

    def place(v):
        if v is None:
            return None
        v = [float(v[0]), float(v[1])]
        if not (-85 <= v[0] <= 85 and -180 <= v[1] <= 180):
            raise ValueError("position is outside the map")
        return v

    for k, v in new.items():
        if k in (*LINKS, "relay"):
            for f, x in v.items():
                if f not in out[k]:
                    continue
                if f == "name":
                    out[k]["name"] = str(x)[:40]
                elif f == "pos":
                    out[k]["pos"] = place(x)
                elif f in ("aim", "link"):
                    if x not in CHOICES[f]:
                        raise ValueError(f"{f}: unknown choice")
                    out[k][f] = x
                else:
                    out[k][f] = num(f, x)
        elif k in ("radio_role", "radio_scale", "rc_scale"):
            if v not in CHOICES[k]:
                raise ValueError(f"{k}: unknown choice")
            out[k] = v
        elif k in ("ground_height", "fade", "plan_height"):
            out[k] = num(k, v)
        elif k == "demo":
            out[k] = bool(v)
        elif k == "vehicle":
            out[k] = max(1, min(255, int(v)))
        elif k == "mavlink_url":
            v = str(v).strip().rstrip("/")
            if v and not re.fullmatch(r"https?://[\w.\-\[\]:]+(/[\w./\-]*)?", v):
                raise ValueError("MAVLink2Rest address must start with http://")
            out[k] = v
        elif k == "wifi_iface":
            if not re.fullmatch(r"[\w.\-]{0,15}", str(v)):
                raise ValueError("Wi-Fi interface name is not valid")
            out[k] = v
        elif k in ("ground", "plan"):
            out[k] = place(v)
    return out


def read_board():
    """Temperature, fan and supply voltage alarm of the Raspberry Pi. None on another computer."""
    def value(chip, name):
        try:
            return int((chips[chip] / name).read_text())
        except (KeyError, OSError, ValueError):
            return None

    chips = {}
    for d in HWMON.glob("hwmon*"):
        try:
            chips[(d / "name").read_text().strip()] = d
        except OSError:
            pass
    temp = value("cpu_thermal", "temp1_input")
    if temp is None:
        return None
    return {"temp": temp / 1000, "fan": value("pwmfan", "fan1_input"), "low_voltage": bool(value("rpi_volt", "in0_lcrit_alarm"))}


def fetch(url, timeout=2.0, limit=8_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def picture_type(b):
    return "image/png" if b.startswith(b"\x89PNG") else "image/jpeg" if b.startswith(b"\xff\xd8") else None


def iw(*args):
    """Text from `iw`, "" if it failed, None if it hung."""
    try:
        p = subprocess.run(["iw", *args], capture_output=True, text=True, timeout=3)
        return p.stdout if p.returncode == 0 else ""
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return ""


class App:
    def __init__(self):
        self.lock = threading.Lock()
        (DATA / "logs").mkdir(parents=True, exist_ok=True)
        (DATA / "tiles").mkdir(parents=True, exist_ok=True)
        (DATA / "maps").mkdir(parents=True, exist_ok=True)
        for layer in NOT_SAVED:              # saved by versions before 1.7.1
            for f in (DATA / "maps").glob(layer + "_*"):
                f.unlink(missing_ok=True)
        self.map_lock = threading.Lock()
        self.map_writes = 0
        self.cfg = DEFAULTS
        try:
            self.cfg = clean(json.loads((DATA / "settings.json").read_text()), DEFAULTS)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.reset()
        self.url = None
        self.rec = None
        self.net = {}
        self.wifi_seen = (0, [])     # when Wi-Fi was last read, and the readings
        self.noise = {}              # interface -> (when to ask again, noise in dBm)

    def reset(self):
        self.mav = links.Mavlink()
        self.history = deque(maxlen=int(900 / PERIOD))
        self.state = {}
        self.first_fix = None
        self.err_prev = None

    def save(self, new):
        with self.lock:
            cfg = clean(new, self.cfg)
            if cfg["demo"] != self.cfg["demo"]:
                self.stop()          # never mix pretend and real readings
                self.reset()
            self.cfg, self.url = cfg, None
            tmp = DATA / "settings.tmp"
            tmp.write_text(json.dumps(cfg, indent=1))
            tmp.replace(DATA / "settings.json")

    # ----- sources -----
    def mavlink_tree(self, cfg):
        hosts = [cfg["mavlink_url"]] if cfg["mavlink_url"] else [
            "http://127.0.0.1:6040", "http://host.docker.internal:6040", "http://127.0.0.1/mavlink2rest"]
        urls = [self.url] if self.url else [h + p for h in hosts for p in ("/v1/mavlink", "/mavlink")]
        for u in urls:
            try:
                tree = json.loads(fetch(u))
                if isinstance(tree, dict):
                    self.url = u
                    return tree, None
            except (OSError, ValueError):
                continue
        self.url = None
        return {}, "MAVLink2Rest is not answering"

    def throughput(self, iface, now):
        try:
            for line in Path("/proc/net/dev").read_text().splitlines():
                if line.strip().startswith(iface + ":"):
                    p = line.split(":")[1].split()
                    rx, tx = int(p[0]), int(p[8])
                    old, self.net[iface] = self.net.get(iface), (now, rx, tx)
                    if old and now > old[0]:
                        k = 8 / 1000 / (now - old[0])
                        return max(0, rx - old[1]) * k, max(0, tx - old[2]) * k
        except (OSError, ValueError, IndexError):
            pass
        return None, None

    def wifi_real(self, now):
        out = []
        for d in links.parse_iw_dev(iw("dev") or ""):
            if d["type"] not in ("managed", "AP", "IBSS", "mesh point"):
                continue
            d["stations"] = links.parse_stations(iw("dev", d["iface"], "station", "dump") or "")
            d["noise_dbm"] = self.noise.get(d["iface"], (0, None))[1]
            d["rx_kbps"], d["tx_kbps"] = self.throughput(d["iface"], now)
            out.append(d)
        return out

    def read_noise(self, iface, now):
        """Slow on some Wi-Fi chips and hangs on others (seen on a Raspberry Pi 5), so ask rarely and give up if it hangs."""
        if now < self.noise.get(iface, (0, None))[0]:
            return
        text = iw("dev", iface, "survey", "dump")
        if text is None:
            print(f"{iface}: the Wi-Fi chip does not answer the noise question, not asking again", flush=True)
            self.noise[iface] = (float("inf"), None)
        else:
            self.noise[iface] = (now + 30, links.parse_survey_noise(text))

    def run_wifi(self):
        """Separate from the main loop, so slow Wi-Fi tools never hold up the flight recording."""
        while True:
            t = time.monotonic()
            try:
                if not self.cfg["demo"]:
                    now = time.time()
                    found = self.wifi_real(now)
                    self.wifi_seen = (now, found)
                    for d in found:
                        self.read_noise(d["iface"], now)
            except Exception as e:
                print("Wi-Fi reading failed:", repr(e), flush=True)
            time.sleep(max(0.05, PERIOD - (time.monotonic() - t)))

    # ----- main loop -----
    def step(self):
        cfg, mav = self.cfg, self.mav
        now = time.time()
        if cfg["demo"]:
            tree, ifaces = demo.frame(now)
            err = None
        else:
            tree, err = self.mavlink_tree(cfg)
            when, ifaces = self.wifi_seen
            if now - when > 5:
                ifaces = []          # too old to be shown as live
        s = links.summarise(mav.read(tree, cfg["vehicle"], now), cfg)
        with self.lock:
            if mav is not self.mav:      # settings switched between demo and live meanwhile
                return
            self.finish(now, cfg, s, ifaces, err)

    def finish(self, now, cfg, s, ifaces, err):
        veh, radio, rc = s["vehicle"], s["radio"], s["rc"]
        wanted = [i for i in ifaces if i["iface"] == cfg["wifi_iface"]] if cfg["wifi_iface"] else ifaces
        best = max(wanted, default=None,
                   key=lambda i: (bool(i["stations"]), max((x["dbm"] or -200 for x in i["stations"]), default=-200)))
        wifi = None
        if best:
            st = max(best["stations"], key=lambda x: x["dbm"] or -200, default=None)
            wifi = dict(best, fresh=bool(st), dbm=st and st["dbm"], peer=st)
            # Setup describes a HaLow radio, but this is the Pi's ordinary Wi-Fi: do not mix the two.
            # A HaLow card in the Pi itself is chosen by its interface name.
            if cfg["wifi"]["freq"] < 1000 and not cfg["wifi_iface"]:
                wifi.update(fresh=False, dbm=None, peer=None, other=True)

        if radio and radio.get("rxerrors") is not None:
            if self.err_prev and now > self.err_prev[0]:
                radio["err_rate"] = ((radio["rxerrors"] - self.err_prev[1]) % 65536) / (now - self.err_prev[0])
            if not self.err_prev or now - self.err_prev[0] > 10:
                self.err_prev = (now, radio["rxerrors"])
        telem = radio
        if cfg["radio_role"] == "wifi":
            telem = None
            if radio:
                wifi = dict(radio, iface="Wi-Fi module", type="module", ssid=None, freq=None, stations=[], peer=None)

        lat, lon = veh.get("lat"), veh.get("lon")
        if lat is not None and self.first_fix is None:
            self.first_fix = [lat, lon]
        src = "you set it" if cfg["ground"] else "autopilot home" if veh.get("home") else "first GPS position"
        ground = cfg["ground"] or veh.get("home") or self.first_fix
        dist = d3 = None
        if ground and lat is not None:
            dist = links.distance_m(*ground, lat, lon)
            d3 = (dist ** 2 + (veh["alt_rel"] - cfg["ground_height"]) ** 2) ** 0.5

        lk = {"telem": telem, "rc": rc, "wifi": wifi}
        dbm = lambda k: lk[k]["dbm"] if lk[k] and lk[k]["fresh"] else None
        row = {"t": round(now, 2), "lat": lat, "lon": lon, "alt": veh.get("alt_rel"), "d": dist, "d3": d3,
               "telem": dbm("telem"), "rc": dbm("rc"), "wifi": dbm("wifi"),
               "noise": telem["noise_dbm"] if telem and telem["fresh"] else None}
        self.history.append(row)
        self.state = {"t": now, "demo": cfg["demo"], "mavlink_ok": err is None, "error": err, "vehicle": veh,
                      "ground": ground, "ground_src": src if ground else None, "dist": dist, "d3": d3,
                      "links": lk, "board": read_board(), "wifi_ifaces": [i["iface"] for i in ifaces]}
        if self.rec:
            extra = {"telem_lq": telem and telem["lq"], "rc_lq": rc and rc["lq"],
                     "telem_rxerrors": telem and telem["rxerrors"], "rc_healthy": rc and rc["healthy"],
                     **self.radio_settings(cfg, wifi, ground),
                     "time": datetime.fromtimestamp(now).astimezone().isoformat(timespec="milliseconds")}
            self.rec["csv"].writerow({**row, **extra})
            self.rec["rows"] += 1
            self.rec["f"].flush()

    COLS = ["time", "t", "lat", "lon", "alt", "d", "d3", "telem", "noise", "telem_lq", "telem_rxerrors",
            "rc", "rc_lq", "rc_healthy", "wifi",
            # settings in use, on every row, so a recording can be analysed on its own later
            *(f"{k}_{f}" for k in LINKS for f in ("freq", "tx", "gt", "gr", "loss", "sens", "aim", "azimuth", "beam")),
            "ground_lat", "ground_lon", "relay_link", "relay_lat", "relay_lon",
            *(f"relay_{f}" for f in ("height", "tx", "gain", "loss", "sens", "aim", "azimuth", "beam")),
            "radio_role", "radio_scale", "rc_scale", "ground_height", "fade"]

    @staticmethod
    def radio_settings(cfg, wifi, ground):
        out = {f"{k}_{f}": v for k in LINKS for f, v in cfg[k].items() if f != "name"}
        if wifi and wifi.get("freq") and cfg["wifi"]["freq"] >= 1000:
            out["wifi_freq"] = wifi["freq"]      # the real channel, as the page uses
        if ground:
            out["ground_lat"], out["ground_lon"] = ground
        if cfg["relay"]["pos"]:
            out["relay_lat"], out["relay_lon"] = cfg["relay"]["pos"]
            out.update({f"relay_{f}": v for f, v in cfg["relay"].items() if f != "pos"})
        return {**out, **{k: cfg[k] for k in ("radio_role", "radio_scale", "rc_scale", "ground_height", "fade")}}

    def start(self):
        if not self.rec:
            name = ("demo_" if self.cfg["demo"] else "flight_") + time.strftime("%Y%m%d_%H%M%S") + ".csv"
            f = open(DATA / "logs" / name, "w", newline="")
            w = csv.DictWriter(f, self.COLS)
            w.writeheader()
            self.rec = {"name": name, "f": f, "csv": w, "rows": 0, "t0": time.time()}

    def stop(self):
        if self.rec:
            self.rec["f"].close()
            self.rec = None

    def run(self):
        threading.Thread(target=self.run_wifi, daemon=True).start()
        while True:
            t = time.monotonic()
            try:
                self.step()
            except Exception as e:  # keep the loop alive whatever one bad message does
                print("step failed:", repr(e), flush=True)
            time.sleep(max(0.05, PERIOD - (time.monotonic() - t)))

    # ----- requests -----
    def scan(self):
        if self.cfg["demo"]:
            return demo.SCAN
        for base in ("http://127.0.0.1:9000", "http://host.docker.internal/wifi-manager"):
            try:
                nets = json.loads(fetch(base + "/v1.0/scan", timeout=25))
                return [{k: n.get(k) for k in ("ssid", "frequency", "signallevel")} for n in nets]
            except (OSError, ValueError, AttributeError):
                continue
        raise RuntimeError("The BlueOS Wi-Fi service did not answer")

    def tile(self, z, x, y):
        if not (0 <= z <= 14 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            raise ValueError("no such tile")
        f = DATA / "tiles" / f"{z}_{x}_{y}.png"
        if not f.exists():
            body = fetch(TILES.format(z=z, x=x, y=y), timeout=10)
            if not body.startswith(b"\x89PNG"):
                raise OSError("not a picture")
            tmp = f.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_bytes(body)
            tmp.replace(f)
        return f.read_bytes()

    def map_tile(self, layer, z, x, y):
        if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            raise ValueError("no such tile")
        if layer not in MAPS:
            raise FileNotFoundError(layer)
        f = DATA / "maps" / f"{layer}_{z}_{x}_{y}"
        if f.exists() and time.time() - f.stat().st_mtime < MAP_AGE:
            return f.read_bytes()
        try:
            body = fetch(MAPS[layer].format(z=z, x=x, y=y), timeout=10)
            if not picture_type(body):
                raise OSError("not a picture")
        except OSError:
            if f.exists():           # no internet at the field: an old picture is better than none
                return f.read_bytes()
            raise
        if layer in NOT_SAVED:
            return body
        tmp = f.with_name(f"{f.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(body)
        tmp.replace(f)
        with self.map_lock:
            self.map_writes += 1
            if self.map_writes % 100 == 1:
                self.prune_maps()
        return body

    @staticmethod
    def prune_maps():
        """Delete the oldest saved map pictures, so they never fill the SD card."""
        files = sorted(((s.st_mtime, s.st_size, p) for p in (DATA / "maps").iterdir() for s in [p.stat()]), reverse=True)
        total = 0
        for _, size, p in files:
            total += size
            if total > MAP_BYTES:
                p.unlink(missing_ok=True)


APP = None
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, body, code=200, mime="application/json", **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        headers.setdefault("Cache_Control", "no-store")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/register_service":
                return self.reply({"name": "RF Link Profile", "icon": "mdi-radio-tower", "company": "School project",
                                   "description": "Live telemetry, RC and Wi-Fi signal, VTx prediction, link budget and range",
                                   "version": "1.7.1", "webpage": "", "works_in_relative_paths": True, "api": "/api/state"})
            if path == "/api/state":
                with APP.lock:
                    rec = APP.rec and {"name": APP.rec["name"], "rows": APP.rec["rows"], "t0": APP.rec["t0"]}
                    return self.reply({**APP.state, "settings": APP.cfg, "recording": rec})
            if path == "/api/history":
                with APP.lock:
                    return self.reply(list(APP.history))
            if path == "/api/logs":
                return self.reply([{"name": f.name, "size": f.stat().st_size}
                                   for f in sorted((DATA / "logs").glob("*.csv"), reverse=True)])
            if m := re.fullmatch(r"/api/logs/((?:demo|flight)_\d{8}_\d{6}\.csv)", path):
                return self.reply((DATA / "logs" / m[1]).read_bytes(), mime="text/csv",
                                  Content_Disposition=f'attachment; filename="{m[1]}"')
            if path == "/api/wifi/scan":
                return self.reply(APP.scan())
            if m := re.fullmatch(r"/api/tile/(\d{1,2})/(\d{1,5})/(\d{1,5})\.png", path):
                return self.reply(APP.tile(*map(int, m.groups())), mime="image/png", Cache_Control="max-age=604800")
            if m := re.fullmatch(r"/api/map/([a-z_]{1,12})/(\d{1,2})/(\d{1,6})/(\d{1,6})", path):
                body = APP.map_tile(m[1], *map(int, m.groups()[1:]))
                return self.reply(body, mime=picture_type(body),
                                  Cache_Control="max-age=3600" if m[1] in NOT_SAVED else "max-age=604800")
            f = STATIC / {"/": "index.html"}.get(path, path.lstrip("/"))
            if f.parent == STATIC and f.suffix in MIME and f.is_file():
                return self.reply(f.read_bytes(), mime=MIME[f.suffix], Cache_Control="no-cache")
            self.reply({"error": "Not found"}, 404)
        except FileNotFoundError:
            self.reply({"error": "Not found"}, 404)
        except (OSError, ValueError, RuntimeError) as e:
            if not isinstance(e, ConnectionError):
                self.reply({"error": str(e)}, 502)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 20000:
                self.close_connection = True
                return self.reply({"error": "Too large"}, 413)
            raw = self.rfile.read(n)
            # browsers cannot send this type across sites without permission, so other pages can't change settings
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self.reply({"error": "Send JSON"}, 415)
            body = json.loads(raw or b"{}")
            if self.path == "/api/settings":
                APP.save(body)
            elif self.path == "/api/record":
                with APP.lock:
                    APP.start() if body.get("on") else APP.stop()
            else:
                return self.reply({"error": "Not found"}, 404)
            self.reply({"ok": True})
        except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
            self.reply({"error": str(e) or "Bad request"}, 400)
        except OSError as e:
            if not isinstance(e, ConnectionError):
                self.reply({"error": f"Could not save: {e}"}, 500)


def main():
    global APP
    APP = App()
    threading.Thread(target=APP.run, daemon=True).start()
    print(f"RF Link Profile on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
