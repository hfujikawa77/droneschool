#!/usr/bin/env python3
"""RDK X5 status extension for BlueOS (2026-12-15).

Shows what BlueOS (built for the Raspberry Pi) cannot: the D-Robotics RDK X5's BPU (load, clock, temperature, which
processes use it), CPU/DDR/GPU, temperatures with throttling trip points, and the rover's own systemd services.
Read-only: everything comes from /sys and /proc (container runs with --pid=host and /sys bound read-only).
Python standard library only.
"""
import json
import os
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.0.2"
PORT = int(os.environ.get("PORT", "9135"))
SERVICES = [s for s in os.environ.get(
    "RDK_SERVICES", "gs130wi-camera,rover-obstacles,vio-fc,foxglove-bridge").split(",") if s]
HISTORY_S = 300
HERE = Path(__file__).resolve().parent

BPU = Path("/sys/devices/system/bpu")
BPU0 = BPU / "bpu0"
BPU_FREQ = BPU0 / "devfreq" / "3a000000.bpu"
GPU_FREQ = Path("/sys/class/devfreq/3c000000.gc8000")
DDR_FREQ = Path("/sys/class/devfreq/soc:ddrc-freq")
CGROUP = Path("/sys/fs/cgroup/system.slice")

REGISTER = {
    "name": "RDK X5",
    "description": "D-Robotics RDK X5 status: BPU load, clock and temperature, CPU/DDR, rover services.",
    "icon": "mdi-chip",
    "company": "rover-remote",
    "version": VERSION,
    "webpage": "",
    "api": "/api/status",
    "works_in_relative_paths": True,
}


def read(path, default=None):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return default


def read_int(path, default=None):
    v = read(path)
    try:
        return int(v.split()[0]) if v else default
    except ValueError:
        return default


def find_pvt():
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        if read(h / "name") == "pvt":
            return h
    return None


PVT = find_pvt()


def temperatures():
    """Names as in the vendor tool /usr/bin/hrut_somstatus: pvt temp1 = DDR, temp2 = BPU, temp3 = CPU."""
    out = {}
    if PVT:
        for key, f in (("ddr", "temp1_input"), ("bpu", "temp2_input"), ("cpu", "temp3_input")):
            v = read_int(PVT / f)
            out[key] = None if v is None else round(v / 1000.0, 1)
    return out


def trip_points():
    trips = {}
    for z in Path("/sys/class/thermal").glob("thermal_zone*"):
        name = (read(z / "type") or z.name).replace("thermal-", "")
        pts = []
        for t in sorted(z.glob("trip_point_*_temp")):
            kind = read(str(t).replace("_temp", "_type"))
            temp = read_int(t)
            if temp is not None:
                pts.append({"type": kind, "temp": temp / 1000.0})
        trips[name] = pts
    return trips


TRIPS = trip_points()


def pid_name(pid):
    comm = read(f"/proc/{pid}/comm")
    if not comm:
        return None
    raw = read(f"/proc/{pid}/cmdline") or ""
    exe = raw.split("\0")[0] if raw else ""
    return {"pid": pid, "name": comm, "exe": os.path.basename(exe) or comm}


def bpu_users():
    """/sys/devices/system/bpu/bpu0/users: '*User via BPU Core(0)*\\nuser\\t\\tratio\\n5335\\t\\t40'."""
    users = []
    txt = read(BPU0 / "users") or ""
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit():
            info = pid_name(int(parts[0])) or {"pid": int(parts[0]), "name": "?", "exe": "?"}
            info["ratio"] = int(parts[1]) if parts[1].isdigit() else None
            users.append(info)
    return users


def bpu():
    f = lambda n: read_int(BPU_FREQ / n)  # noqa: E731
    avail = read(BPU_FREQ / "available_frequencies") or ""
    return {
        "load": read_int(BPU0 / "ratio"),
        "cores": read_int(BPU / "core_num"),
        "freq_mhz": None if f("cur_freq") is None else round(f("cur_freq") / 1e6),
        "min_mhz": None if f("min_freq") is None else round(f("min_freq") / 1e6),
        "max_mhz": None if f("max_freq") is None else round(f("max_freq") / 1e6),
        "available_mhz": [round(int(x) / 1e6) for x in avail.split() if x.isdigit()],
        "governor": read(BPU_FREQ / "governor"),
        "powered": read_int(BPU0 / "power_enable") == 1,
        "power_level": read_int(BPU0 / "power_level"),
        "queue": read_int(BPU0 / "queue"),
        "users": bpu_users(),
    }


class CpuLoad:
    def __init__(self):
        self.prev = self._sample()

    @staticmethod
    def _sample():
        out = {}
        for line in (read("/proc/stat") or "").splitlines():
            if line.startswith("cpu"):
                p = line.split()
                vals = [int(x) for x in p[1:9]]
                idle = vals[3] + vals[4]
                out[p[0]] = (sum(vals), idle)
        return out

    def update(self):
        cur = self._sample()
        load = {}
        for k, (tot, idle) in cur.items():
            if k in self.prev:
                dt, di = tot - self.prev[k][0], idle - self.prev[k][1]
                load[k] = round(100.0 * (dt - di) / dt, 1) if dt > 0 else 0.0
        self.prev = cur
        return load


def cpu(load):
    cores = []
    for c in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*"), key=lambda p: int(p.name[3:])):
        freq = read_int(c / "cpufreq" / "scaling_cur_freq")
        cores.append({"name": c.name, "load": load.get(c.name), "freq_mhz": None if freq is None else round(freq / 1000)})
    gov = read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    mx = read_int("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    la = (read("/proc/loadavg") or "0 0 0").split()[:3]
    return {"load": load.get("cpu"), "cores": cores, "governor": gov,
            "max_mhz": None if mx is None else round(mx / 1000), "loadavg": [float(x) for x in la]}


def memory():
    info = {}
    for line in (read("/proc/meminfo") or "").splitlines():
        k, _, v = line.partition(":")
        info[k] = int(v.split()[0]) if v.split() else 0
    total, avail = info.get("MemTotal", 0), info.get("MemAvailable", 0)
    return {"total_mb": round(total / 1024), "used_mb": round((total - avail) / 1024),
            "used_pct": round(100.0 * (total - avail) / total, 1) if total else None}


def devfreq_mhz(path):
    v = read_int(path / "cur_freq")
    return None if v is None else round(v / 1e6)


class Services:
    """Rover systemd services, from cgroup v2 (no D-Bus needed): running, CPU cores used, memory."""

    def __init__(self):
        self.prev = {}

    def update(self, dt):
        out = []
        for name in SERVICES:
            cg = CGROUP / f"{name}.service"
            procs = read(cg / "cgroup.procs")
            running = bool(procs)
            usage = None
            for line in (read(cg / "cpu.stat") or "").splitlines():
                if line.startswith("usage_usec"):
                    usage = int(line.split()[1])
            cores = None
            if usage is not None and name in self.prev and dt > 0:
                cores = round(max(0, usage - self.prev[name]) / 1e6 / dt, 2)
            if usage is not None:
                self.prev[name] = usage
            mem = read_int(cg / "memory.current")
            out.append({"name": name, "running": running, "procs": len(procs.split()) if procs else 0,
                        "cpu_cores": cores if running else None,
                        "memory_mb": None if mem is None or not running else round(mem / 1048576)})
        return out


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.cpu_load = CpuLoad()
        self.services = Services()
        self.history = deque(maxlen=HISTORY_S)
        self.status = {}
        self.last = time.monotonic()
        self.samples = 0

    def run(self):
        while True:
            try:
                self.sample()
            except Exception as error:  # keep sampling whatever happens
                with self.lock:
                    self.status = {"error": repr(error), "time": time.time()}
            time.sleep(1.0)

    def sample(self):
        now = time.monotonic()
        dt, self.last = now - self.last, now
        load = self.cpu_load.update()
        temps = temperatures()
        b = bpu()
        status = {
            "time": time.time(),
            # Docker masks /sys/firmware inside containers, so the model file is bound to /host/model
            "model": (read("/host/model") or read("/sys/firmware/devicetree/base/model") or "").rstrip("\x00"),
            "uptime_s": int(float((read("/proc/uptime") or "0").split()[0])),
            "temperatures": temps,
            "trips": TRIPS,
            "bpu": b,
            "cpu": cpu(load),
            "gpu_mhz": devfreq_mhz(GPU_FREQ),
            "ddr_mhz": devfreq_mhz(DDR_FREQ),
            "memory": memory(),
            "services": self.services.update(dt),
            "version": VERSION,
        }
        point = {"t": round(status["time"], 1), "bpu_load": b["load"], "bpu_temp": temps.get("bpu"),
                 "cpu_load": status["cpu"]["load"], "cpu_temp": temps.get("cpu")}
        with self.lock:
            self.status = status
            if self.samples:  # the first CPU/service sample has no previous reading to diff against
                self.history.append(point)
            self.samples += 1

    def get(self, history=False):
        with self.lock:
            return list(self.history) if history else dict(self.status)


SAMPLER = Sampler()


class Handler(BaseHTTPRequestHandler):
    server_version = f"rdkx5-ext/{VERSION}"

    def log_message(self, fmt, *args):  # quiet: BlueOS polls every second
        pass

    def send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/register_service":
            self.send(200, json.dumps(REGISTER, indent=2), "application/json")
        elif path == "/api/status":
            self.send(200, json.dumps(SAMPLER.get()), "application/json")
        elif path == "/api/history":
            self.send(200, json.dumps(SAMPLER.get(history=True)), "application/json")
        else:
            self.send(404, json.dumps({"detail": "not found"}), "application/json")


if __name__ == "__main__":
    SAMPLER.start()
    print(f"RDK X5 extension {VERSION} on :{PORT}, services {SERVICES}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
