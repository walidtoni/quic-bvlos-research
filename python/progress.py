#!/usr/bin/env python3
"""Pantau run yang sedang berjalan: fase, waktu berlalu, sisa waktu, dan rekap blok.

    python3 python/progress.py [runs_dir ...]     (default: semua runs* di root testbed)

Membaca t0.json run terbaru (jam CLOCK_MONOTONIC yang sama dengan GCS) dan plan.csv bila ada.
Ctrl-C untuk keluar; tidak memengaruhi run.
"""
import csv
import glob
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def fmt(s):
    s = max(0, int(s))
    return f"{s // 60:02d}:{s % 60:02d}"


def latest(dirs):
    c = [p for d in dirs for p in glob.glob(os.path.join(ROOT, d, "*", "t0.json"))]
    return max(c, key=os.path.getmtime) if c else None


def plan_line(run_dir):
    root = os.path.dirname(run_dir)
    p = os.path.join(root, "plan.csv")
    if not os.path.exists(p):
        return ""
    rows = list(csv.DictReader(open(p)))
    done = sum(os.path.exists(os.path.join(root, r["run_id"], "manifest.json"))
               and not os.path.exists(os.path.join(root, r["run_id"], "INTERRUPTED")) for r in rows)
    return f" | plan {os.path.basename(root)}: {done}/{len(rows)} run selesai (±{(len(rows) - done) * 4.3:.0f} menit sisa)"


def main():
    dirs = sys.argv[1:] or sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "runs*")) if os.path.isdir(p))
    while True:
        t0p = latest(dirs)
        if not t0p:
            line = "belum ada run (menunggu t0.json)…"
        else:
            d = os.path.dirname(t0p)
            j = json.load(open(t0p))
            now = time.monotonic_ns()
            t = (now - j["t0_ns"]) / 1e9
            total = j["measure_s"] + j["drain_s"]
            done = os.path.exists(os.path.join(d, "manifest.json"))
            if done:
                phase = "SELESAI" + (" (INTERRUPTED)" if os.path.exists(os.path.join(d, "INTERRUPTED")) else "")
            elif t < 0:
                phase = f"warm-up, ukur mulai {fmt(-t)} lagi"
            elif t < j["measure_s"]:
                phase = "pengukuran"
            else:
                phase = "drain/penutupan"
            frac = min(1.0, max(0.0, t / total)) if not done else 1.0
            bar = "#" * int(30 * frac) + "-" * (30 - int(30 * frac))
            left = "" if done else f" sisa ±{fmt(total - t)} (+ penutupan)"
            line = (f"{j['run_id']}: [{bar}] {100 * frac:5.1f}% t={fmt(t)}/{fmt(total)} {phase}{left}"
                    + plan_line(d))
        print("\r\033[K" + line, end="", flush=True)
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
