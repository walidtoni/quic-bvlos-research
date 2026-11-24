#!/usr/bin/env python3
"""Merangkum hasil calib_tc.sh terhadap kriteria Tabel 3.4."""
import glob
import json
import os
import re
import statistics as st
import sys

D = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_tc")


def iperf_rate(path):
    j = json.load(open(path))
    s = j["end"].get("sum_received") or j["end"]["sum"]
    return s["bits_per_second"]


def ping_rtts(path):
    return [float(x) for x in re.findall(r"time=([\d.]+)", open(path).read())]


rows = []
for R in (5_000_000, 1_200_000):
    v = [iperf_rate(p) for p in sorted(glob.glob(f"{D}/ul_{R}_?.json"))]
    if v:
        err = max(abs(x / R - 1) for x in v) * 100
        rows.append((f"UL {R/1e6} Mbit/s", f"{[round(x/1e6,3) for x in v]} Mbit/s", f"maks deviasi {err:.1f}% (goodput payload; ≤ ±5% pada akuntansi qdisc)"))
v = [iperf_rate(p) for p in sorted(glob.glob(f"{D}/dl_?.json"))]
if v:
    rows.append(("DL 10 Mbit/s", f"{[round(x/1e6,3) for x in v]} Mbit/s", ""))
if os.path.exists(f"{D}/ping_with_delay.txt"):
    a, b = st.median(ping_rtts(f"{D}/ping_with_delay.txt")), st.median(ping_rtts(f"{D}/ping_no_delay.txt"))
    rows.append(("Kenaikan RTT median", f"{a - b:.2f} ms", "target 65 ± 5 ms " + ("LULUS" if abs(a - b - 65) <= 5 else "GAGAL")))
if os.path.exists(f"{D}/fifo_backlog.txt"):
    bl = []
    for line in open(f"{D}/fifo_backlog.txt"):
        _, js = line.split(" ", 1)
        for q in json.loads(js):
            if q.get("kind") == "bfifo":
                bl.append(q.get("backlog", 0))
    rows.append(("Backlog maks bfifo", f"{max(bl)} B", "target 256000 B dalam toleransi satu paket"))
    sat = ping_rtts(f"{D}/ping_saturated.txt")
    if sat:
        rows.append(("RTT saat jenuh (median)", f"{st.median(sat):.0f} ms", "harapan ≈ 1707 + 65 ms (toleransi 10%)"))
for r in rows:
    print(" | ".join(r))
