#!/usr/bin/env python3
"""Memverifikasi daftar command_id probe pada ArduPlane SITL yang DIBEKUKAN
(Subbab 3.2.2): setiap ID harus dibalas COMMAND_ACK terminal
MAV_RESULT_UNSUPPORTED dalam 1 s, dan tidak mengubah mode/misi (dipantau dari
HEARTBEAT custom_mode dan base_mode). ID TIDAK diasumsikan aman hanya karena
berada di luar enum.

Rentang default 50000–51999 (di luar rentang MAV_CMD umum dan ArduPilot
31000–31999, 42000–43999). Hasil: daftar ID lulus + laporan semua kandidat.

    python3 verify_probe_ids.py --connect tcp:127.0.0.1:5763 --need 300 \
        --out config/probe_ids.txt --report calib/probe_ids_report.csv
"""
import argparse
import csv
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tb import mavlite as mv  # noqa: E402

EXCLUDE = [(0, 1000), (31000, 31999), (42000, 43999)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--connect", default="tcp:127.0.0.1:5763")
    ap.add_argument("--start", type=int, default=50000)
    ap.add_argument("--stop", type=int, default=51999)
    ap.add_argument("--need", type=int, default=300)
    ap.add_argument("--spare", type=int, default=20)
    ap.add_argument("--timeout-s", type=float, default=1.0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    a = ap.parse_args()
    host, port = a.connect[4:].rsplit(":", 1)
    s = socket.create_connection((host, int(port)), timeout=5)
    s.settimeout(0.05)
    p = mv.Parser()
    seq = 0
    state = {}

    def pump(dt):
        t_end = time.time() + dt
        frames = []
        while time.time() < t_end:
            try:
                d = s.recv(65536)
            except socket.timeout:
                continue
            for f in p.feed(d):
                if f.msgid == mv.MSG_HEARTBEAT and f.sysid == 1:
                    hb = f.heartbeat()
                    state["mode"] = (hb["custom_mode"], hb["base_mode"])
                frames.append(f)
        return frames

    pump(2.0)
    if "mode" not in state:
        sys.exit("tidak ada HEARTBEAT dari SITL")
    ok_ids = []
    os.makedirs(os.path.dirname(a.report) or ".", exist_ok=True)
    with open(a.report, "w", newline="") as fr:
        w = csv.writer(fr)
        w.writerow(["command_id", "result", "ack_ms", "mode_before", "mode_after", "verdict"])
        for cid in range(a.start, a.stop + 1):
            if any(lo <= cid <= hi for lo, hi in EXCLUDE):
                continue
            before = state["mode"]
            seq = (seq + 1) & 0xFF
            t = time.time()
            s.sendall(mv.pack(seq, 255, 190, mv.MSG_COMMAND_LONG, mv.command_long(cid, 1, 1)))
            res, ack_ms = None, None
            t_end = t + a.timeout_s
            while time.time() < t_end and res is None:
                for f in pump(0.02):
                    if f.msgid == mv.MSG_COMMAND_ACK and f.ack()["command"] == cid:
                        res, ack_ms = f.ack()["result"], (time.time() - t) * 1e3
            pump(0.05)
            after = state["mode"]
            verdict = "pass" if res == mv.MAV_RESULT_UNSUPPORTED and before == after else "fail"
            w.writerow([cid, res, f"{ack_ms:.1f}" if ack_ms else "", before, after, verdict])
            if verdict == "pass":
                ok_ids.append(cid)
            if len(ok_ids) >= a.need + a.spare:
                break
    if len(ok_ids) < a.need:
        sys.exit(f"hanya {len(ok_ids)} ID lulus < {a.need}: data utama 5 Hz BELUM boleh dimulai")
    with open(a.out, "w") as f:
        f.write(f"# {len(ok_ids)} ID terverifikasi UNSUPPORTED pada SITL yang dibekukan; {time.strftime('%Y-%m-%d %H:%M')}\n")
        f.write("\n".join(map(str, ok_ids)) + "\n")
    print(f"{len(ok_ids)} ID lulus → {a.out}")


if __name__ == "__main__":
    main()
