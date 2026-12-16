#!/usr/bin/env python3
"""Make obstacles JSON (for stereo_obstacle_bridge.py --source sim and run_avoid_demo.py) from
  - a KML of round posts, or
  - --sitl-posts: ArduPilot SITL's own post grid (libraries/SITL/SITL.cpp: 20 x 20 posts, radius 1 m,
    10 m apart, at post_origin 51.8752066,14.6487830 + (x*10+3 north, y*10+2 east), x, y = -10..9).
    This is the field the SITL rangefinder / lidar sees and MAVProxy draws from /tmp/post-locations.scr.

Each Placemark polygon becomes a circle: centre = mean of its points, radius = farthest point.
Coordinates become north / east metres from the start point (= where the rover starts, the EKF origin).

  python3 kml_to_obstacles.py --sitl-posts --start 51.8752066,14.6487840 -o obstacles_cc02_posts.json
  python3 kml_to_obstacles.py sitl-posts.kml --start 51.8752066,14.6487840 -o posts_from_kml.json
"""
import argparse
import json
import math
import re
import xml.etree.ElementTree as ET

NS = {"k": "http://www.opengis.net/kml/2.2"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kml", nargs="?", help="KML file (not needed with --sitl-posts)")
    p.add_argument("--sitl-posts", action="store_true", help="use ArduPilot SITL's built-in post grid")
    p.add_argument("--goal", help="goal north,east [m] written into the file (default: 40 m north)")
    p.add_argument("--start", required=True, help="lat,lon of the rover start point")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--source", default="", help="text for the _comment field")
    args = p.parse_args()

    lat0, lon0 = (float(x) for x in args.start.split(",")[:2])
    m_per_deg_n = 111320.0
    m_per_deg_e = 111320.0 * math.cos(math.radians(lat0))
    obstacles = []
    if args.sitl_posts:
        olat, olon = 51.8752066, 14.6487830                   # SITL.cpp post_origin
        on = (olat - lat0) * m_per_deg_n
        oe = (olon - lon0) * m_per_deg_e
        for x in range(-10, 10):
            for y in range(-10, 10):
                obstacles.append({"name": f"Post {x * 10 + 3:+d}N{y * 10 + 2:+d}E", "type": "circle",
                                  "n": round(on + x * 10 + 3, 2), "e": round(oe + y * 10 + 2, 2), "r": 1.0})
    elif not args.kml:
        p.error("give a KML file or --sitl-posts")
    for pm in ([] if args.sitl_posts else ET.parse(args.kml).getroot().iter("{%s}Placemark" % NS["k"])):
        name = pm.findtext("k:name", default=f"post {len(obstacles) + 1}", namespaces=NS)
        coords = pm.findtext(".//k:coordinates", namespaces=NS)
        if not coords:
            continue
        pts = [tuple(float(v) for v in c.split(",")[:2]) for c in coords.split()]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]                                   # closed ring: last point repeats the first
        ne = [((lat - lat0) * m_per_deg_n, (lon - lon0) * m_per_deg_e) for lon, lat in pts]
        cn = sum(n for n, _ in ne) / len(ne)
        ce = sum(e for _, e in ne) / len(ne)
        r = max(math.hypot(n - cn, e - ce) for n, e in ne)
        obstacles.append({"name": re.sub(r"\s+", " ", name).strip(), "type": "circle",
                          "n": round(cn, 2), "e": round(ce, 2), "r": round(r, 2)})
    src = args.source or ("ArduPilot SITL built-in post grid (libraries/SITL/SITL.cpp)" if args.sitl_posts else args.kml)
    comment = (f"{len(obstacles)} posts from {src}. "
               f"Coordinates are north n / east e [m] from the start point {lat0},{lon0} (EKF origin).")
    data = {"_comment": comment, "start": [lat0, lon0]}
    if args.goal:
        data["goal"] = [float(v) for v in args.goal.split(",")]
    data["obstacles"] = obstacles
    with open(args.out, "w") as f:
        json.dump(data, f, indent=1)
    near = sorted((o for o in obstacles if abs(o["e"]) < 12 and -5 < o["n"] < 50), key=lambda o: o["n"])
    print(f"{len(obstacles)} obstacles -> {args.out}")
    print("near the 40 m north track:", ", ".join(f"{o['name']} ({o['n']:+.1f} N, {o['e']:+.1f} E)" for o in near))


if __name__ == "__main__":
    main()
