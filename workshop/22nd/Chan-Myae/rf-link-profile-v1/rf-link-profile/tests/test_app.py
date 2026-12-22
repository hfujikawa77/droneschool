"""Run from the project folder:  python3 -m unittest discover tests"""
import csv
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
import demo, links, server  # noqa: E402

IW_DEV = """phy#0
	Interface wlan0
		ifindex 3
		addr d8:3a:dd:00:11:22
		ssid My Drone
		type AP
		channel 6 (2437 MHz), width: 20 MHz, center1: 2437 MHz
		txpower 31.00 dBm
"""
IW_STA = """Station 5c:aa:bb:cc:dd:ee (on wlan0)
	inactive time:	120 ms
	rx packets:	4242
	tx packets:	3131
	tx retries:	17
	tx failed:	2
	signal:  	-58 [-58] dBm
	tx bitrate:	72.2 MBit/s MCS 7 short GI
	rx bitrate:	6.5 MBit/s MCS 0
"""


class Conversions(unittest.TestCase):
    def test_sik(self):
        self.assertAlmostEqual(links.radio_to_dbm(100, "sik"), -74.37, 2)
        self.assertIsNone(links.radio_to_dbm(255, "sik"))
        self.assertEqual(links.radio_to_dbm(200, "int8"), -56)

    def test_crsf_matches_ardupilot(self):
        for dbm in (-119, -100, -75, -51):     # forward formula from AP_RCProtocol_CRSF.cpp
            ap = round((1 - (-dbm - 50) / 70) * 255)
            got, _ = links.rc_reading(int(ap / 255 * 254), "crsf")
            self.assertAlmostEqual(got, dbm, delta=0.6)
        self.assertEqual(links.rc_reading(255, "crsf"), (None, None))
        self.assertAlmostEqual(links.rc_reading(int(200 / 255 * 254), "crsf_lq")[1], 80, delta=0.5)

    def test_iw(self):
        d = links.parse_iw_dev(IW_DEV)[0]
        self.assertEqual((d["iface"], d["type"], d["ssid"], d["freq"], d["width"]), ("wlan0", "AP", "My Drone", 2437, 20))
        s = links.parse_stations(IW_STA)[0]
        self.assertEqual((s["dbm"], s["tx_mbps"], s["rx_mbps"], s["retries"], s["mac"]), (-58, 72.2, 6.5, 17, "...dd:ee"))
        self.assertEqual(links.parse_survey_noise("frequency: 2412 MHz\n noise: -90 dBm\nfrequency: 2437 MHz [in use]\n noise: -95 dBm"), -95)


class Stale(unittest.TestCase):
    def test_old_message_goes_stale(self):
        tree, _ = demo.frame(100)
        m, cfg = links.Mavlink(), server.DEFAULTS
        self.assertTrue(links.summarise(m.read(tree, 1, 1000), cfg)["radio"]["fresh"])
        later = links.summarise(m.read(tree, 1, 1010), cfg)
        self.assertFalse(later["radio"]["fresh"])
        self.assertFalse(later["rc"]["fresh"])
        self.assertFalse(later["vehicle"]["alive"])
        self.assertNotIn("lat", later["vehicle"])

    def test_rc_failsafe(self):
        tree, _ = demo.frame(100)
        ap = tree["vehicles"]["1"]["components"]["1"]["messages"]
        ap["SYS_STATUS"]["message"]["onboard_control_sensors_health"] = {"bits": 0}
        self.assertFalse(links.summarise(links.Mavlink().read(tree, 1, 1), server.DEFAULTS)["rc"]["fresh"])

    def test_empty(self):
        for t in ({}, {"vehicles": {}}, {"vehicles": {"1": {"components": {}}}}):
            s = links.summarise(links.Mavlink().read(t, 1, 1), server.DEFAULTS)
            self.assertIsNone(s["radio"])


class Maps(unittest.TestCase):
    PNG = b"\x89PNG...."

    def setUp(self):
        self.app, self.asked, self.real = server.App(), [], server.fetch
        self.answer = self.PNG
        server.fetch = self.fake
        for f in (server.DATA / "maps").iterdir():      # the temporary folder made for these tests
            f.unlink()

    def tearDown(self):
        server.fetch = self.real

    def fake(self, url, timeout=0, limit=0):
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def test_addresses_and_saving(self):
        self.app.map_tile("esri_sat", 15, 25393, 14614)
        self.assertTrue(self.asked[0].endswith("World_Imagery/MapServer/tile/15/14614/25393"), "Esri wants row before column")
        self.app.map_tile("esri_sat", 15, 25393, 14614)
        self.assertEqual(len(self.asked), 2, "Esri pictures are not saved")
        self.assertEqual(list((server.DATA / "maps").iterdir()), [])
        for _ in range(2):
            self.app.map_tile("opentopo", 15, 25393, 14614)
        self.assertTrue(self.asked[2].endswith("/15/25393/14614.png"))
        self.assertEqual(len(self.asked), 3, "second time comes from the Pi")

    def test_esri_pictures_saved_by_older_versions_are_removed(self):
        for name in ("esri_sat_3_1_2", "osm_3_1_2"):
            (server.DATA / "maps" / name).write_bytes(self.PNG)
        server.App()
        self.assertEqual([p.name for p in (server.DATA / "maps").iterdir()], ["osm_3_1_2"])

    def test_old_picture_without_internet(self):
        self.app.map_tile("osm", 3, 1, 2)
        f = server.DATA / "maps" / "osm_3_1_2"
        os.utime(f, (1, 1))
        self.answer = OSError("no internet")
        self.assertEqual(self.app.map_tile("osm", 3, 1, 2), self.PNG)
        with self.assertRaises(OSError):
            self.app.map_tile("osm", 3, 1, 3)

    def test_error_page_is_not_saved(self):
        self.answer = b"<html>blocked"
        with self.assertRaises(OSError):
            self.app.map_tile("osm", 3, 1, 2)
        self.assertEqual(list((server.DATA / "maps").iterdir()), [])

    def test_limits(self):
        for bad in (("osm", 3, 8, 0), ("osm", 20, 0, 0), ("google", 3, 1, 2)):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.app.map_tile(*bad)
        with self.assertRaises(FileNotFoundError):
            self.app.map_tile("nope", 3, 1, 1)

    def test_prune_removes_oldest(self):
        for i in range(4):
            f = server.DATA / "maps" / f"osm_9_{i}_0"
            f.write_bytes(b"x" * 100)
            os.utime(f, (1000 + i, 1000 + i))
        old, server.MAP_BYTES = server.MAP_BYTES, 250
        try:
            self.app.prune_maps()
        finally:
            server.MAP_BYTES = old
        self.assertEqual(sorted(p.name for p in (server.DATA / "maps").iterdir()), ["osm_9_2_0", "osm_9_3_0"])


class FakeM2R(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        ok = self.path == "/v1/mavlink"
        body = json.dumps(demo.frame(time.time())[0]).encode() if ok else b"None"
        self.send_response(200 if ok else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m2r = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeM2R)
        server.APP = server.App()
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        for s in (cls.m2r, cls.web):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        threading.Thread(target=server.APP.run, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.web.server_port}"

    def call(self, path, body=None, kind="application/json"):
        r = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": kind})
        try:
            with urllib.request.urlopen(r) as f:
                return f.status, f.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_flow(self):
        self.assertEqual(json.loads(self.call("/register_service")[1])["name"], "RF Link Profile")
        self.assertEqual(self.call("/api/settings", {"mavlink_url": f"http://127.0.0.1:{self.m2r.server_port}"})[0], 200)
        self.assertEqual(self.call("/api/record", {"on": True})[0], 200)
        time.sleep(2)
        s = json.loads(self.call("/api/state")[1])
        self.assertTrue(s["mavlink_ok"])
        self.assertFalse(s["demo"])
        self.assertTrue(-110 < s["links"]["telem"]["dbm"] < -20)
        self.assertTrue(-120 <= s["links"]["rc"]["dbm"] <= -50)
        self.assertEqual(s["ground_src"], "autopilot home")
        self.call("/api/record", {"on": False})
        log = json.loads(self.call("/api/logs")[1])[0]["name"]
        self.assertGreater(len(self.call("/api/logs/" + log)[1].splitlines()), 2)

    def test_board_sensors(self):
        real, server.HWMON = server.HWMON, server.DATA / "hwmon"
        try:
            self.assertIsNone(server.read_board(), "not a Raspberry Pi")
            for i, files in enumerate(({"name": "cpu_thermal", "temp1_input": "55650"}, {"name": "pwmfan", "fan1_input": "0"}, {"name": "rpi_volt", "in0_lcrit_alarm": "1"})):
                d = server.HWMON / f"hwmon{i}"
                d.mkdir(parents=True)
                for name, text in files.items():
                    (d / name).write_text(text + "\n")
            self.assertEqual(server.read_board(), {"temp": 55.65, "fan": 0, "low_voltage": True})
            (server.HWMON / "hwmon1" / "name").write_text("other")
            self.assertIsNone(server.read_board()["fan"], "no fan connected")
        finally:
            server.HWMON = real

    def test_halow_is_not_mixed_with_the_pis_own_wifi(self):
        def run(**cfg):
            a = server.App()                   # not running
            a.cfg = server.clean({"demo": True, **cfg}, server.DEFAULTS)
            tree, ifaces = demo.frame(1162)
            ifaces[0]["stations"] = [{"mac": "aa", "dbm": -60}]
            a.finish(1162, a.cfg, links.summarise(a.mav.read(tree, 1, 1162), a.cfg), ifaces, None)
            return a.state["links"]["wifi"], a.history[-1]["wifi"], a.radio_settings(a.cfg, a.state["links"]["wifi"], None)["wifi_freq"]

        normal, measured, freq = run()
        self.assertTrue(normal["fresh"] and measured is not None and freq == normal["freq"])
        wifi, measured, freq = run(wifi={"freq": 915})
        self.assertTrue(wifi["other"] and not wifi["fresh"] and wifi["stations"])
        self.assertEqual((wifi["dbm"], measured, freq), (None, None, 915))
        wifi, measured, freq = run(wifi={"freq": 915}, wifi_iface=normal["iface"])      # a HaLow card in the Pi
        self.assertTrue(wifi["fresh"] and measured is not None and freq == 915)

    def test_recording_keeps_settings(self):
        a = server.App()                       # not running, so each row is made here
        a.cfg = server.clean({"demo": True, "telem": {"freq": 433.9, "tx": 17}, "fade": 12}, server.DEFAULTS)

        def step(t):
            tree, ifaces = demo.frame(t)
            ifaces[0]["freq"] = 2462           # the real channel differs from the 2437 typed in Setup
            a.finish(t, a.cfg, links.summarise(a.mav.read(tree, 1, t), a.cfg), ifaces, None)

        a.start()
        path = server.DATA / "logs" / a.rec["name"]
        step(1000)
        a.cfg = server.clean({"telem": {"tx": 10}}, a.cfg)      # changed during the flight
        step(1001)
        a.stop()
        rows = list(csv.DictReader(io.StringIO(path.read_text())))
        path.unlink()
        self.assertEqual([float(r["telem_tx"]) for r in rows], [17, 10])
        self.assertEqual((float(rows[0]["telem_freq"]), float(rows[0]["fade"]), rows[0]["rc_scale"]), (433.9, 12, "crsf"))
        self.assertEqual(float(rows[0]["wifi_freq"]), 2462)
        for k in ("telem", "rc", "wifi", "video"):
            for f in ("freq", "tx", "gt", "gr", "loss", "sens"):
                self.assertTrue(rows[0][f"{k}_{f}"], f"{k}_{f}")

    def test_hanging_wifi_tool_does_not_slow_recording(self):
        def slow_iw(*args):
            if "survey" in args:
                time.sleep(2)
                return None
            return IW_STA if "station" in args else IW_DEV

        real, server.iw = server.iw, slow_iw
        try:
            a = server.App()
            a.mavlink_tree = lambda cfg: (demo.frame(time.time())[0], None)
            threading.Thread(target=a.run, daemon=True).start()
            time.sleep(4)
            times = [r["t"] for r in a.history]
            self.assertGreaterEqual(len(times), 6)
            self.assertLess(max(b - a for a, b in zip(times, times[1:])), 1.2)
            self.assertEqual(a.state["links"]["wifi"]["dbm"], -58)
            self.assertEqual(a.noise["wlan0"], (float("inf"), None), "a question that hung is not repeated")
        finally:
            server.iw = real

    def test_places_and_relay(self):
        c = server.clean({"relay": {"pos": [18.8, 98.99], "link": "rc", "aim": "fixed", "azimuth": 90}, "plan": [18.81, 99], "telem": {"aim": "track"}}, server.DEFAULTS)
        self.assertEqual((c["relay"]["pos"], c["relay"]["link"], c["relay"]["azimuth"]), ([18.8, 98.99], "rc", 90))
        self.assertEqual((c["relay"]["height"], c["telem"]["aim"], c["telem"]["freq"]), (10, "track", 915), "other fields stay")
        self.assertIsNone(server.DEFAULTS["relay"]["pos"], "defaults are not changed")
        self.assertIsNone(server.clean({"relay": {"pos": None}, "plan": None}, c)["relay"]["pos"])
        for bad in ({"relay": {"pos": [95, 0]}}, {"plan": ["x", 1]}, {"rc": {"aim": "up"}}, {"relay": {"link": "x"}}, {"rc": {"azimuth": 400}}, {"rc": {"beam": 0}}, {"plan_height": 0}):
            with self.assertRaises(ValueError, msg=str(bad)):
                server.clean(bad, server.DEFAULTS)
        a = server.App()
        a.cfg = {**c, "demo": True}
        a.start()
        path = server.DATA / "logs" / a.rec["name"]
        tree, ifaces = demo.frame(1000)
        a.finish(1000, a.cfg, links.summarise(a.mav.read(tree, 1, 1000), a.cfg), ifaces, None)
        a.stop()
        row = list(csv.DictReader(io.StringIO(path.read_text())))[0]
        path.unlink()
        self.assertEqual((row["relay_link"], row["relay_lat"], row["telem_aim"], row["ground_lat"]), ("rc", "18.8", "track", "18.7883"))

    def test_rejects(self):
        self.assertEqual(self.call("/api/settings", {"telem": {"freq": -1}})[0], 400)
        self.assertEqual(self.call("/api/settings", {"telem": {"freq": "nan"}})[0], 400)
        self.assertEqual(self.call("/api/settings", {"rc_scale": "x"})[0], 400)
        self.assertEqual(self.call("/api/settings", {"demo": True}, "text/plain")[0], 415)
        for p in ("/../server.py", "/..%2fserver.py", "/api/logs/../settings.json", "/static/x", "/api/tile/14/99999/1.png"):
            self.assertIn(self.call(p)[0], (404, 502), p)


if __name__ == "__main__":
    unittest.main()
