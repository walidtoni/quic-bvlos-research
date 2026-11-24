"""Grafik minimum Subbab 3.7.6. Satu warna per konfigurasi, konsisten di semua grafik."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from . import metrics as M  # noqa: E402

COLORS = {"B0": "#6b7280", "B1a": "#2563eb", "B1b": "#d97706", "B2": "#059669"}
ORDER = ["B0", "B1a", "B1b", "B2"]


def _shade(ax):
    ax.axvspan(10, 40, color="#f1f5f9", zorder=0, label="kapasitas 1,2 Mbit/s")


def timeseries_m2(runs_dir, df, out):
    """Deret waktu satu blok M2: RTT transaksi, laju target, backlog uplink, AoI sesaat."""
    m2 = df[df["scenario"] == "M2"]
    if m2.empty:
        return
    blk = sorted(m2["block"].unique())[0]
    fig, axs = plt.subplots(3, 1, figsize=(9, 8.5), sharex=True)
    for cfg in ORDER:
        row = m2[(m2["block"] == blk) & (m2["config"] == cfg)]
        if row.empty:
            continue
        r = M.load_run(os.path.join(runs_dir, row["run_id"].iloc[0]))
        p = r.probes
        t = (p["t_sched_ns"] - r.t0) / 1e9
        axs[0].plot(t, M.bounded_rtt(p), ".", ms=3, color=COLORS[cfg], label=cfg)
        if r.rate is not None:
            tr = (r.rate["pc_rx_ns"] - r.t0) / 1e9
            axs[1].step(tr, r.rate["target_bps"] / 1e6, where="post", color=COLORS[cfg], label=cfg)
        if r.tc is not None:
            ul = r.tc[r.tc["dir"] == "ul"]
            axs[2].plot((ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000, color=COLORS[cfg], label=cfg)
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_yscale("log")
    axs[0].set_ylabel("RTT transaksi (ms, tenggat 2000)")
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="k", lw=0.8, ls=":", label="kapasitas UL")
    axs[1].set_ylabel("target bitrate (Mbit/s)")
    axs[2].set_ylabel("backlog uplink (kB)")
    axs[2].set_xlabel("t (s) relatif t0")
    for ax in axs:
        _shade(ax)
        ax.set_xlim(0, 60)
        ax.grid(alpha=0.3)
    axs[0].legend(ncol=4, fontsize=8)
    fig.suptitle(f"Skenario M2 — blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_timeseries_M2.png"), dpi=150)
    plt.close(fig)


def strip(df, col, ylabel, fname, target=None, log=False):
    fig, axs = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    for ax, scn in zip(axs, ["M1", "M2"]):
        g = df[df["scenario"] == scn]
        for i, cfg in enumerate(ORDER):
            v = g[g["config"] == cfg][col].astype(float)
            ax.plot(np.full(len(v), i) + np.linspace(-0.12, 0.12, max(len(v), 1))[: len(v)], v, "o", color=COLORS[cfg])
            if len(v):
                ax.hlines(v.median(), i - 0.25, i + 0.25, color=COLORS[cfg])
        if target is not None:
            ax.axhline(target, ls="--", color="k", lw=0.8)
        ax.set_xticks(range(4), ORDER)
        ax.set_title(scn)
        ax.grid(alpha=0.3, axis="y")
        if log:
            ax.set_yscale("log")
    axs[0].set_ylabel(ylabel)
    fig.tight_layout()
    fig.savefig(os.path.join(os.path.dirname(fname), os.path.basename(fname)), dpi=150)
    plt.close(fig)


def make_all(runs_dir, df, out):
    timeseries_m2(runs_dir, df, out)
    strip(df, "p95_bounded_ms", "P95 RTT terbatas tenggat (ms)", os.path.join(out, "fig_p95_per_run.png"), 150, log=True)
    strip(df, "aoi_mean_ms", "rata-rata AoI (ms)", os.path.join(out, "fig_aoi_per_run.png"), 250, log=True)
    strip(df, "fps_decoded", "frame unik/s", os.path.join(out, "fig_fps_per_run.png"), 27)
    strip(df, "ack_ratio", "rasio respons", os.path.join(out, "fig_ack_ratio.png"), 0.99)
    strip(df, "res_cpu_mean", "CPU rata-rata (% 4 inti)", os.path.join(out, "fig_cpu.png"), 70)
