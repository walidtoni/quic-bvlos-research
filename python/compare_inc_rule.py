"""Ringkasan pilot perbandingan aturan naik mekanisme A (scripts/compare_inc_rule.sh).

    python3 python/compare_inc_rule.py [runs_clab_inc] [--ref runs_clab/b1-B0-M2] [--out results_clab_inc]

Per run: indikator Bab 3 (jendela proposal) + besaran pengendali: target rata-rata fase rendah
lanjut (15–40 s), jumlah naik/turun per fase, waktu sampai TARGET ≥ 2,0 Mbit/s (1 s) setelah
kapasitas pulih, dan median q per fase. ΔRTT memakai E baseline B0 dari --ref (bukan data utama).
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analysis import metrics as M  # noqa: E402
from analysis.analyze import delta_rtt  # noqa: E402
from analysis.validity import check  # noqa: E402

PH = {"rendah_lanjut": (15, 40), "transien": (10, 15), "pulih": (40, 60)}


def ctl_metrics(d):
    r = M.load_run(d)
    rate = r.rate.assign(t=(r.rate["pc_rx_ns"] - r.t0) / M.NS)
    out = {"inc_rule": r.comp_summary.get("inc_rule", "?")}
    for ph, (lo, hi) in PH.items():
        w = rate[(rate["t"] >= lo) & (rate["t"] < hi)]
        out[f"{ph}_target_mbps"] = w["target_bps"].mean() / 1e6
        out[f"{ph}_n_inc"] = int((w["action"] == "inc").sum())
        out[f"{ph}_n_dec"] = int((w["action"] == "dec").sum())
        out[f"{ph}_q_med_ms"] = pd.to_numeric(w["q_ms"], errors="coerce").median()
    w = rate[rate["t"] >= 40].reset_index(drop=True)
    ok = (w["target_bps"] >= 2.0e6).to_numpy()
    t = w["t"].to_numpy()
    rec = float("inf")
    for i in range(len(t)):
        j = np.searchsorted(t, t[i] + 1.0)
        if j < len(t) and ok[i:j].all():
            rec = t[i] - 40
            break
    out["target_recovery_s"] = rec
    out["target_end_mbps"] = w["target_bps"].iloc[-1] / 1e6 if len(w) else float("nan")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="?", default="runs_clab_inc")
    ap.add_argument("--ref", default="runs_clab/b1-B0-M2")
    ap.add_argument("--out", default="results_clab_inc")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for d in sorted(glob.glob(os.path.join(a.runs, "*-M2"))):
        ok, why = check(d)
        if not ok:
            print(f"lewati {os.path.basename(d)}: {'; '.join(why)}")
            continue
        rows.append({**M.run_metrics(d), **ctl_metrics(d)})
    df = pd.DataFrame(rows)
    E_ref = M.run_metrics(a.ref)["E_ms"]
    df["delta_rtt_pct"] = [delta_rtt(E_ref, e) for e in df["E_ms"]]
    df.to_csv(os.path.join(a.out, "per_run.csv"), index=False)
    cols = ["E_ms", "delta_rtt_pct", "Q_low_ms", "p95_bounded_ms", "rendah_lanjut_p95_ms", "pulih_p95_ms",
            "aoi_mean_ms", "fps_ratio", "video_gap_max_ms", "rendah_lanjut_target_mbps", "rendah_lanjut_n_inc",
            "rendah_lanjut_n_dec", "rendah_lanjut_q_med_ms", "pulih_n_inc", "target_recovery_s",
            "video_recovery_s", "target_end_mbps", "I1", "I2", "I3", "I4", "S"]
    g = df.groupby(["config", "inc_rule"])[cols]
    summ = g.median().T
    summ.columns = [f"{c}/{r}" for c, r in summ.columns]
    n = g.size()
    print(f"E_ref (B0, {a.ref}) = {E_ref:.0f} ms; n per sel: {dict(n)}")
    print("median per sel:")
    print(summ.round(2).to_string())
    summ.to_csv(os.path.join(a.out, "summary_median.csv"))
    print("\nper run:")
    print(df[["run_id", "inc_rule", "E_ms", "delta_rtt_pct", "rendah_lanjut_target_mbps", "rendah_lanjut_p95_ms",
              "target_recovery_s", "video_recovery_s"]].round(2).to_string(index=False))
    json.dump({"E_ref_ms": E_ref, "ref": a.ref, "n": {f"{c}/{r}": int(v) for (c, r), v in n.items()}},
              open(os.path.join(a.out, "meta.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
