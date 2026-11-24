#!/usr/bin/env bash
# Pantau sumber daya Pi secara langsung (read-only) lewat SSH.
#   scripts/pi_watch.sh [PI] [INTERVAL_S]
# Default: PI=10.10.0.2 (port 26 dari ~/.ssh/config), interval 2 s.
# Menampilkan CPU total, RAM terpakai, suhu, status throttling, dan CPU/RSS
# proses companion + encoder. Ctrl-C untuk keluar; tidak memengaruhi run.
set -euo pipefail
PI=${1:-10.10.0.2}
INT=${2:-2}
exec ssh -o BatchMode=yes "$PI" "INT=$INT python3 -u -" <<'PY'
import os, subprocess, time

interval = float(os.environ.get("INT", "2"))


def cpu():
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu "):
                v = list(map(int, line.split()[1:9]))
                return sum(v), v[3] + v[4]


def mem_used_total():
    d = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            d[k] = int(v.split()[0])
    total = d["MemTotal"]
    avail = d.get("MemAvailable", d.get("MemFree", 0))
    return total - avail, total


def throttled():
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=1).stdout
        return out.strip().split("=")[-1]
    except Exception:
        return "?"


def proc_rows():
    out = subprocess.run(["ps", "-eo", "pcpu=,rss=,args="], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        p = line.split(None, 2)
        if len(p) < 3:
            continue
        cmd = p[2]
        if "bin/companion" in cmd:
            name = "companion"
        elif "python/encoder.py" in cmd:
            name = "encoder"
        else:
            continue
        rows.append((float(p[0]), int(p[1]), name))
    rows.sort(reverse=True)
    return rows


prev = cpu()
try:
    while True:
        time.sleep(interval)
        cur = cpu()
        dt = cur[0] - prev[0]
        di = cur[1] - prev[1]
        pct = 100.0 * (dt - di) / dt if dt > 0 else 0.0
        used, total = mem_used_total()
        try:
            temp = float(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000.0
        except Exception:
            temp = float("nan")
        rows = " | ".join(f"{n} {c:.0f}% {r / 1024:.0f}M" for c, r, n in proc_rows())
        print(f"\r\033[K{time.strftime('%T')} CPU {pct:5.1f}% | RAM {used / 1024:4.0f}/{total / 1024:.0f} MiB "
              f"| {temp:4.1f} C | throttled={throttled()} | {rows}", end="", flush=True)
        prev = cur
except KeyboardInterrupt:
    print()
PY
