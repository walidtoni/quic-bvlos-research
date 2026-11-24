#!/usr/bin/env python3
"""Ringkasan kalibrasi encoder (Tabel 3.4): jalankan dulu di Pi (Pi 5 → backend x264,
Pi 4 boleh --backend v4l2)
    python3 python/encoder.py --selftest --clip data/clip.mp4 --backend x264 --out calib_enc_x264
lalu salin direktori hasil ke PC dan jalankan:
    python3 calib/calib_encoder.py calib/enc_x264 --fps 30
Kriteria: rerata keluaran setelah transien 2 s dalam ±10% target, fps ≥ 99% fps
sumber, dan waktu respons perubahan tercatat (rerata 1 s pertama yang masuk ±10%).
"""
import argparse
import os

import numpy as np
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--fps", type=float, default=30)
ap.add_argument("--transient-s", type=float, default=2.0)
a = ap.parse_args()
fr = pd.read_csv(os.path.join(a.dir, "encoder_frames.csv"))
ct = pd.read_csv(os.path.join(a.dir, "encoder_control.csv"))
ct = ct.sort_values("t_ns").reset_index(drop=True)
rows = []
for i, c in ct.iterrows():
    t1 = ct["t_ns"].iloc[i + 1] if i + 1 < len(ct) else fr["t_ns"].max()
    seg = fr[(fr["t_ns"] >= c["t_ns"] + a.transient_s * 1e9) & (fr["t_ns"] < t1)]
    dur = (t1 - c["t_ns"]) / 1e9 - a.transient_s
    if dur <= 1 or len(seg) == 0:
        continue
    bps = seg["bytes"].sum() * 8 / dur
    fps = len(seg) / dur
    # respons: awal jendela 1 s pertama (grid 100 ms) dengan laju dalam ±10% target
    resp = np.nan
    for k in range(0, int((t1 - c["t_ns"]) / 1e8) - 10):
        s0 = c["t_ns"] + k * 1e8
        w = fr[(fr["t_ns"] >= s0) & (fr["t_ns"] < s0 + 1e9)]
        if abs(w["bytes"].sum() * 8 / c["target_bps"] - 1) <= 0.10:
            resp = k / 10
            break
    rows.append({"target_mbps": c["target_bps"] / 1e6, "applied": c["applied"], "out_mbps": bps / 1e6,
                 "err_pct": 100 * (bps / c["target_bps"] - 1), "fps": fps, "fps_ok": fps >= 0.99 * a.fps,
                 "rate_ok": abs(bps / c["target_bps"] - 1) <= 0.10, "response_s": resp})
df = pd.DataFrame(rows)
print(df.round(3).to_string(index=False))
df.to_csv(os.path.join(a.dir, "encoder_calibration.csv"), index=False)
print("\nLULUS" if df["rate_ok"].all() and df["fps_ok"].all() else "\nGAGAL: pertimbangkan backend x264 atau profil 640x480@15")
