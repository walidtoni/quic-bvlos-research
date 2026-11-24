#!/usr/bin/env python3
"""Monitor sumber daya Raspberry Pi 4 (1 Hz, Subbab 3.6 indikator I5).

Mencatat: CPU total (dinormalisasi kapasitas 4 inti, 0–100%) dan per inti,
jumlah RSS proses companion + pipeline video (dapat menghitung halaman bersama
lebih dari sekali — dilaporkan sebagai keterbatasan), suhu SoC, dan
`vcgencmd get_throttled`. Baris yang sama dikirim ke `instr_logger.py` di PC
(jalur instrumentasi tanpa tc) agar diberi cap waktu terima PC.

Bit get_throttled: 0 undervoltage kini, 1 frekuensi dibatasi kini,
2 throttled kini, 3 batas suhu lunak kini; 16–19 = versi "pernah terjadi".

    python3 monitor.py --procs companion,encoder.py --out runs/x --instr 10.10.0.1:15000 --run-id x
"""
import argparse
import csv
import os
import socket
import subprocess
import time


def cpu_times():
    out = {}
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu"):
                p = line.split()
                vals = list(map(int, p[1:9]))
                idle = vals[3] + vals[4]
                out[p[0]] = (sum(vals), idle)
    return out


def rss_total(names):
    """RSS gabungan (I5) plus rincian per nama proses (diagnosis kebocoran memori)."""
    tot, pids, per = 0, [], {n: 0 for n in names}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="ignore")
            if any(n in cmd for n in names) and "monitor.py" not in cmd:
                for line in open(f"/proc/{pid}/status"):
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1]) * 1024
                        tot += kb
                        pids.append(pid)
                        per[next(n for n in names if n in cmd)] += kb
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return tot, len(pids), per


def temp_c():
    try:
        return int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000.0
    except (FileNotFoundError, ValueError):
        return float("nan")


def throttled():
    try:
        r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=1)
        return r.stdout.strip().split("=")[1]
    except (FileNotFoundError, IndexError, subprocess.TimeoutExpired):
        return ""


def main():
    import signal, sys as _sys
    signal.signal(signal.SIGINT, lambda *_: _sys.exit(0))
    signal.signal(signal.SIGTERM, lambda *_: _sys.exit(0))
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", default="companion,encoder.py")
    ap.add_argument("--out", required=True)
    ap.add_argument("--instr", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--duration-s", type=float, default=200)
    ap.add_argument("--hz", type=float, default=1.0)
    a = ap.parse_args()
    names = [x for x in a.procs.split(",") if x]
    os.makedirs(a.out, exist_ok=True)
    f = open(os.path.join(a.out, "resources.csv"), "w", newline="")
    w = csv.writer(f)
    prev = cpu_times()
    cores = sorted(k for k in prev if k != "cpu")
    w.writerow(["t_ns", "cpu_total_pct"] + [f"{c}_pct" for c in cores] + ["rss_bytes", "n_procs", "temp_c", "throttled"]
             + [f"rss_{n.replace('.py', '')}_bytes" for n in names])
    usock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM) if a.instr else None
    dst = (a.instr.rsplit(":", 1)[0], int(a.instr.rsplit(":", 1)[1])) if a.instr else None
    t_next = time.monotonic()
    t_end = t_next + a.duration_s
    try:
        while time.monotonic() < t_end:
            t_next += 1.0 / a.hz
            time.sleep(max(0, t_next - time.monotonic()))
            cur = cpu_times()

            def pct(k):
                dt = cur[k][0] - prev[k][0]
                di = cur[k][1] - prev[k][1]
                return 100.0 * (dt - di) / dt if dt > 0 else 0.0

            rss, n, per = rss_total(names)
            row = ([time.monotonic_ns(), f"{pct('cpu'):.2f}"] + [f"{pct(c):.2f}" for c in cores]
                   + [rss, n, f"{temp_c():.1f}", throttled()] + [per[x] for x in names])
            prev = cur
            w.writerow(row)
            f.flush()
            if usock:
                usock.sendto(("RES," + a.run_id + "," + ",".join(map(str, row))).encode(), dst)
    finally:
        f.close()


if __name__ == "__main__":
    main()
