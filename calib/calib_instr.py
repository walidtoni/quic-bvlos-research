#!/usr/bin/env python3
"""Tunda jalur instrumentasi Pi → PC (Tabel 3.4 "Jalur instrumentasi").
Jalankan di Pi saat instr_logger.py aktif di PC. RTT PING/PONG diukur dengan
jam Pi saja; tunda satu arah ditaksir RTT/2. Median, P95, dan kehilangan
dipakai sebagai batas ketidakpastian T_adapt.

    python3 calib/calib_instr.py --logger 10.10.0.1:15000 --n 600
"""
import argparse
import socket
import statistics
import time

ap = argparse.ArgumentParser()
ap.add_argument("--logger", default="10.10.0.1:15000")
ap.add_argument("--n", type=int, default=600)
ap.add_argument("--interval", type=float, default=0.2)
a = ap.parse_args()
h, p = a.logger.rsplit(":", 1)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(0.5)
rtt = []
lost = 0
for i in range(a.n):
    t = time.monotonic_ns()
    s.sendto(f"PING,{i},{t}".encode(), (h, int(p)))
    try:
        d, _ = s.recvfrom(1024)
        rtt.append((time.monotonic_ns() - t) / 1e6)
    except socket.timeout:
        lost += 1
    time.sleep(a.interval)
rtt.sort()
p95 = rtt[int(0.95 * len(rtt)) - 1] if rtt else float("nan")
print(f"n={a.n} hilang={lost} RTT median={statistics.median(rtt):.3f} ms P95={p95:.3f} ms "
      f"→ tunda satu arah ≈ {statistics.median(rtt)/2:.3f} ms (P95 {p95/2:.3f} ms)")
