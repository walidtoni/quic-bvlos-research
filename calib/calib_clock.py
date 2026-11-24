#!/usr/bin/env python3
"""Uji jam telemetri di PC (Tabel 3.4 "Clock telemetri"): sitl_stub → adapter →
penerima lokal, tanpa emulator dan tanpa Pi. Memeriksa cap ingress tidak mundur
dan overhead adapter (waktu terima penerima − cap ingress) median < 5 ms.

    python3 calib/calib_clock.py --seconds 30
"""
import argparse
import os
import socket
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
from tb import localframe as lf  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--seconds", type=float, default=30)
a = ap.parse_args()
out = os.path.join(ROOT, "calib", "out_clock")
os.makedirs(out, exist_ok=True)
stub = subprocess.Popen([sys.executable, "python/sitl_stub.py", "--port", "5799"], cwd=ROOT)
time.sleep(0.5)
rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
rx.bind(("127.0.0.1", 14699))
rx.settimeout(0.5)
adp = subprocess.Popen([sys.executable, "python/adapter.py", "--sitl", "tcp:127.0.0.1:5799", "--bind", "127.0.0.1:14698",
                        "--companion", "127.0.0.1:14699", "--run-id", "calib-clock", "--out", out,
                        "--duration-s", str(a.seconds + 2)], cwd=ROOT)
d, prev, back = [], 0, 0
t_end = time.time() + a.seconds
while time.time() < t_end:
    try:
        b, _ = rx.recvfrom(4096)
    except socket.timeout:
        continue
    t = time.monotonic_ns()
    typ, v = lf.decode(b)
    if typ == lf.TEL:
        d.append((t - v["ingress_ns"]) / 1e6)
        back += v["ingress_ns"] < prev
        prev = v["ingress_ns"]
adp.terminate()
stub.terminate()
med = statistics.median(d)
print(f"sampel={len(d)} ({len(d)/a.seconds:.2f} Hz) cap mundur={back} overhead median={med:.3f} ms maks={max(d):.3f} ms "
      f"→ {'LULUS' if back == 0 and med < 5 else 'GAGAL'}")
