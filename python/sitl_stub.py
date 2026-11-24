#!/usr/bin/env python3
"""Stub ArduPlane SITL untuk PENGEMBANGAN dan uji instrumentasi (bukan data utama).

Meniru perilaku yang dibutuhkan testbed:
* HEARTBEAT 1 Hz dan GLOBAL_POSITION_INT pada laju yang diminta
  (MAV_CMD_SET_MESSAGE_INTERVAL), posisi bergerak 20 m/s sepanjang koridor
  E = 2→12 km (N = 0) relatif GCS, ketinggian 100 m.
* COMMAND_LONG: 511 → ACCEPTED; ID lain → MAV_RESULT_UNSUPPORTED setelah
  tunda pemrosesan `--proc-ms`.
* Injeksi gangguan untuk kalibrasi korelasi (Tabel 3.4 "Korelasi perintah"):
  ACK duplikat, ACK terlambat, ACK hilang, dan ACK dengan endpoint salah.

    python3 sitl_stub.py --port 5762 --dup-rate 0.02 --late-rate 0.02 --late-ms 2500
"""
import argparse
import heapq
import math
import random
import selectors
import socket
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tb import mavlite as mv  # noqa: E402

LAT0, LON0 = -7.7713, 110.3775  # titik GCS (contoh: Yogyakarta)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5762)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--proc-ms", type=float, default=1.0)
    ap.add_argument("--dup-rate", type=float, default=0.0)
    ap.add_argument("--late-rate", type=float, default=0.0)
    ap.add_argument("--late-ms", type=float, default=2500.0)
    ap.add_argument("--drop-rate", type=float, default=0.0)
    ap.add_argument("--wrong-target-rate", type=float, default=0.0)
    ap.add_argument("--supported", default="400,176,511", help="command_id yang dibalas ACCEPTED")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    supported = {int(x) for x in a.supported.split(",") if x}

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.host, a.port))
    srv.listen(4)
    sel = selectors.DefaultSelector()
    sel.register(srv, selectors.EVENT_READ, "srv")
    clients = {}
    t_boot = time.monotonic()
    seq = 0
    gpi_interval = 1.0
    next_gpi = next_hb = time.monotonic()
    timers = []  # (t, n, sock, bytes)
    n = 0

    def send(sock, msgid, payload, sysid=1, compid=1):
        nonlocal seq
        seq = (seq + 1) & 0xFF
        try:
            sock.sendall(mv.pack(seq, sysid, compid, msgid, payload))
        except OSError:
            pass

    while True:
        now = time.monotonic()
        tmo = min(next_gpi, next_hb, timers[0][0] if timers else now + 0.05) - now
        for key, _ in sel.select(timeout=max(0.0, min(tmo, 0.05))):
            if key.data == "srv":
                c, _ = srv.accept()
                c.setblocking(False)
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                clients[c] = mv.Parser()
                sel.register(c, selectors.EVENT_READ, "cli")
                continue
            c = key.fileobj
            try:
                data = c.recv(65536)
            except OSError:
                data = b""
            if not data:
                sel.unregister(c)
                clients.pop(c, None)
                c.close()
                continue
            for f in clients[c].feed(data):
                if f.msgid != mv.MSG_COMMAND_LONG:
                    continue
                cl = f.command_long()
                cmd = cl["command"]
                if cmd == mv.MAV_CMD_SET_MESSAGE_INTERVAL and int(cl["params"][0]) == mv.MSG_GPI:
                    gpi_interval = cl["params"][1] / 1e6
                res = mv.MAV_RESULT_ACCEPTED if cmd in supported else mv.MAV_RESULT_UNSUPPORTED
                if rnd.random() < a.drop_rate:
                    continue
                tgt = f.sysid
                if rnd.random() < a.wrong_target_rate:
                    tgt = 77
                delay = a.proc_ms / 1e3
                if rnd.random() < a.late_rate:
                    delay = a.late_ms / 1e3
                payload = mv.command_ack(cmd, res, tgt, f.compid)
                n += 1
                heapq.heappush(timers, (time.monotonic() + delay, n, c, payload))
                if rnd.random() < a.dup_rate:
                    n += 1
                    heapq.heappush(timers, (time.monotonic() + delay + 0.05, n, c, payload))
        now = time.monotonic()
        while timers and timers[0][0] <= now:
            _, _, c, p = heapq.heappop(timers)
            if c in clients:
                send(c, mv.MSG_COMMAND_ACK, p)
        if now >= next_hb:
            next_hb += 1.0
            for c in list(clients):
                send(c, mv.MSG_HEARTBEAT, mv.heartbeat(mav_type=1, custom_mode=10))
        if now >= next_gpi:
            next_gpi += gpi_interval
            t = now - t_boot
            east = 2000.0 + (20.0 * t) % 10000.0
            lat = LAT0
            lon = LON0 + east / (111320.0 * math.cos(math.radians(LAT0)))
            p = mv.global_position_int(int(t * 1000) & 0xFFFFFFFF, int(lat * 1e7), int(lon * 1e7),
                                       100_000, 100_000, 2000, 0, 0, 9000)
            for c in list(clients):
                send(c, mv.MSG_GPI, p)


if __name__ == "__main__":
    main()
