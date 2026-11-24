#!/usr/bin/env python3
"""Menyiapkan ArduPlane SITL ke keadaan awal yang setara untuk setiap run:
unggah misi koridor, arm, mode AUTO, lalu tunggu hingga wahana MELEWATI titik
kerja pertama (E = 2 km) sehingga jendela 60 s selalu berada pada segmen jelajah
(Subbab 2.2.1). Memerlukan pymavlink (pip install pymavlink) — dijalankan di PC.

    python3 sitl_prepare.py --connect tcp:127.0.0.1:5760 \
        --mission config/mission_corridor.waypoints --start-after-wp 3 --out runs/x

Perilaku SITL yang ditangani (teruji pada ArduPlane 4.4.0, project/uav/sitl/start_mission.py):
* Penangan protokol misi belum siap ±15–20 s setelah boot walaupun HEARTBEAT
  sudah mengalir → MISSION_COUNT diulang sampai SITL meminta item.
* target_component pymavlink tetap 0 setelah wait_heartbeat → diisi 1 (autopilot).
* Pemeriksaan pra-arm SITL (kalibrasi akselerometer dsb.) tidak bermakna tanpa
  perangkat keras → ARMING_CHECK=0, seperti autotest ArduPilot.
* Arm baru dicoba setelah EKF memakai GPS ("EKF3 IMU0 is using GPS"), agar
  lepas landas AUTO tidak dimulai tanpa estimasi posisi.
* Port SERIAL0 tidak mengalirkan MISSION_CURRENT/GLOBAL_POSITION_INT tanpa
  permintaan → REQUEST_DATA_STREAM 4 Hz pada koneksi ini saja (SERIAL1 milik
  adapter tidak tersentuh).
"""
import argparse
import json
import math
import os
import sys
import time

from pymavlink import mavutil, mavwp

R_EARTH = 6378137.0


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def upload_mission(m, ld, retries=8, request_timeout=5):
    """MISSION_COUNT diulang hingga SITL meminta item (penangan misi siap)."""
    n = ld.count()
    for attempt in range(1, retries + 1):
        m.mav.mission_count_send(m.target_system, m.target_component, n)
        sent, stalled = set(), False
        while len(sent) < n:
            msg = m.recv_match(type=["MISSION_REQUEST", "MISSION_REQUEST_INT"], blocking=True, timeout=request_timeout)
            if msg is None:
                stalled = True
                break
            wp = ld.wp(msg.seq)
            wp.target_system, wp.target_component = m.target_system, m.target_component
            m.mav.send(wp)
            sent.add(msg.seq)
        if stalled:
            log(f"unggah misi {attempt}/{retries}: belum ada MISSION_REQUEST, ulangi")
            continue
        ack = m.recv_match(type="MISSION_ACK", blocking=True, timeout=request_timeout)
        if ack is not None and ack.type == mavutil.mavlink.MAV_MISSION_ACCEPTED:
            log(f"misi diterima: {n} item")
            return n
        log(f"unggah misi {attempt}/{retries}: tidak diterima ({ack}), ulangi")
    sys.exit("unggah misi gagal")


def set_param(m, name, value, timeout=5):
    m.mav.param_set_send(m.target_system, m.target_component, name.encode(), float(value),
                         mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
    t_end = time.time() + timeout
    while time.time() < t_end:
        pv = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=1)
        if pv and pv.param_id.strip("\x00") == name:
            return pv.param_value
    return None


def command_ack(m, cmd, params, timeout=2):
    m.mav.command_long_send(m.target_system, m.target_component, cmd, 0, *params)
    t_end = time.time() + timeout
    while time.time() < t_end:
        ack = m.recv_match(type="COMMAND_ACK", blocking=True, timeout=0.5)
        if ack and ack.command == cmd:
            return ack.result
    return None


def wait_ekf_gps(m, timeout_s):
    """Tunggu STATUSTEXT 'is using GPS'; batas waktu → lanjut dengan peringatan."""
    t_end = time.time() + timeout_s
    while time.time() < t_end:
        st = m.recv_match(type="STATUSTEXT", blocking=True, timeout=1)
        if st and "using GPS" in st.text:
            log(f"EKF siap: {st.text}")
            return True
    log(f"peringatan: tidak ada 'using GPS' dalam {timeout_s} s")
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--connect", default="tcp:127.0.0.1:5760")
    ap.add_argument("--mission", required=True)
    ap.add_argument("--start-after-wp", type=int, default=3)
    ap.add_argument("--timeout-s", type=float, default=400)
    ap.add_argument("--gcs-lat", type=float, default=None, help="posisi GCS; default = titik home misi")
    ap.add_argument("--gcs-lon", type=float, default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t_begin = time.time()
    m = None
    t_end = time.time() + 60
    while m is None:  # SITL baru dijalankan: port TCP mungkin belum terbuka
        try:
            m = mavutil.mavlink_connection(a.connect, source_system=250, autoreconnect=False)
        except OSError:
            if time.time() > t_end:
                raise
            time.sleep(0.5)
    m.wait_heartbeat(timeout=60)
    m.target_component = mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1
    log(f"HEARTBEAT sysid={m.target_system} compid={m.target_component}")
    m.mav.request_data_stream_send(m.target_system, m.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 4, 1)

    ld = mavwp.MAVWPLoader()
    ld.load(a.mission)
    n_items = upload_mission(m, ld)
    if set_param(m, "ARMING_CHECK", 0) != 0:
        log("peringatan: ARMING_CHECK=0 tidak terkonfirmasi")
    wait_ekf_gps(m, 90)

    # Arm, lalu AUTO — keduanya harus dibalas MAV_RESULT_ACCEPTED
    t_end = time.time() + 60
    while command_ack(m, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1, 0, 0, 0, 0, 0, 0)) != 0:
        if time.time() > t_end:
            sys.exit("arm gagal")
        time.sleep(1)
    log("armed")
    mode_id = m.mode_mapping()["AUTO"]
    t_end = time.time() + 20
    while command_ack(m, mavutil.mavlink.MAV_CMD_DO_SET_MODE,
                      (mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mode_id, 0, 0, 0, 0, 0)) != 0:
        if time.time() > t_end:
            sys.exit("mode AUTO gagal")
        time.sleep(1)
    log("AUTO")

    t0, seq = time.time(), 0
    while seq <= a.start_after_wp:
        msg = m.recv_match(type="MISSION_CURRENT", blocking=True, timeout=5)
        if msg and msg.seq != seq:
            seq = msg.seq
            log(f"MISSION_CURRENT {seq}")
        if time.time() - t0 > a.timeout_s:
            sys.exit(f"tidak mencapai WP>{a.start_after_wp} dalam {a.timeout_s} s")
    hb = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
    pos = m.recv_match(type="GLOBAL_POSITION_INT", blocking=True, timeout=5)
    # Jarak horizontal dari GCS tetap (Subbab 2.2.1): r = sqrt(E^2 + N^2), proyeksi lokal
    home = ld.wp(0)
    glat = a.gcs_lat if a.gcs_lat is not None else home.x
    glon = a.gcs_lon if a.gcs_lon is not None else home.y
    e_km = n_km = r_km = None
    if pos:
        lat, lon = pos.lat / 1e7, pos.lon / 1e7
        n_km = math.radians(lat - glat) * R_EARTH / 1e3
        e_km = math.radians(lon - glon) * R_EARTH * math.cos(math.radians(glat)) / 1e3
        r_km = math.hypot(e_km, n_km)
    os.makedirs(a.out, exist_ok=True)
    info = {"ready_monotonic_ns": time.monotonic_ns(), "prepare_s": round(time.time() - t_begin, 1),
            "mission_items": n_items, "mission_current": seq,
            "mode": mavutil.mode_string_v10(hb) if hb else None,
            "armed": bool(hb.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED) if hb else None,
            "lat": pos.lat / 1e7 if pos else None, "lon": pos.lon / 1e7 if pos else None,
            "rel_alt_m": pos.relative_alt / 1e3 if pos else None,
            "ground_speed_mps": math.hypot(pos.vx, pos.vy) / 100 if pos else None,
            "e_km": e_km, "n_km": n_km, "r_km": r_km}
    json.dump(info, open(os.path.join(a.out, "sitl_ready.json"), "w"), indent=1)
    print(json.dumps(info))


if __name__ == "__main__":
    main()
