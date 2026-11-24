"""Analisis lintas run (Subbab 3.7.4–3.7.6).

    cd python && python3 -m analysis.analyze ../runs --out ../results

Keluaran:
  per_run.csv                 nilai setiap run (unit analisis = run)
  matrix_<cfg>_<scn>.csv      matriks indikator I1–I5 per run (Tabel 3.7)
  summary.json, summary.md    P_berhasil, P_indikator, Ẽ, ΔRTT, Δtotal, interaksi J_r
  fig_*.png                   grafik minimum (Subbab 3.7.6)
"""
import argparse
import glob
import json
import math
import os

import numpy as np
import pandas as pd

from . import metrics as M

CONFIGS = ["B0", "B1a", "B1b", "B2"]


def p_success(df):
    """Persamaan 3.10: proporsi run dengan SEMUA indikator lulus."""
    return 100.0 * df["S"].sum() / len(df) if len(df) else float("nan")


def p_indicator(df):
    """Persamaan 3.12: proporsi poin indikator–run yang lulus (informasi tambahan)."""
    return 100.0 * df[["I1", "I2", "I3", "I4", "I5"]].to_numpy().sum() / (5 * len(df)) if len(df) else float("nan")


def delta_rtt(E_ref, E_c, tol_ms=5.0):
    """Persamaan 3.16. Tidak dapat disimpulkan bila lonjakan baseline ≤ ketidakpastian."""
    if not (E_ref > tol_ms):
        return float("nan")
    return 100.0 * (E_ref - E_c) / E_ref


def interaction(df, metric):
    """Persamaan 3.18 per blok: J_r = Y(B2) − Y(B1a) − Y(B1b) + Y(B0)."""
    p = df[df["scenario"] == "M2"].pivot_table(index="block", columns="config", values=metric)
    if not set(CONFIGS) <= set(p.columns):
        return {}
    j = p["B2"] - p["B1a"] - p["B1b"] + p["B0"]
    return {"per_block": j.round(3).to_dict(), "median": float(j.median())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--out", default="results")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dirs = sorted(d for d in glob.glob(os.path.join(a.runs, "*")) if os.path.isdir(d) and ".failed" not in d
                  and os.path.exists(os.path.join(d, "probes.csv")) and not os.path.basename(d).startswith("stability"))
    valid = None
    vpath = os.path.join(a.runs, "validity.csv")
    if os.path.exists(vpath):
        v = pd.read_csv(vpath).drop_duplicates("run_id", keep="last")
        valid = set(v.loc[v["verdict"] == "SAH", "run_id"])
    rows = []
    for d in dirs:
        rid = os.path.basename(d)
        if valid is not None and rid not in valid:
            print(f"lewati {rid}: tidak sah secara prosedural")
            continue
        rows.append(M.run_metrics(d))
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(a.out, "per_run.csv"), index=False)

    summary = {"n_runs": len(df), "configs": {}}
    E = {}
    Qlow = {}
    for (cfg, scn), g in df.groupby(["config", "scenario"]):
        g.sort_values("block")[["run_id", "I1", "I2", "I3", "I4", "I5", "S", "n_indicators",
                                "p95_bounded_ms", "ack_ratio", "aoi_mean_ms", "fps_decoded", "res_cpu_mean",
                                "res_rss_max", "res_temp_max"]].to_csv(os.path.join(a.out, f"matrix_{cfg}_{scn}.csv"), index=False)
        s = {"n": len(g), "P_berhasil_pct": p_success(g), "S_count": int(g["S"].sum()), "P_indikator_pct": p_indicator(g),
             "per_indicator_pass": {k: int(g[k].sum()) for k in ("I1", "I2", "I3", "I4", "I5")},
             "median_p95_bounded_ms": float(g["p95_bounded_ms"].median()),
             "iqr_p95_bounded_ms": [float(g["p95_bounded_ms"].quantile(.25)), float(g["p95_bounded_ms"].quantile(.75))],
             "median_aoi_ms": float(g["aoi_mean_ms"].median()), "median_fps": float(g["fps_decoded"].median())}
        if scn == "M2":
            E[cfg] = float(g["E_ms"].median())
            Qlow[cfg] = float(g["Q_low_ms"].median())
            s.update({"E_median_ms": E[cfg], "Q_low_median_ms": Qlow[cfg], "Q_normal_median_ms": float(g["Q_normal_ms"].median()),
                      "T_adapt_s": g["T_adapt_s"].tolist(), "drain_s": g["drain_s"].tolist(),
                      "video_recovery_s": g["video_recovery_s"].tolist(),
                      "ack_app_wait_p95_ms_median": float(g["ack_app_wait_p95_ms"].median()),
                      # tambahan deskriptif (tidak mengubah S): fase 15–40 s dan metrik tanpa sensor D
                      "desc_15_40": {"I1_pass": int(g["I1_15_40_desc"].sum()), "I3_pass": int(g["I3_15_40_desc"].sum()),
                                     "median_p95_ms": float(g["rendah_lanjut_p95_ms"].median()),
                                     "median_aoi_ms": float(g["rendah_lanjut_aoi_ms"].median())},
                      "median_p95_received_ms": float(g["p95_received_ms"].median()),
                      "median_frac_timeout": float(g["frac_timeout"].median())})
        else:
            s["target_ge_2M_share"] = g.get("target_ge_2M_share", pd.Series(dtype=float)).tolist()
        summary["configs"][f"{cfg}-{scn}"] = s
    if "B0" in E:
        summary["delta_rtt_pct"] = {c: delta_rtt(E["B0"], E[c]) for c in E if c != "B0"}
        summary["delta_total_pct"] = {c: 100.0 * (1 - Qlow[c] / Qlow["B0"]) for c in Qlow if c != "B0"}
    for m in ("Q_low_ms", "E_ms", "aoi_mean_ms"):
        if m in df:
            summary[f"interaction_{m}"] = interaction(df, m)
    b2 = summary["configs"].get("B2-M2", {})
    summary["target_tercapai"] = {
        "P_berhasil_B2_M2_ge_60": b2.get("P_berhasil_pct", 0) >= 60.0,
        "delta_rtt_B2_ge_60": (summary.get("delta_rtt_pct", {}).get("B2", float("nan")) or 0) >= 60.0,
    }
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=1, default=lambda x: None if isinstance(x, float) and math.isnan(x) else str(x))

    with open(os.path.join(a.out, "summary.md"), "w") as f:
        f.write("| Konfigurasi | Skenario | n | S lulus | P_berhasil | P_indikator | I1 | I2 | I3 | I4 | I5 | median P95 (ms) |\n")
        f.write("|---|---|---|---|---|---|---|---|---|---|---|---|\n")
        for k, s in summary["configs"].items():
            cfg, scn = k.split("-")
            pi_ = s["per_indicator_pass"]
            f.write(f"| {cfg} | {scn} | {s['n']} | {s['S_count']}/{s['n']} | {s['P_berhasil_pct']:.0f}% | {s['P_indikator_pct']:.0f}% | "
                    f"{pi_['I1']} | {pi_['I2']} | {pi_['I3']} | {pi_['I4']} | {pi_['I5']} | {s['median_p95_bounded_ms']:.1f} |\n")
        if "delta_rtt_pct" in summary:
            f.write("\nReduksi lonjakan ΔRTT terhadap B0 (Pers. 3.16): " +
                    ", ".join(f"{c} = {v:.1f}%" if v == v else f"{c} = tidak dapat disimpulkan" for c, v in summary["delta_rtt_pct"].items()) + "\n")
        m2 = {k: s for k, s in summary["configs"].items() if k.endswith("-M2") and "desc_15_40" in s}
        if m2:
            f.write("\nAnalisis tambahan M2 (deskriptif; tidak mengubah S, jendela utama I1/I3 tetap 10–40 s):\n\n"
                    "| Konfigurasi | I1 lulus 15–40 s | I3 lulus 15–40 s | median P95 15–40 s (ms) | median AoI 15–40 s (ms) "
                    "| median P95 ACK diterima 10–40 s (ms) | median timeout 10–40 s |\n|---|---|---|---|---|---|---|\n")
            for k, s in m2.items():
                d = s["desc_15_40"]
                f.write(f"| {k.split('-')[0]} | {d['I1_pass']}/{s['n']} | {d['I3_pass']}/{s['n']} | {d['median_p95_ms']:.1f} | "
                        f"{d['median_aoi_ms']:.1f} | {s['median_p95_received_ms']:.1f} | {100 * s['median_frac_timeout']:.0f}% |\n")
            f.write("\nB0 tersensor pada D = 2.000 ms bila banyak timeout → ΔRTT konservatif (Subbab 3.7.5).\n")
    if not a.no_plots:
        from . import plots
        plots.make_all(a.runs, df, a.out)
    print(open(os.path.join(a.out, "summary.md")).read())


if __name__ == "__main__":
    main()
