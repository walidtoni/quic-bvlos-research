#!/usr/bin/env python3
"""Kalibrasi RTT_ref (Tabel 3.4): QUIC aktif TANPA video, tiga sesi × 30 s pada
kapasitas 5 Mbit/s, probe dan telemetri tetap berjalan. RTT_ref = median
gabungan RTT_sm (quiche PathStats::rtt, sampel 200 ms di companion) sesudah
warm-up. Kriteria: selisih median antarsesi ≤ 5 ms. Satu acuan dipakai untuk
B1b dan B2 dan ditulis ke berkas konfigurasi.

    sudo -E python3 calib/calib_rttref.py --config config/experiment.toml --sessions 3 --write
"""
import argparse
import copy
import json
import os
import re
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import orchestrator as O  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/experiment.toml")
    ap.add_argument("--sessions", type=int, default=3)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--write", action="store_true", help="tulis rtt_ref_ms ke berkas konfigurasi")
    a = ap.parse_args()
    os.chdir(ROOT)
    r = O.Runner(a.config)
    r.c = copy.deepcopy(r.c)
    r.c["video"]["mode"] = "none"
    meds, pooled = [], []
    for k in range(1, a.sessions + 1):
        out = r.run_one(f"calib-rttref-{k}-B0-M1", "B0", "M1", "calib_runs", measure_s=a.seconds,
                        probe_hz=r.c["probe"]["hz"])
        pi = os.path.join(out, "pi") if os.path.isdir(os.path.join(out, "pi")) else out
        t0 = json.load(open(os.path.join(out, "t0.json")))["t0_ns"]
        rate = pd.read_csv(os.path.join(pi, "rate.csv"))
        # rate.csv memakai jam Pi; pada mode hwil gunakan rate_pc untuk memotong warm-up
        rp = os.path.join(out, "rate_pc.csv")
        if os.path.exists(rp):
            pc = pd.read_csv(rp)
            keep = pc["pc_rx_ns"].to_numpy() >= t0
            rate = rate.iloc[: len(keep)][keep[: len(rate)]]
        v = rate["rtt_sm_ms"].dropna()
        meds.append(float(v.median()))
        pooled.extend(v.tolist())
        print(f"sesi {k}: median RTT_sm = {meds[-1]:.2f} ms (n={len(v)})")
    spread = max(meds) - min(meds)
    allv = float(pd.Series(pooled).median())  # median gabungan seluruh sampel
    verdict = "LULUS" if spread <= 5.0 else "GAGAL (selisih > 5 ms: periksa beban host/jaringan)"
    print(f"RTT_ref = {allv:.2f} ms; selisih antarsesi = {spread:.2f} ms → {verdict}")
    json.dump({"sessions_median_ms": meds, "rtt_ref_ms": allv, "spread_ms": spread, "verdict": verdict},
              open(os.path.join(ROOT, "calib_runs", "rttref.json"), "w"), indent=1)
    if a.write and spread <= 5.0:
        s = open(a.config).read()
        s = re.sub(r"rtt_ref_ms = [-0-9.]+", f"rtt_ref_ms = {allv:.2f}", s)
        open(a.config, "w").write(s)
        print(f"rtt_ref_ms ditulis ke {a.config}")


if __name__ == "__main__":
    main()
