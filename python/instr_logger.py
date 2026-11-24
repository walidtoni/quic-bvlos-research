#!/usr/bin/env python3
"""Penerima jalur instrumentasi di PC (root ns, TANPA tc).

Setiap baris dari Pi (RATE dari companion tiap 200 ms, RES dari monitor tiap
1 s, PING untuk kalibrasi) diberi cap waktu TERIMA CLOCK_MONOTONIC PC. Waktu
terima ini — bukan jam Pi — yang dipakai untuk menyelaraskan laju sumber dan
sumber daya dengan perubahan kapasitas (T_adapt, Subbab 3.7.3). Jalur ini
TIDAK dipakai pengendali laju dan tidak membawa informasi kapasitas emulator.

Keluaran: rate_pc.csv, resources_pc.csv (kolom pertama pc_rx_ns)
"""
import argparse
import os
import socket
import time


def main():
    import signal, sys as _sys
    signal.signal(signal.SIGINT, lambda *_: _sys.exit(0))
    signal.signal(signal.SIGTERM, lambda *_: _sys.exit(0))
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="10.10.0.1:15000")
    ap.add_argument("--out", required=True)
    ap.add_argument("--duration-s", type=float, default=200)
    a = ap.parse_args()
    h, p = a.bind.rsplit(":", 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((h, int(p)))
    s.settimeout(0.2)
    os.makedirs(a.out, exist_ok=True)
    files = {}
    t_end = time.monotonic() + a.duration_s
    try:
        while time.monotonic() < t_end:
            try:
                data, src = s.recvfrom(65535)
            except socket.timeout:
                continue
            rx = time.monotonic_ns()
            line = data.decode(errors="replace")
            kind, _, rest = line.partition(",")
            if kind == "PING":  # kalibrasi tunda jalur instrumentasi: dipantulkan
                s.sendto(f"PONG,{rest},{rx}".encode(), src)
                continue
            _run, _, payload = rest.partition(",")
            name = {"RATE": "rate_pc.csv", "RES": "resources_pc.csv"}.get(kind)
            if not name:
                continue
            if name not in files:
                files[name] = open(os.path.join(a.out, name), "w")
                files[name].write("pc_rx_ns,payload\n")
            files[name].write(f'{rx},"{payload}"\n')
            files[name].flush()
    finally:
        for f in files.values():
            f.close()


if __name__ == "__main__":
    main()
