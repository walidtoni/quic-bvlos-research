"""Export raw-RTT ECDF figure for M2 (10-40s), using only received ACKs."""
from __future__ import annotations
import csv, glob, os, sys
from collections import defaultdict

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))
from analysis import plot_style as S  # noqa: E402

S.apply_style()


def main(runs_glob="runs/b*-*-M2", out="figures/hasil-rtt-raw-ecdf.pdf"):
    bycfg = defaultdict(list)
    for run in sorted(glob.glob(runs_glob)):
        config = os.path.basename(run).split("-")[1]
        rows = list(csv.DictReader(open(os.path.join(run, "probes.csv"))))
        t0s = int(rows[0]["t_sched_ns"])
        for row in rows:
            t = (int(row["t_sched_ns"]) - t0s) / 1e9
            if 10 <= t < 40 and row["status"] == "ok" and row["rtt_ms"]:
                bycfg[config].append(float(row["rtt_ms"]))
    labels = {
        "B0": r"$\mathrm{P}_0\mathrm{A}_0$ (tanpa P, tanpa A)",
        "B1a": r"$\mathrm{P}_1\mathrm{A}_0$ (P saja)",
        "B1b": r"$\mathrm{P}_0\mathrm{A}_1$ (A saja)",
        "B2": r"$\mathrm{P}_1\mathrm{A}_1$ (P+A)",
    }
    fig, ax = plt.subplots(figsize=(6.4, 3.6))
    for cfg in S.ORDER:
        vals = np.sort(np.array(bycfg[cfg]))
        y = np.arange(1, len(vals) + 1) / len(vals)
        ax.plot(vals, y, label=labels[cfg], color=S.COLORS[cfg],
                ls=S.LINESTYLES[cfg], lw=1.4)
    ax.axvline(2000, color="#333333", ls="--", lw=0.9,
               label=r"Batas sensor $D = 2.000$ ms")
    S.apply_axis(ax, xticks=[0, 500, 1000, 1500, 2000, 2500, 3000, 3500, 4000],
                 yticks=[0, 0.2, 0.4, 0.6, 0.8, 1.0], xlim=(0, 4200), ylim=(0, 1.01),
                 xlabel=r"RTT transaksi mentah $\mathrm{RTT}_i$ (ms), jendela 10\u201340 s",
                 ylabel="ECDF")
    ax.legend(loc="lower right", fontsize=7)
    fig.tight_layout()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.savefig(out)
    print("saved", out)


if __name__ == "__main__":
    main()
