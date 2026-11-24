#!/usr/bin/env python3
"""Membuat berkas misi koridor (QGC WPL 110) sesuai Subbab 2.2.1:
enam titik kerja (E,N) km = (2,0), (4,0), …, (12,0) relatif GCS, ketinggian
100 m, ditambah lepas landas, titik transisi, dan RTL (tidak dihitung sebagai
titik kerja). Konversi E/N → lat/lon memakai pendekatan bumi bulat lokal.

    python3 python/make_mission.py --home -7.7713,110.3775,100 > config/mission_corridor.waypoints
"""
import argparse
import math

MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_TAKEOFF, MAV_CMD_NAV_RETURN_TO_LAUNCH = 16, 22, 20
FRAME_GLOBAL, FRAME_REL_ALT = 0, 3


def en_to_ll(lat0, lon0, e_m, n_m):
    lat = lat0 + n_m / 111320.0
    lon = lon0 + e_m / (111320.0 * math.cos(math.radians(lat0)))
    return lat, lon


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", default="-7.7713,110.3775,100")
    ap.add_argument("--alt", type=float, default=100.0)
    ap.add_argument("--work-km", default="2,4,6,8,10,12")
    a = ap.parse_args()
    lat0, lon0, alt0 = map(float, a.home.split(","))
    rows = [(0, 1, FRAME_GLOBAL, MAV_CMD_NAV_WAYPOINT, 0, 0, 0, 0, lat0, lon0, alt0, 1)]
    rows.append((1, 0, FRAME_REL_ALT, MAV_CMD_NAV_TAKEOFF, 15, 0, 0, 0, 0, 0, a.alt, 1))
    lat, lon = en_to_ll(lat0, lon0, 800, 0)  # transisi menuju koridor
    rows.append((2, 0, FRAME_REL_ALT, MAV_CMD_NAV_WAYPOINT, 0, 0, 0, 0, lat, lon, a.alt, 1))
    for i, km in enumerate(map(float, a.work_km.split(","))):
        lat, lon = en_to_ll(lat0, lon0, km * 1000, 0)
        rows.append((3 + i, 0, FRAME_REL_ALT, MAV_CMD_NAV_WAYPOINT, 0, 0, 0, 0, lat, lon, a.alt, 1))
    rows.append((len(rows), 0, FRAME_REL_ALT, MAV_CMD_NAV_RETURN_TO_LAUNCH, 0, 0, 0, 0, 0, 0, 0, 1))
    print("QGC WPL 110")
    for r in rows:
        print("\t".join(f"{v:.8f}" if isinstance(v, float) else str(v) for v in r))


if __name__ == "__main__":
    main()
